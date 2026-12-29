// Exercise the production theme scripts without browser dependencies.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");

const assets = path.join(
  __dirname, "../analytics/running_report/assets"
);
const source = ["theme_calendar.js", "themes.js"]
  .map(name => fs.readFileSync(path.join(assets, name), "utf8"))
  .join("\n");

function boot(saved = null, systemDark = false) {
  const key = "health-hub.dashboard-theme.v1";
  const storage = new Map();
  if (saved !== null) storage.set(key, JSON.stringify(saved));

  function element() {
    return {
      value: "", checked: false, disabled: false,
      hidden: true, textContent: "", events: {},
      addEventListener(name, callback) {
        this.events[name] = callback;
      },
      change(value) {
        this.value = value;
        this.events.change({target: this});
      }
    };
  }

  const ids = [
    "theme-toolbar", "dashboard-theme", "theme-holidays",
    "dashboard-appearance", "appearance-help", "theme-current"
  ];
  const elements = Object.fromEntries(
    ids.map(id => [id, element()])
  );
  const document = {
    documentElement: {dataset: {}},
    events: {},
    hidden: false,
    getElementById(id) { return elements[id] || null; },
    addEventListener(name, callback) {
      this.events[name] = callback;
    }
  };
  const media = {
    matches: systemDark,
    addEventListener(name, callback) {
      this.callback = callback;
    },
    change(value) {
      this.matches = value;
      this.callback();
    }
  };

  const context = vm.createContext({
    document,
    window: {matchMedia: () => media},
    localStorage: {
      getItem: name => storage.get(name) || null,
      setItem: (name, value) => storage.set(name, value)
    },
    setInterval: () => 0
  });

  vm.runInContext(source, context);
  document.events.DOMContentLoaded();

  return {
    context, elements, media,
    root: document.documentElement.dataset,
    theme: elements["dashboard-theme"],
    appearance: elements["dashboard-appearance"],
    holidays: elements["theme-holidays"],
    saved: () => JSON.parse(storage.get(key))
  };
}

test("Refraction supports explicit Light and Dark", () => {
  const page = boot({theme: "refraction", appearance: "light"}, true);
  assert.equal(page.root.season, "refraction");
  assert.equal(page.root.appearance, "light");
  assert.equal(page.appearance.disabled, false);
  page.appearance.change("dark");
  assert.equal(page.root.appearance, "dark");
  page.media.change(false);
  assert.equal(page.root.appearance, "dark");
});

test("Refraction System follows device changes", () => {
  const page = boot({theme: "refraction", appearance: "system"});
  assert.equal(page.root.appearance, "light");
  page.media.change(true);
  assert.equal(page.root.appearance, "dark");
  page.media.change(false);
  assert.equal(page.root.appearance, "light");
  assert.equal(page.appearance.value, "system");
});

test("Refraction preferences survive reload", () => {
  const page = boot();
  page.theme.change("refraction");
  page.appearance.change("dark");
  const saved = page.saved();
  assert.equal(saved.theme, "refraction");
  assert.equal(saved.appearance, "dark");
  const reopened = boot(saved);
  assert.equal(reopened.root.season, "refraction");
  assert.equal(reopened.root.appearance, "dark");
  assert.equal(reopened.theme.value, "refraction");
  assert.equal(reopened.appearance.value, "dark");
});

test("Matrix preserves the independent appearance preference", () => {
  const page = boot({theme: "refraction", appearance: "light"});
  page.theme.change("matrix");
  assert.equal(page.root.appearance, "dark");
  assert.equal(page.appearance.disabled, true);
  assert.equal(page.saved().appearance, "light");
  page.theme.change("refraction");
  assert.equal(page.root.appearance, "light");
  assert.equal(page.appearance.disabled, false);
});

test("Refraction is independent of seasons and holidays", () => {
  const page = boot({
    theme: "refraction", appearance: "system", holidays: true
  });
  assert.equal(page.holidays.disabled, true);
  for (let month = 0; month < 12; month++) {
    for (let day = 1; day <= 28; day++) {
      const result = vm.runInContext(
        `resolveTheme(new Date(2026, ${month}, ${day}),
          "refraction", true)`,
        page.context
      );
      assert.equal(result.season, "refraction");
      assert.equal(result.holiday, "");
    }
  }
});

test("Switching to existing themes retains expected behavior", () => {
  const page = boot({theme: "refraction", appearance: "dark"});
  for (const theme of ["classic", "spring", "summer", "autumn", "winter"]) {
    page.theme.change(theme);
    assert.equal(page.root.season, theme);
    assert.equal(page.root.appearance, "dark");
    assert.equal(page.root.holiday, "");
  }
  page.theme.change("christmas");
  assert.equal(page.root.season, "winter");
  assert.equal(page.root.holiday, "christmas");
  page.theme.change("auto");
  assert.equal(page.holidays.disabled, false);
  page.theme.change("refraction");
  assert.equal(page.root.holiday, "");
  assert.equal(page.root.season, "refraction");
  assert.equal(
    page.elements["theme-current"].textContent, "Refraction"
  );
});
