// Store presentation preferences only. Storage may be unavailable for file://
// reports or in private browsing; the controls still work for this page.
const storageKey = "health-hub.dashboard-theme.v1";
let choice = "auto";
let holidays = true;
try {
  const saved = JSON.parse(localStorage.getItem(storageKey));
  if (saved && typeof saved.theme === "string" && validTheme(saved.theme)) choice = saved.theme;
  if (saved && typeof saved.holidays === "boolean") holidays = saved.holidays;
} catch (_) { /* Use defaults when storage is unavailable or malformed. */ }

function applyTheme() {
  const active = resolveTheme(new Date(), choice, holidays);
  const root = document.documentElement;
  root.dataset.season = active.season;
  root.dataset.holiday = active.holiday;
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
  if (!toolbar || !select || !toggle) return;
  select.value = choice;
  toggle.checked = holidays;
  toggle.disabled = choice !== "auto";
  toolbar.hidden = false;
  applyTheme();

  function changed() {
    choice = validTheme(select.value) ? select.value : "auto";
    holidays = toggle.checked;
    toggle.disabled = choice !== "auto";
    try { localStorage.setItem(storageKey, JSON.stringify({theme: choice, holidays})); }
    catch (_) { /* Keep the selection for this page even without storage. */ }
    applyTheme();
  }
  select.addEventListener("change", changed);
  toggle.addEventListener("change", changed);
});

// An open tab follows midnight and a sleeping tab catches up when reopened.
setInterval(applyTheme, 60000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) applyTheme();
});
