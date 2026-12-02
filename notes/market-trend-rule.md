---
name: market-trend-rule
description: Nifty direction vs the trade is a COMPARISON shown on every call, not a filter (user reverted the rule on 2026-11-25)
metadata:
  type: feedback
---
For every call, show whether the trade goes WITH, FLAT or AGAINST the Nifty's move since the open, next to the buy/sell pressure. Do not drop or refuse a trade for going against the market; the rating already subtracts 1 point.
**Why:** on 2026-11-25 the user made it a hard filter, then reverted it the same day. The stopped-out ADANIENSOL short went on to reach its target after the Nifty turned from +1.1% to +0.25%. The in-sample backtest still favours trading with the trend (−₹20 vs −₹177 per trade).
**How to apply:** present it as information alongside [[pressure-check-rule]]; check the backtest figure against forward data at the mid-December review ([[first-live-day-plan]]). Don't push it back toward being a rule unless the user asks.
