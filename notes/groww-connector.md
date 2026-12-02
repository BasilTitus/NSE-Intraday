---
name: groww-connector
description: Groww MCP connector is connected (2026-11-23); use it for the real balance, positions and fills instead of estimates
metadata:
  type: reference
---
The Groww claude.ai connector (server uuid 47c94c53-cde0-4f6b-a83b-9b790ff97891) was connected on 2026-11-23.
- get_available_margin_details: clear_cash is the start-of-day balance; net_margin_used shows today's charges (83.17 for one ~₹1L round trip).
- get_my_trading_positions_today: realized P&L (gross, before charges), buy/sell average prices, and qty (0 = closed).
- It also offers get_ltp, get_quotes_and_depth and historical candles. Use it read-only; the user places all orders (see [[first-live-day-plan]]).
**How to apply:** after each trade, read the actual fills and charges from here instead of asking the user or estimating; daily capital = clear_cash + realized − charges.
