// Presentation calendar only. Dates never filter or modify workout data.
const seasonNames = {spring: "Spring", summer: "Summer", autumn: "Autumn", winter: "Winter"};
const customThemes = {matrix: "Matrix", refraction: "Refraction"};

function validAppearance(value) {
  return ["system", "light", "dark"].includes(value);
}

function themePreferences(saved) {
  const result = {theme: "auto", appearance: "system", holidays: true};
  if (!saved || typeof saved !== "object") return result;
  if (typeof saved.holidays === "boolean") result.holidays = saved.holidays;
  if (saved.theme === "dark") return {...result, theme: "classic", appearance: "dark"};
  if (validTheme(saved.theme)) {
    result.theme = saved.theme;
    // Existing themes were light; only new visitors default to System.
    result.appearance = validAppearance(saved.appearance) ? saved.appearance : "light";
  }
  return result;
}

function resolveAppearance(theme, appearance, systemDark) {
  return theme === "matrix" || appearance === "dark" ||
    (appearance === "system" && systemDark) ? "dark" : "light";
}
const celebrations = {
  "new-year": {name: "New Year's", season: "winter"},
  valentine: {name: "Valentine's Day", season: "winter"},
  "st-patrick": {name: "St. Patrick's Day", season: "spring"},
  easter: {name: "Easter", season: "spring"},
  "mothers-day": {name: "Mother's Day", season: "spring"},
  independence: {name: "Independence Day", season: "summer"},
  "back-to-school": {name: "Back to School", season: "summer"},
  halloween: {name: "Halloween", season: "autumn"},
  thanksgiving: {name: "Thanksgiving", season: "autumn"},
  christmas: {name: "Christmas", season: "winter"}
};

function seasonFor(day) {
  return ["winter", "spring", "summer", "autumn"][Math.floor(((day.getMonth() + 1) % 12) / 3)];
}

// Gregorian Easter (Meeus/Jones/Butcher). Construct dates at local noon;
// calendar arithmetic below deliberately avoids elapsed-hour/DST arithmetic.
function easterSunday(year) {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const value = h + l - 7 * m + 114;
  return new Date(year, Math.floor(value / 31) - 1, value % 31 + 1, 12);
}

function nthWeekday(year, month, weekday, occurrence) {
  const first = new Date(year, month, 1, 12);
  return new Date(year, month, 1 + (weekday - first.getDay() + 7) % 7 + 7 * (occurrence - 1), 12);
}

function around(day, event, before, after = 0) {
  const start = new Date(event);
  const end = new Date(event);
  start.setDate(start.getDate() - before);
  end.setDate(end.getDate() + after);
  const current = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 12);
  return current >= start && current <= end;
}

function holidayFor(day) {
  const year = day.getFullYear();
  const month = day.getMonth() + 1;
  const date = day.getDate();
  if ((month === 12 && date >= 31) || (month === 1 && date <= 3)) return "new-year";
  if (month === 2 && date >= 10 && date <= 14) return "valentine";
  // St. Patrick's takes precedence if an early Easter's lead-in overlaps.
  if (month === 3 && date >= 15 && date <= 17) return "st-patrick";
  if (around(day, easterSunday(year), 6)) return "easter";
  if (around(day, nthWeekday(year, 4, 0, 2), 2)) return "mothers-day";
  if (month === 7 && date <= 4) return "independence";
  if (month === 8 && date >= 15 && date <= 31) return "back-to-school";
  if (month === 10 && date >= 24) return "halloween";
  if (around(day, nthWeekday(year, 10, 4, 4), 3, 3)) return "thanksgiving";
  if (month === 12 && date >= 15 && date <= 26) return "christmas";
  return "";
}

function validTheme(value) {
  return typeof value === "string" && (value === "auto" || value === "classic" ||
    Object.hasOwn(customThemes, value) || Object.hasOwn(seasonNames, value) || Object.hasOwn(celebrations, value));
}

function resolveTheme(day, choice, holidays) {
  if (Object.hasOwn(customThemes, choice)) return {season: choice, holiday: ""};
  if (choice === "classic") return {season: "classic", holiday: ""};
  if (Object.hasOwn(seasonNames, choice)) return {season: choice, holiday: ""};
  if (Object.hasOwn(celebrations, choice)) return {season: celebrations[choice].season, holiday: choice};
  return {season: seasonFor(day), holiday: holidays ? holidayFor(day) : ""};
}
