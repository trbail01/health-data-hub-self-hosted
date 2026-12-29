# Dashboard seasons and celebrations

The dashboard starts in **Automatic**. Its main colors follow Northern Hemisphere
meteorological seasons using the viewer's local calendar date:

| Season | Dates | Palette |
| --- | --- | --- |
| Spring | March–May | Sage, blossom pink, soft cream |
| Summer | June–August | Ocean blue, coral, sunshine yellow |
| Autumn | September–November | Rust, amber, warm cream |
| Winter | December–February | Midnight blue, ice blue, silver |

These colors carry through the header, cards, charts, run highlights and weather
panels. Holidays add illustrations in a separate strip beneath the header text;
they keep the current season's main colors. Illustrations are static and do not
cover numbers, move across the page or intercept clicks.

## Holiday calendar

Automatic mode uses this U.S. calendar. All ranges include their first and last
days. Outside a holiday window the ordinary seasonal artwork returns.

| Celebration | Automatic window | Extra artwork |
| --- | --- | --- |
| New Year's | December 31–January 3 | Fireworks, stars, confetti |
| Valentine's Day | February 10–14 | Hearts and flowers |
| St. Patrick's Day | March 15–17 | Shamrocks and rainbow arcs |
| Easter | Monday before Easter through Easter Sunday | Decorated eggs and bunnies |
| Mother's Day | Friday through the second Sunday in May | Flowers and hearts |
| Independence Day | July 1–4 | Fireworks and stars |
| Back to School | August 15–31 | Books and pencils |
| Halloween | October 24–31 | Jack-o'-lanterns and ghosts |
| Thanksgiving | Monday through Sunday of Thanksgiving week | Pumpkins, wheat and leaves |
| Christmas | December 15–26 | Trees, string lights and presents |

Easter uses the Gregorian calendar, Mother's Day is the second Sunday in May,
and U.S. Thanksgiving is the fourth Thursday in November. If an early Easter
window overlaps St. Patrick's Day, St. Patrick's decorations take priority on
March 15–17. Back to School is a decorative window, not a school schedule.

## Choosing a theme

Use the **Theme** selector to choose Automatic, Classic, any of the four seasons,
or any celebration, plus **Matrix** and **Refraction** under Custom themes. A manually chosen season has no holiday overlay. A manually
chosen celebration uses its associated seasonal palette and stays selected until
you change it. **Classic** uses the original forest-and-lime palette without art.

Uncheck **Holidays in Auto** for automatic seasonal colors and artwork throughout
the year without holiday overlays. This checkbox is available in Automatic mode.
Preferences are saved in this browser for this site. If browser storage is blocked,
the controls still work until the page is reloaded; local-file storage behavior
can differ between browsers.

Automatic mode checks the local date when the page opens, every minute while it
is open, and when the tab becomes visible again. It does not use the date of the
latest workout. Holiday and theme changes never alter reporting periods, workout
data, statistics or the weather-display timezone.

## Packaging and operation

The populated report and the first-use empty dashboard use the same theme assets.
Python embeds the CSS, SVG artwork and small presentation-only script in the
generated HTML. There are no additional browser requests, fonts, dependencies or
API calls. Only the theme preference is stored in the browser, never health data
or credentials. No animation is used, including when reduced motion is requested.

Without JavaScript the complete report remains readable in the season selected
from its generation date, with the unavailable controls hidden. Printing hides
the controls and decorative artwork.

All seasons and celebrations ship together. Once this code is deployed and the
HTML regenerated, seasonal switching needs no further deployment. An old HTML
file or container image does not acquire themes simply because source code was
updated elsewhere. Self-hosted installations still need a planned update of their
analytics image; the fresh-install wizard is not an upgrade tool.

## Appearance and custom themes

Choose **System**, **Light**, or **Dark** independently of the theme. System
follows your device preference and responds while the page is open. New visitors
start with Automatic + System. Each season, celebration and Classic supports
both appearances: Dark adjusts surfaces and text while keeping seasonal accents
and holiday artwork. Christmas + Dark, for example, retains its trees and gifts.

**Matrix** uses near-black surfaces, green accents, monospace headings and a
static binary-code header strip. It is always dark; the Appearance selector is
disabled with an explanation. Switching away restores your previous appearance
preference, including System. No animation or additional downloads are needed.

**Refraction** uses lavender, teal and peach accents, with a static prism
and flowing spectrum artwork in the header strip. It is a standalone custom
theme without seasonal or holiday overlays. Refraction supports Light, Dark
and System appearance settings independently. Theme and appearance preferences
are saved in the browser using the existing preference controls. All artwork
and styling are bundled locally, with no external requests or animation.

Existing saved Dark selections migrate to Classic + Dark. Other saved themes
retain Light appearance until changed, so this update does not unexpectedly
change their appearance. Both preferences are stored in the browser; if storage
is blocked, controls still work for the current page. With JavaScript disabled,
the existing light seasonal fallback remains available.

This is not a user theme editor or CSS upload feature. Additional presets can
extend the registry and CSS tokens in `running_report/assets/` (under `analytics/`
in self-hosted). Keep contrast and generated-report checks with new palettes.
