// pipridge sign in for traders (rule AC26, D-15.44): offer only the ways the
// admins switched on in the Office (email, Google, Apple). The portal names
// them in the sign-in address (pp_sign_in=email,google); the page keeps the
// list for its later steps in this tab. The API refuses a sign-in made a way
// that is switched off whatever this page shows, so this only spares a
// trader a button that would not let them in. With no list, or no known way
// in it, everything Keycloak offers is shown. Staff pages do not load this.
(function () {
  "use strict";
  var KEY = "pp_sign_in";
  var KNOWN = ["email", "google", "apple"];
  var raw = null;
  try {
    raw = new URLSearchParams(window.location.search).get(KEY);
    if (raw !== null) {
      window.sessionStorage.setItem(KEY, raw);
    } else {
      raw = window.sessionStorage.getItem(KEY);
    }
  } catch (e) {
    // storage blocked: this page's address only
  }
  if (raw === null) return;
  var on = raw.split(",").filter(function (w) {
    return KNOWN.indexOf(w) >= 0;
  });
  if (on.length === 0) return;

  function hide(id) {
    var el = document.getElementById(id);
    if (el === null) return;
    var item = el.closest("li") || el;
    item.style.display = "none";
  }

  function apply() {
    var outside = 0;
    ["google", "apple"].forEach(function (way) {
      if (on.indexOf(way) < 0) {
        hide("social-" + way);
      } else if (document.getElementById("social-" + way) !== null) {
        outside += 1;
      }
    });
    if (outside === 0) hide("kc-social-providers");
    if (on.indexOf("email") < 0) {
      ["kc-form-login", "kc-register-form", "kc-registration-container", "kc-registration"].forEach(hide);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", apply);
  } else {
    apply();
  }
})();
