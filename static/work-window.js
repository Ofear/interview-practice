"use strict";
if (window.opener) window.opener.postMessage("robin-work-ready", location.origin);
else {
  document.getElementById("brief").textContent = "Open the work sample from an interview room.";
  document.getElementById("use").disabled = true;
  document.getElementById("draft").disabled = true;
}
