"""One-shot phone alert when a stock CLOSES a 5-minute candle beyond a level (2026-11-26).

  python level_alert.py SYMBOL below|above LEVEL [CANCEL_LEVEL] [UNTIL_HH:MM]

Example: python level_alert.py ITC below 307.25 308.30 13:00
Sends one ntfy alert (topic from app/config.json) and exits when:
  - a completed 5-min candle closes beyond LEVEL (the signal), or
  - the price crosses CANCEL_LEVEL the other way (setup invalid), or
  - the clock passes UNTIL (default 14:15, the entry-window end).
Information only: it never places an order.
"""
import sys, json, time, datetime, urllib.request
sys.path.insert(0, ".")
from nse_scan import fetch, IST  # noqa: E402

sym = sys.argv[1].upper().replace(".NS", "")
side, level = sys.argv[2].lower(), float(sys.argv[3])
cancel = float(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != "none" else None
until = datetime.time(*map(int, (sys.argv[5] if len(sys.argv) > 5 else "14:15").split(":")))
topic = json.load(open("app/config.json"))["ntfy_topic"]
sgn = -1 if side == "below" else 1


def alert(title, msg, prio="high"):
    try:
        urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/" + topic, data=msg.encode(), method="POST",
                               headers={"Title": title, "Priority": prio}), timeout=10).read()
        print("ALERT SENT:", title, "|", msg, flush=True)
    except Exception as e:  # noqa: BLE001
        print("ALERT FAILED:", e, "|", title, msg, flush=True)


print("Watching %s for a 5-min close %s %.2f (cancel %s, until %s)" % (sym, side, level, cancel, until), flush=True)
while True:
    now = datetime.datetime.now(IST)
    if now.time() >= until:
        alert("%s watch ended" % sym, "%s: no 5-min close %s %.2f by %s. Watch stopped." % (sym, side, level, until.strftime("%H:%M")), "default")
        break
    try:
        ts, q, meta = fetch(sym + ".NS", "1d", "5m")
        px = meta["regularMarketPrice"]
        bars = [(datetime.datetime.fromtimestamp(t, IST), q["close"][i], q["volume"][i] or 0)
                for i, t in enumerate(ts) if q["close"][i] is not None]
        done = [b for b in bars if b[0] + datetime.timedelta(minutes=5) <= now]
    except Exception as e:  # noqa: BLE001
        print(now.strftime("%H:%M:%S"), "fetch failed:", e, flush=True)
        time.sleep(30)
        continue
    last = done[-1] if done else None
    print("%s %s %.2f | last closed %s %.2f vol %d" % (now.strftime("%H:%M:%S"), sym, px,
          last[0].strftime("%H:%M") if last else "-", last[1] if last else 0, last[2] if last else 0), flush=True)
    if last and (last[1] - level) * sgn > 0:
        alert("%s closed %s %.2f" % (sym, side, level),
              "%s 5-min candle %s closed at %.2f (%s %.2f) on %d shares. Price now %.2f. Check the pressure before any trade."
              % (sym, last[0].strftime("%H:%M"), last[1], side, level, last[2], px), "high")
        break
    if cancel is not None and (px - cancel) * sgn < 0:
        alert("%s watch cancelled" % sym, "%s is %.2f, back past %.2f: the setup is off. Watch stopped." % (sym, px, cancel), "default")
        break
    time.sleep(30)
