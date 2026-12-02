---
name: trading-web-app
description: Local web app (app/server.py, stdlib only) built 2026-11-25 - scan, live trade monitor with ntfy phone alerts, check, journal
metadata:
  type: project
---
On 2026-11-25 I built a local web app for the user: `app/server.py` + `app/index.html`, started by "Start trading app.bat" or `python app/server.py` (port 8765; the URL needs ?key= from app/config.json). It can be opened from the phone on the same Wi-Fi.
- The Trade tab logs a trade to trader/journal.json (or the paper journal) and runs a 30 s monitor thread. It sends ntfy alerts (topic in app/config.json) for near or touched stop/target, 14:50, 15:00, and a pause, and it keeps Windows awake while a trade is open.
- The Close form writes the exit with *estimated* charges. Correct them with the Groww connector numbers afterwards.
**Why:** Claude's mobile push is disabled and the keep-awake lapses after 5 idle minutes, so the old watch_trade.py stalled during trades.
**How to apply:** when the user trades through the app, read the journal entries it wrote rather than logging the trade twice. The app never places orders. See [[groww-connector]] for real fills.
