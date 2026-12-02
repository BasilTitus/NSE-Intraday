---
name: pressure-check-rule
description: User rule (2026-11-25) - every suggested call must compare buying vs selling pressure
metadata:
  type: feedback
---
Whenever I suggest a trade call (rule pick, alternatives, ad-hoc tickets), always compare buy vs sell pressure: down-bar vs up-bar volume share, price vs VWAP, recent bar direction, and a verdict for the trade side.
**Why:** on 2026-11-25 the user passed on picks until shown pressure; the ADANIENSOL short was chosen because 79-81% of volume was selling.
**How to apply:** morning.py prints a BUY/SELL PRESSURE line per signal; include it in every call summary. It is displayed, not part of the rating (rules frozen until the forward-data review, see [[first-live-day-plan]]).
