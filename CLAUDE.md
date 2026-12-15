# NSE India Intraday Trading Rules (Groww - ₹2,000 Capital)

## 1. Account & Capital Constraints
- Broker: Groww (Equity Intraday / MIS only; no F&O or MTF).
- Total Capital: ₹18,710 INR PROVISIONAL (2026-12-15: ₹19,630 + INFY short stopped net −920.06 (SL filled 1181.00); EXCLUDES unlogged trades 12-09 HINDZINC long (likely stopped ~−856), 12-10, 12-11, 12-14 — get the user's results or the Groww balance (connector signed out since 12-03) and correct); update after each day).
- Max Leverage: 5x MIS margin (₹93,550 max position value = 5 × current balance), strictly restricted to liquid NSE stocks (Nifty 50 / Nifty 100) with no T2T/ESM restrictions.
- Stock Price Filter: Only scan stocks priced between ₹50 and ₹1,500 so position sizing allows granular share quantities and clean stop-loss placement.
- Max Risk Per Trade: 10% of total capital = ₹2,000 INR max loss per trade (inclusive of charges). This is a ceiling: the stop is placed by the chart (exit plan), not widened to use the full ₹2,000.
- Position Size: Default to the full ₹1,00,000 (5x) unless the stop distance would push the loss above ₹2,000, in which case reduce quantity.
- Max Trades Per Day: 1 trade per day to prevent fee drag.

## 2. Groww Fee & Break-Even Engine (Override /trader-budget & /trader-risk)
Always deduct round-trip Indian charges before calculating net reward-to-risk:
- Brokerage: 0.1% per executed order (min ₹5, max ₹20 per order).
- STT: 0.025% on sell side only (rounded to nearest rupee).
- Stamp Duty: 0.003% on buy side only.
- Exchange + SEBI + IPFT: ~0.00327% on total turnover (buy + sell).
- GST: 18% on (Brokerage + Exchange + SEBI + IPFT).
- Rule: Reject any trade setup where net profit at Target 1 after all taxes/brokerage is less than 1.5x the net loss at Stop-Loss.

## 3. NSE Market Hours & Timemachine Override (/trader-timemachine)
- Ticker Format: Always append .NS when fetching data via yfinance (e.g., TATAMOTORS.NS, SBIN.NS, ITC.NS).
- Active Entry Window: 9:30 AM IST to 2:15 PM IST (skip the first 15 minutes of opening volatility).
- Hard Square-Off Cutoff: 3:00 PM IST in all simulations and exit plans. Groww's help page says open MIS positions are auto squared off from 3:20 PM IST with a ₹59 (₹50 + GST) charge per position; some brokers moved F&O-stock cut-offs earlier after the August 2026 exchange-timing change, and Groww's current timing for F&O stocks is unconfirmed (checked 2026-11-18). On 2026-11-18 a COALINDIA (F&O stock) exit after 3:00 PM was not penalised. Rule stays: never hold past 3:00 PM IST.
- While a trade is open, keep the computer awake (request keep-awake in the Claude app) and set a phone alarm for 2:50 PM.

## 4. Disabled US-Only Skills
- Ignore /trader-pelosi and /trader-analyst (US SEC/Congressional tools).
- Keep /trader-broker in manual trade-ticket mode (output exact Limit/SL-M prices, MIS product type, and quantity for manual entry on Groww).

## 5. Buy/Sell Pressure Check (user rule, 2026-11-25)
- Whenever suggesting a call (morning pick, alternatives, or any ad-hoc ticket), always compare buying vs selling pressure for that stock and show it: % of today's volume on down bars vs up bars, price vs VWAP, and the last few bars' direction, with a verdict (AGREES / MIXED / AGAINST the trade side). morning.py prints this for every signal.
- It is shown, not scored: the call rating is unchanged until the forward-data review.

## 6. Market-Trend Comparison (user, 2026-11-25)
- Not a rule: for every call, compare the trade side with the Nifty 50's move since today's open (WITH / FLAT within ±0.15% / AGAINST) and show it next to the buy/sell pressure. morning.py prints it; against-trend signals still lose 1 point in the rating but are not dropped.
- Evidence (in-sample backtest 2026-08-21 to 11-18): against −₹177/trade (34% win), flat −₹97 (36%), with −₹20 (41%). It was briefly a hard filter on 2026-11-25, then the user reverted it after the Nifty turned and the ADANIENSOL short reached its target. Review in mid-December with forward data.

## 7. Stop Placement Note (user, 2026-11-25)
- When giving a stop, point out if it sits right at an obvious level (VWAP, a round number, just past a visible high/low) where spikes often trigger stops, and mention the alternative (a bit beyond the level with a smaller quantity, loss still within ₹2,000). Information only, not a rule.
- Backtest 2026-08-21 to 11-18 (12,686 signals): widening every stop by 0.1–0.5% raised the net win rate from 37% to 44% but the average net stayed flat or worse (−₹77 → −₹82), so blanket wider stops are not used.

## 8. Early-Exit Reminder (user, 2026-11-27)
- During an open trade, when price is sitting at a visible support (short) / resistance (long) shortly before the target AND volume on the push toward the target is shrinking, remind the user that an early exit is a real option, and show the net locked now vs at target. Information only, not a rule; the plan stays target/stop/15:00 unless the user chooses to exit.
- Trend filter on the reminder (user, 2026-12-02): if the Nifty is strongly WITH the trade (≥0.5% since the open in the trade's direction and not bouncing back over the last 15 min), say HOLD and trail the hard stop to the last lower high (short) / higher low (long) instead of suggesting the early exit. If the Nifty is flat, weak or turning against the trade, the early exit stays on the table. Example: ADANIPOWER short 12-02 exited 197.98 (+₹808) at a triple bottom with the Nifty −0.74% and falling; it went to 196.83 (~+₹1,410) as the Nifty reached −1.23%. Full day: low 196.53 at ~12:00 (target 196.50 missed by 0.03), then bounced to 198.83 at 12:45; the trailed stop 198.60 I suggested would have hit (+₹483, worse than the early exit); the 199.40 stop held and the 15:00 exit ~197.58 = +₹1,018. So the trail level matters: trail to the last lower high, not just above the tight range.
- Nifty-turn rule (user, 2026-12-03): during an open trade, a Nifty bounce against the trade (or a dip, for a long) counts as "turning" only when a 5-min bar CLOSES beyond the Nifty's last lower high (short) / higher low (long) of the day. Crossing a round number or any other level does not count. Until that break, the call is HOLD with the trailed stop: no EXIT or early-exit suggestion based on the Nifty. Example: HINDALCO short 12-03, I called EXIT when the Nifty bounced from 25,564 through 25,630; it topped at 25,657, under its 09:55 lower high 25,661, and rolled over. HINDALCO hit 910.05; the 910.50 target (+₹722) would have filled vs the +₹383 early exit.
- Example: PFC short 11-27 held 327.10 (the 11-17 low) twice on fading volume; exit at 327.35 netted +Rs724, target 326.65 never filled (low 326.80), and the 15:00 exit would have been ~+Rs470-550. Counter-example: HINDALCO 11-26 early exit left profit (price went on to 919.95). Review both in mid-December.

## 9. Cloud Sessions (user, 2026-12-02)
- The user may run this project from a cloud session on their phone while the laptop is off. Read notes/*.md first: they are the working notes and lessons (pressure check, trend, stop placement, early exit, order-type wording, ruthless answers, Groww connector).
- Daily: "start for today" = Groww balance (connector) + `python morning.py` + one Groww ticket. "check now" = fresh candles, volume, pressure, VWAP, Nifty for the open trade. All times IST (scripts use IST themselves).
- No trade monitor or ntfy in the cloud (app/server.py is laptop-only). Log trades by editing trader/journal.json directly (same fields as existing entries), then update capital here and in nse_scan.py, then commit and push so the laptop can pull.
- Cloud sessions must use the "NSE-Intraday" cloud environment (allows query2.finance.yahoo.com and news.google.com; the Default environment blocks both). nse_scan.py's own scan needs the laptop-only scan.py plugin; morning.py does not.
- trader/bars5m_cache.json is not in git (backtests are laptop-only); morning.py does not need it.
