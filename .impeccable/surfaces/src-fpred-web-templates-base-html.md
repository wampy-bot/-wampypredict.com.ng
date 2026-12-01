---
version: 1
slug: "src-fpred-web-templates-base-html"
primary_target: "src/fpred/web/templates/base.html"
related_targets: ["src/fpred/web/templates/index.html","src/fpred/web/templates/match.html"]
---

# WAMPY Predict app (all pages)

Scope: the whole phone app (Games, Match, Slip, Quick slip, Tools, Report, Leagues, Team,
Passes, Ideas, Login). Mode: Operate. Audience and job: Nigerian punters on Android phones
picking honest, understood lines fast before betting, often on slow mobile data.
Chosen direction: "The Back Page" (owner picked 2026-12-01). Build path: code-led.
Memorable moment: each game's chance as one huge condensed number in a yellow highlighter box.
Unresolved: dark-mode rendition of newsprint (night edition) to be settled in the build.

## Direction contract
THESIS: The app is a Nigerian sports back page that tells the truth. It refuses the
betting-app default of navy bars, green buttons and white odds cards.
OWN-WORLD: newsprint grey ground #E8E8E2, ink #141414, masthead red #D7261E (masthead and the
one top pick only), highlighter yellow #FFD21F for chances and the active tab, Super Eagles
green #00874F for OPEN/state only. Heavy condensed display (Anton, self-hosted) for headlines
and numbers; system sans body. Hairline ink rules instead of rounded cards. Night edition: ink
ground, newsprint text, same red/yellow.
STORY: the punter sees today's open games as headline strips, reads the chance and a one-line
reason, adds a line to the slip, and can always see the report card's real record.
FIRST VIEWPORT: red WAMPY PREDICT masthead with Slip (n) at right; black date strip with open
count; day tabs (active in yellow); strongest tested pick as a headline; open games as ruled
strips with a yellow % box; the report-card line; black bottom bar with yellow active tab.
FORM: candidate 6 of 7 (Nigerian sports-paper back page); raises: strict match states, one
fixed size ramp for chance, red reserved, nothing labelled twice, scale-contrast hierarchy.
seed:218c05f2c7b584e9
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
