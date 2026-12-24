/* FormSaathi AI - small progressive enhancements (no personal data stored). */
(function () {
  "use strict";

  document.querySelectorAll(".dropzone input[type='file']").forEach(function (input) {
    input.addEventListener("change", function () {
      var zone = input.closest(".dropzone");
      if (!zone) return;
      var label = zone.querySelector("[data-file-name]");
      if (!label) return;
      var files = Array.prototype.slice.call(input.files || []);
      label.textContent = files.length
        ? files.map(function (file) { return file.name; }).join(", ")
        : "";
    });
  });

  document.querySelectorAll("form[data-disable-on-submit]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("button[type='submit']");
      if (button) {
        button.disabled = true;
        button.classList.add("disabled");
      }
    });
  });
})();
