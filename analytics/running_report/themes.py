"""Bundle local theme assets into the standalone report; no browser requests."""

from datetime import date
from pathlib import Path

_ASSETS = Path(__file__).with_name("assets")
THEME_CSS = (_ASSETS / "themes.css").read_text(encoding="utf-8")
THEME_ART = (_ASSETS / "theme_art.svg").read_text(encoding="utf-8")
THEME_SCRIPT = (
    '<script id="dashboard-theme-script">\n(() => {\n"use strict";\n'
    + (_ASSETS / "theme_calendar.js").read_text(encoding="utf-8")
    + "\n"
    + (_ASSETS / "themes.js").read_text(encoding="utf-8")
    + "\n})();\n</script>"
)

THEME_CONTROL = """
<div class="theme-toolbar" id="theme-toolbar" hidden>
  <p class="theme-current"><span class="theme-swatch" aria-hidden="true"></span>
    <span id="theme-current" role="status" aria-live="polite"></span></p>
  <div class="theme-controls">
    <label for="dashboard-theme">Theme</label>
    <select id="dashboard-theme" aria-describedby="theme-help">
      <option value="auto">Automatic</option>
      <option value="classic">Classic</option>
      <optgroup label="Custom themes">
        <option value="matrix">Matrix</option>
        <option value="refraction">Refraction</option>
      </optgroup>
      <optgroup label="Seasons">
        <option value="spring">Spring</option>
        <option value="summer">Summer</option>
        <option value="autumn">Autumn</option>
        <option value="winter">Winter</option>
      </optgroup>
      <optgroup label="Celebrations">
        <option value="new-year">New Year's</option>
        <option value="valentine">Valentine's Day</option>
        <option value="st-patrick">St. Patrick's Day</option>
        <option value="easter">Easter</option>
        <option value="mothers-day">Mother's Day</option>
        <option value="independence">Independence Day</option>
        <option value="back-to-school">Back to School</option>
        <option value="halloween">Halloween</option>
        <option value="thanksgiving">Thanksgiving</option>
        <option value="christmas">Christmas</option>
      </optgroup>
    </select>
    <label for="dashboard-appearance">Appearance</label>
    <select id="dashboard-appearance" aria-describedby="appearance-help">
      <option value="system">System</option>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
    </select>
    <label class="theme-holidays"><input type="checkbox" id="theme-holidays" checked>
      Holidays in Auto</label>
  </div>
  <span id="theme-help" class="theme-help">Automatic follows your local date · Northern Hemisphere / U.S. holidays</span>
  <span id="appearance-help" class="theme-help">System follows your device's light or dark appearance.</span>
</div>
"""


def season_for(day: date) -> str:
    """A seasonal fallback when scripting is unavailable, using the report date."""
    return ("winter", "spring", "summer", "autumn")[(day.month % 12) // 3]
