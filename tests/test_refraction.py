"""Regression coverage for the Refraction dashboard theme."""

import re
import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analytics"))

from running_report.models import (
    Run, RunningDynamics, WeatherMeasurement, WorkoutWeather,
)
from running_report.rendering import build_report
from running_report.empty_report import build_empty_report
from running_report.themes import THEME_ART, THEME_CSS


def synthetic_run():
    missing = WeatherMeasurement(None, "", "")
    return Run(
        workout_id="synthetic-refraction",
        local_date=date(2026, 6, 15),
        start_date="2026-06-15T08:00:00-05:00",
        duration_min=32.0,
        distance_mi=3.2,
        active_energy=320,
        average_heart_rate=145,
        maximum_heart_rate=165,
        dynamics=RunningDynamics(
            None, "", None, None, None, "",
            None, "", None, "", None, "", None, "",
        ),
        weather=WorkoutWeather(
            missing, missing, missing, missing,
            missing, missing, missing,
            None, "", "", "",
        ),
    )


def luminance(color):
    channels = [
        int(color[i:i+2], 16) / 255
        for i in (1, 3, 5)
    ]
    linear = [
        c / 12.92 if c <= 0.04045
        else ((c + 0.055) / 1.055) ** 2.4
        for c in channels
    ]
    return sum(
        c * weight
        for c, weight in zip(linear, (0.2126, 0.7152, 0.0722))
    )


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def palette(selector):
    match = re.search(
        re.escape(selector) + r"\s*\{([^}]+)\}",
        THEME_CSS,
    )
    if not match:
        raise AssertionError("Missing palette: " + selector)
    return dict(re.findall(
        r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;",
        match.group(1),
    ))


class RefractionTests(unittest.TestCase):

    def assert_theme_embedded(self, report):
        self.assertIn('value="refraction"', report)
        self.assertIn("Refraction", report)
        self.assertIn(THEME_ART, report)
        self.assertIn(THEME_CSS, report)
        self.assertNotIn("open.spotify.com", report)
        self.assertNotIn("Running Stats Soundtrack", report)

    def test_populated_dashboard(self):
        report = build_report(
            [synthetic_run()],
            title="Synthetic Refraction Test",
            recent_count=10,
            report_date=date(2026, 6, 15),
        )
        self.assert_theme_embedded(report)
        self.assertIn("Synthetic Refraction Test", report)
        self.assertIn("3.20", report)

    def test_empty_dashboard(self):
        report = build_empty_report(
            "Synthetic Empty Test", [],
            date(2026, 6, 1), date(2026, 6, 15),
        )
        self.assert_theme_embedded(report)
        self.assertIn("No running workouts yet", report)

    def test_artwork_is_local_and_static(self):
        source = (
            ROOT / "analytics/running_report/assets/theme_art.svg"
        ).read_text()
        root = ET.fromstring(source)
        scenes = [
            node for node in root.iter()
            if "scene-refraction" in
            node.attrib.get("class", "").split()
        ]
        self.assertEqual(len(scenes), 1)
        for node in scenes[0].iter():
            tag = node.tag.split("}")[-1]
            self.assertNotIn(
                tag, ("script", "image", "animate",
                      "animateTransform", "foreignObject")
            )
            for key, value in node.attrib.items():
                if key.split("}")[-1] == "href":
                    self.assertTrue(value.startswith("#"))

    def test_light_and_dark_palette_contrast(self):
        light = palette(':root[data-season="refraction"]')
        dark = dict(light)
        dark.update(palette(
            ':root[data-season="refraction"][data-appearance="dark"]'
        ))

        for mode, colors in (("light", light), ("dark", dark)):
            for foreground in ("ink", "muted"):
                for background in ("paper", "card", "tint", "highlight"):
                    with self.subTest(
                        mode=mode, foreground=foreground,
                        background=background,
                    ):
                        ratio = contrast(
                            colors[foreground], colors[background]
                        )
                        self.assertGreaterEqual(
                            ratio, 4.5,
                            f"Contrast ratio: {ratio:.2f}:1",
                        )


if __name__ == "__main__":
    unittest.main()
