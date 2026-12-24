/* Poll the analysis progress endpoint and update the processing page. */
(function () {
  "use strict";

  var card = document.getElementById("processingCard");
  if (!card) return;

  var statusUrl = card.dataset.statusUrl;
  var errorText = card.dataset.errorText || "Analysis failed";
  var networkText = card.dataset.networkText || "Connection lost";

  var bar = document.getElementById("progressBar");
  var percentLabel = document.getElementById("progressPercent");
  var messageLabel = document.getElementById("progressMessage");
  var progressEl = document.getElementById("processingProgress");
  var stages = Array.prototype.slice.call(document.querySelectorAll("#stageList [data-stage]"));
  var live = document.getElementById("processingLive");
  var errorBox = document.getElementById("processingError");
  var errorMessage = document.getElementById("processingErrorMessage");

  var failures = 0;

  var stageIndex = { queued: 0, form: 0, "form-ocr": 0, fields: 1, documents: 2, mapping: 3, done: 4 };

  function setStage(phase) {
    var index = Object.prototype.hasOwnProperty.call(stageIndex, phase) ? stageIndex[phase] : 0;
    stages.forEach(function (item, position) {
      item.classList.toggle("is-active", position === index);
      item.classList.toggle("is-done", position < index);
    });
  }

  function render(progress) {
    var percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
    if (bar) bar.style.width = percent + "%";
    if (percentLabel) percentLabel.textContent = percent + "%";
    if (messageLabel && progress.message) messageLabel.textContent = progress.message;
    if (progressEl) progressEl.setAttribute("aria-valuenow", String(percent));
    setStage(progress.phase || "queued");
  }

  function showError(text) {
    if (live) live.classList.add("d-none");
    if (errorBox) errorBox.classList.remove("d-none");
    if (errorMessage) errorMessage.textContent = text || errorText;
  }

  function poll() {
    fetch(statusUrl, {
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" }
    })
      .then(function (response) {
        if (!response.ok) throw new Error("status");
        return response.json();
      })
      .then(function (data) {
        failures = 0;
        var progress = data.progress || {};
        render(progress);

        if (data.redirect) {
          window.location.replace(data.redirect);
          return;
        }
        if (progress.error) {
          showError(progress.error);
          return;
        }
        if (data.status === "expired") {
          window.location.replace("/?expired=1");
          return;
        }
        window.setTimeout(poll, 1200);
      })
      .catch(function () {
        failures += 1;
        if (failures <= 5) {
          window.setTimeout(poll, 1800);
        } else {
          showError(networkText);
        }
      });
  }

  poll();
})();
