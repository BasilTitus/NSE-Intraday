---
name: stop-placement-note
description: When giving a stop, flag if it sits on an obvious spike level (VWAP, round number, visible high); information only
metadata:
  type: feedback
---
When I suggest a stop, say if it sits right at an obvious level (VWAP, a round number, just past a visible swing high/low) and give the alternative: slightly beyond it with a smaller quantity, loss still ≤ ₹2,000.
**Why:** on 2026-11-25 the ADANIENSOL short's stop at 1471.50 (just under VWAP 1472) was hit by a one-bar spike to 1474, then the stock fell to its 1432 target. A backtest showed blanket wider stops don't help (win 37%→44% but avg −₹77→−₹82), so this stays a per-trade note, not a rule.
**How to apply:** include it with the [[pressure-check-rule]] and the [[market-trend-rule]] comparison on every ticket.
