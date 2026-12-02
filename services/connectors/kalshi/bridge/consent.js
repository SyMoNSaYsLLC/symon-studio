const form = document.getElementById("consentForm");
const status = document.getElementById("consentStatus");
const buttons = form.querySelectorAll("button");
let submittedAction = null;
let recoveryTimer;

function showRecovery() {
  if (submittedAction === null) return;
  status.textContent = submittedAction === "deny"
    ? "Claude hasn’t reopened. You can close this window and return to Claude."
    : "Still on this page? If the Kalshi app opened without asking for permission, close this window and open claude.ai in your browser. Select Connect on the existing bridge and finish sign-in in that browser.";
}

form.addEventListener("submit", (event) => {
  if (form.hasAttribute("aria-busy")) {
    event.preventDefault();
    return;
  }
  form.setAttribute("aria-busy", "true");
  for (const button of buttons) button.setAttribute("aria-disabled", "true");
  // Keep the clicked button enabled so its native name/value is submitted.
  submittedAction = event.submitter?.value === "deny" ? "deny" : "approve";
  status.textContent = submittedAction === "deny"
    ? "Returning to the requesting app…" : "Opening Kalshi…";
  recoveryTimer = window.setTimeout(showRecovery, 8000);
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") showRecovery();
});

window.addEventListener("pageshow", (event) => {
  window.clearTimeout(recoveryTimer);
  if (event.persisted && submittedAction !== null) {
    // The SDK form is single-use. A restored page must not post it again.
    showRecovery();
    return;
  }
  submittedAction = null;
  form.removeAttribute("aria-busy");
  for (const button of buttons) button.removeAttribute("aria-disabled");
  status.textContent = "";
});
