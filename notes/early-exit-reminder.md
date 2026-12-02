---
name: early-exit-reminder
description: "During open trades, remind the user that an early exit is an option when price stalls at support/resistance near target on shrinking volume"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 38941a78-7ef6-47f7-8539-b83fc3e913a1
  modified: 2026-12-02T12:28:01.239Z
---

User asked (2026-11-27) to be reminded during open trades that an early exit is a chance when price sits at a visible support (for a short; resistance for a long) before the target and the volume on the push is shrinking. Show net locked now vs at target. Information only, not a rule (CLAUDE.md section 8).

**Why:** PFC 11-27 stalled at 327.10 support on fading volume; their early exit (+₹724) beat holding (target missed by 0.15, 15:00 exit ~+₹500). HINDALCO 11-26 went the other way.
**Lesson 11-30 (ITC):** my two "EXIT" calls at 11:35/11:42 (−₹174/−₹314) came from a direction-neutral replay while price still held VWAP and the day's pressure was 60% buy; it reversed to +₹581. The structure-based exit at 13:41 (three rejected upper wicks, lower highs, sellers 77% last 15 min) was right. Don't call EXIT on the replay alone while price holds VWAP with day pressure still on the trade's side; use the VWAP/higher-low break as the exit trigger.
**Lesson 12-01 (HINDALCO short):** my mid-trade EXIT calls at 11:48 (−₹113), 12:02 (−₹208), 13:11 (−₹191) were all wrong; user held and closed +₹125. On choppy days price flips around VWAP and VWAP-cross exits get whipsawed. Mid-trade discretionary EXIT record over 11-30/12-01: 1 right, 5 wrong. Prefer trailing the hard stop to a structural level over telling the user to exit at market. Also: user's wider stop (922.75, beyond the 921.55–921.95 highs) survived a 922.15 spike that would have hit the ticket stop 921.50 — Section 7 in action.
**12-02 (ADANIPOWER short 525 @199.68):** triple bottom at day low 197.80 on volume falling 490k→65k per 5-min; I said HOLD + trail stop to 198.60 and showed early exit; user exited 197.98, net +₹808 (target 196.50 = +₹1,585). By 11:55 it was 196.83 (Nifty −1.23%, accelerating): holding = ~+₹1,410, so the early exit left ~₹600. Second case (with HINDALCO 11-26) where early exit on a strong-trend day lost profit; when the Nifty is trending hard with the trade, weight the trailed stop over the early exit.
**User rule 12-02:** "depending on the trend, if it's strong in our favour keep it, otherwise exit." Strong = Nifty ≥0.5% since open in the trade's direction and not bouncing over the last 15 min → HOLD + trail stop, no early-exit suggestion. Otherwise early exit stays an option. Written into CLAUDE.md section 8. End-of-day check 12-02: low 196.53 (target missed by 0.03), bounce to 198.83; my 198.60 trail would have stopped at +₹483 (worse than the user's +₹808 early exit); keeping 199.40 (above the 198.90 lower high) and exiting at 15:00 = +₹1,018. Trail to the last real lower high, not a tight-range high.
**How to apply:** in every "check now" during a trade, if those conditions hold, add the reminder line with both numbers; keep the backtest hold-vs-book estimate alongside. Related: [[stop-placement-note]], [[market-trend-rule]].
