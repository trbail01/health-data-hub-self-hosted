// Store presentation preferences only. Storage may be unavailable for file://
// reports or in private browsing; the controls still work for this page.
const storageKey = "health-hub.dashboard-theme.v1";
let preferences = themePreferences(null);
const systemAppearance = window.matchMedia("(prefers-color-scheme: dark)");
try {
  preferences = themePreferences(JSON.parse(localStorage.getItem(storageKey)));
} catch (_) { /* Use defaults when storage is unavailable or malformed. */ }
let {theme: choice, holidays, appearance} = preferences;

function applyTheme() {
  const active = resolveTheme(new Date(), choice, holidays);
  const root = document.documentElement;
  root.dataset.season = active.season;
  root.dataset.holiday = active.holiday;
  root.dataset.appearance = resolveAppearance(choice, appearance, systemAppearance.matches);
  const appearanceSelect = document.getElementById("dashboard-appearance");
  if (appearanceSelect) {
    appearanceSelect.disabled = choice === "matrix";
    appearanceSelect.value = choice === "matrix" ? "dark" : appearance;
  }
  const appearanceHelp = document.getElementById("appearance-help");
  if (appearanceHelp) appearanceHelp.textContent = choice === "matrix"
    ? "Matrix is always dark. Your appearance preference returns when you switch themes."
    : "System follows your device's light or dark appearance.";
  const label = document.getElementById("theme-current");
  const text = active.season === "classic" ? "Classic" : Object.hasOwn(customThemes, active.season) ? customThemes[active.season] : seasonNames[active.season] +
    (active.holiday ? " · " + celebrations[active.holiday].name : "");
  if (label && label.textContent !== text) label.textContent = text;
}

// Apply before first paint; bind the controls after the body has been parsed.
applyTheme();
document.addEventListener("DOMContentLoaded", () => {
  const toolbar = document.getElementById("theme-toolbar");
  const select = document.getElementById("dashboard-theme");
  const toggle = document.getElementById("theme-holidays");
  const appearanceSelect = document.getElementById("dashboard-appearance");
  if (!toolbar || !select || !toggle || !appearanceSelect) return;
  select.value = choice;
  toggle.checked = holidays;
  toggle.disabled = choice !== "auto";
  toolbar.hidden = false;
  applyTheme();

  function changed(event) {
    if (event.target === appearanceSelect && choice !== "matrix") {
      appearance = validAppearance(appearanceSelect.value) ? appearanceSelect.value : "system";
    }
    choice = validTheme(select.value) ? select.value : "auto";
    holidays = toggle.checked;
    toggle.disabled = choice !== "auto";
    try { localStorage.setItem(storageKey, JSON.stringify({theme: choice, holidays, appearance})); }
    catch (_) { /* Keep the selection for this page even without storage. */ }
    applyTheme();
  }
  select.addEventListener("change", changed);
  toggle.addEventListener("change", changed);
  appearanceSelect.addEventListener("change", changed);
});
systemAppearance.addEventListener("change", applyTheme);

// An open tab follows midnight and a sleeping tab catches up when reopened.
setInterval(applyTheme, 60000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) applyTheme();
});
