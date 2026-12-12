"""First-use dashboard for a valid empty workout response."""
import html
from datetime import date
from typing import Sequence

from .models import VO2Measurement
from .rendering import _vo2_section


def build_empty_report(title: str, measurements: Sequence[VO2Measurement], start: date, end: date) -> str:
    title = html.escape(title)
    vo2 = _vo2_section(measurements, start, end)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<title>{title}</title>
<style>
body {{ margin:0; background:#f2f3ed; color:#152a2c; font:16px/1.6 system-ui,sans-serif; }}
main {{ max-width:900px; margin:48px auto; padding:24px; }}
section {{ background:#fffefa; padding:28px; margin:24px 0; border-radius:16px; }}
.empty-state {{ display:grid; gap:12px; }}
.vo2-summary {{ display:flex; flex-wrap:wrap; gap:24px; }}
.vo2-summary span,.vo2-summary strong,.vo2-summary small {{ display:block; }}
svg {{ max-width:100%; height:auto; }}
</style></head><body><main>
<h1>{title}</h1>
<section role="status"><h2>No running workouts yet</h2>
<p>No running workouts were returned for {start.isoformat()} through {end.isoformat()}.</p>
<p>Import your Apple Health export or synchronize your workouts to populate this dashboard.
The report refreshes automatically when new data arrives and on its regular schedule.</p></section>
{vo2}
<p>Report date: <time datetime="{end.isoformat()}">{end.isoformat()}</time></p>
</main></body></html>"""
