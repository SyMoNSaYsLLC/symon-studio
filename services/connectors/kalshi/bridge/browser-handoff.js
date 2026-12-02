const copy = document.getElementById("copyKalshiSignIn");
const link = document.getElementById("kalshiSignInUrl");
const manual = document.getElementById("manualKalshiLink");
const status = document.getElementById("copyStatus");

copy.hidden = false;
copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(link.value);
    status.textContent = "Link copied. Paste it into this tab’s address bar and tap Go.";
  } catch {
    manual.open = true;
    link.focus();
    link.select();
    status.textContent = "Copy the selected link and paste it into this tab’s address bar.";
  }
});
