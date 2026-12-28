"""First-use dashboard for a valid empty workout response."""
import html
from datetime import date
from typing import Sequence

from .models import VO2Measurement
from .rendering import _vo2_section
from .soundtrack import SOUNDTRACK_HTML
from .themes import THEME_ART, THEME_CONTROL, THEME_CSS, THEME_SCRIPT, season_for


def build_empty_report(title: str, measurements: Sequence[VO2Measurement], start: date, end: date) -> str:
    title = html.escape(title)
    vo2 = _vo2_section(measurements, start, end)
    return f"""<!doctype html>
<html lang="en" data-season="{season_for(end)}" data-holiday=""><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<title>{title}</title>
<style>
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--ink); font:16px/1.6 system-ui,sans-serif; }}
main {{ max-width:900px; margin:48px auto; padding:24px; }}
section {{ background:#fffefa; padding:28px; margin:24px 0; border-radius:16px; }}
.empty-state {{ display:grid; gap:12px; }}
.vo2-summary {{ display:flex; flex-wrap:wrap; gap:24px; }}
.vo2-summary span,.vo2-summary strong,.vo2-summary small {{ display:block; }}
svg {{ max-width:100%; height:auto; }}
{THEME_CSS}
</style>{THEME_SCRIPT}</head><body><main class="empty-report">
{THEME_CONTROL}
<section class="hero" aria-labelledby="report-title"><h1 id="report-title">{title}</h1>{THEME_ART}</section>
    {SOUNDTRACK_HTML}
<section role="status"><h2>No running workouts yet</h2>
<p>No running workouts were returned for {start.isoformat()} through {end.isoformat()}.</p>
<p>Import your Apple Health export or synchronize your workouts to populate this dashboard.
The report refreshes automatically when new data arrives and on its regular schedule.</p></section>
{vo2}
<footer>
<p>Report date: <time datetime="{end.isoformat()}">{end.isoformat()}</time></p>
<a class="project-link" href="https://github.com/trbail01/health-data-hub-self-hosted" rel="noopener noreferrer">Get Health Data Hub on GitHub</a>
</footer>
</main></body></html>"""
