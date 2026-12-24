/* Review table interactions: confirm / unavailable and conflict alternatives. */
(function () {
  "use strict";

  function inputFor(fieldId) {
    return document.querySelector('[data-field-input="' + fieldId + '"]');
  }

  document.querySelectorAll("[data-confirm]").forEach(function (confirmBox) {
    var fieldId = confirmBox.getAttribute("data-confirm");
    var blankBox = document.querySelector('[data-blank="' + fieldId + '"]');
    var input = inputFor(fieldId);

    function sync() {
      if (!input) return;
      if (blankBox && blankBox.checked) {
        input.disabled = true;
        input.classList.add("bg-light");
      } else {
        input.disabled = false;
        input.classList.remove("bg-light");
      }
    }

    confirmBox.addEventListener("change", function () {
      if (confirmBox.checked && blankBox) blankBox.checked = false;
      sync();
    });
    if (blankBox) {
      blankBox.addEventListener("change", function () {
        if (blankBox.checked) confirmBox.checked = false;
        sync();
      });
    }
    sync();
  });

  document.querySelectorAll("[data-alt-target]").forEach(function (button) {
    button.addEventListener("click", function () {
      var input = document.getElementById(button.getAttribute("data-alt-target"));
      if (!input) return;
      input.value = button.getAttribute("data-alt-value") || "";
      var fieldId = input.getAttribute("data-field-input");
      var confirmBox = document.querySelector('[data-confirm="' + fieldId + '"]');
      var blankBox = document.querySelector('[data-blank="' + fieldId + '"]');
      if (blankBox) blankBox.checked = false;
      if (confirmBox) {
        confirmBox.checked = true;
        confirmBox.dispatchEvent(new Event("change"));
      }
      input.disabled = false;
      input.focus();
    });
  });
})();
