---
name: first-live-day-plan
description: "Results of the user's first live-day workflow (2026-11-17) and backtests showing no intraday edge after Groww charges"
metadata:
  node_type: memory
  type: project
  originSessionId: 38941a78-7ef6-47f7-8539-b83fc3e913a1
  modified: 2026-11-23T12:51:32.217Z
---

On 2026-11-17 the full workflow ran live (nse_scan.py → nse_orb.py). 7 stocks triggered and passed the CLAUDE.md rules, but history replay was negative on all; no trade was ticketed.

Backtests on 54 Nifty 100 stocks × 59 sessions (2026-08-20 to 2026-11-16), cached in trader/bars5m_cache.json:
- backtest_variants.py: 11 opening-range variants (stops, targets, Nifty/volume filters, 30-min range, shorts) all net negative, ~₹14–29/trade; gross ≈ 0.
- ₹5,000 capital × 5x (₹25k positions): charges ₹56/trade (0.224%), losses scale up.
- backtest_setups.py: VWAP pullback/rejection, gap fade, gap-and-go, dip-buy in uptrend, rally-short in downtrend — all net negative. Best gross edge ≈ ₹9–10/trade (gap fade, VWAP rejection short) vs ~₹26 charges.

Later on 2026-11-17 the user raised capital to ₹20,000 (₹1,00,000 positions, ₹2,000 max loss). At that size (charges ~0.083%) gap fade / VWAP-rejection short / short ORB backtested slightly positive (thin, unproven). User took the first live trade from that: PFC gap-fade long, closed at the 3:00 time exit for about −₹271. Trades are logged in trader/journal.json; live tools are live_signals.py and watch_trade.py.

PFC's "gap" on 2026-11-17 was its ₹4.10 ex-dividend drop, a false signal. Fixes built that evening: dividend-adjusted prior close, freshness filter (≤10 min, price still beyond the trigger), Google News headlines (NSE site blocks bots, so don't use it), slippage in backtests (default 0.03%/fill), signal log for forward testing, and `python morning.py` as the single morning command (`--at HH:MM` replays). With 0.03% slippage, every setup's average is negative; morning.py prints that warning.

2026-11-18: COALINDIA short opening-range break, 253 @389.45, exited 388.35 (≈ +₹195 before any auto square-off penalty). The background watcher stalled from 14:04 to 15:17 (laptop likely asleep) and missed the 14:50 exit alert. Next time: request keep-awake (mcp__ccd_host__request_keep_awake) while a trade is open, and tell the user to set a phone alarm for 14:50.

Tie-breaker test (backtest_tiebreak.py, 2026-11-18): in 45 of 59 days, several stocks signal at the same 9:35 bar. No sensible tie-breaker beat random; deepest break and heaviest volume were worst. Alphabetical list order looked best, which is pure luck, and the earlier "1 trade/day" totals used that order, so treat them as unreliable. At the user's request, morning.py breaks ties at RANDOM, drawing from the tied signals minus the least-liquid quarter, and says it's near a coin toss. In the test, least liquid and heaviest breakout volume were worst, and the random baseline itself swung by about ₹10k between draws. The user agreed not to change any other rules until forward data from trader/signal_log.jsonl builds up. watch_trade.py exits with a STALLED alert if a check is more than 3 minutes late.

2026-11-23: IRFC short ORB 1227 @82.64 (stop 83.95, Groww target 80.75). Watcher stalled 14:00–17:00 again even though request_keep_awake(until="session_idle") was granted: that hold lapses after ~5 min of session idle, so a background watcher alone does not keep the laptop awake. Yahoo day low 80.80 (target 80.75 not reached), 15:00 price ≈81.03. Outcome pending user's Groww P&L.

**Why:** at ₹10k positions a setup needs > ~0.27% gross per trade just to cover Groww charges.
**How to apply:** any new setup idea → test gross edge on the cache first; don't ticket a trade from a setup with negative history without saying so plainly.

2026-11-20: ADANIPOWER long ORB stopped out (−₹838 net, SL-M filled ~0.10 below trigger); then a second real trade BPCL gap fade 321 @305.60 → sold 307.90 (+₹656 net). Day −₹183; 5 real trades total ≈ +₹292. The user first called BPCL a "paper trade" and only later said it was real. When the user sends entry levels, confirm real vs paper before logging, and flag the 1-trade/day rule before a second real entry. Fixes made at the user's request: stock_history.py → trader/stock_setup_stats.json (per-stock history per setup; n<20 = UNRELIABLE, not scored); morning.py rating adds ±1 for reliable per-stock history and breaks ties inside a grade by the uncapped evidence score (so fragile signals rank lower); paper_eval.py --wait HH:MM uses a 30 s clock loop and refuses to score before 15:01. Known gap: in --at replays, nifty_change() still uses the live Nifty, not the as-of value.
