"""Watch an open trade with Yahoo prices (delayed, free) and exit when something needs attention.

Long if STOP < ENTRY, short if STOP > ENTRY. TARGET may be "none" (hold-to-15:00 setups).
Exits (and prints why) when: stop level reached, within NEAR of the stop (NEAR=0 disables),
target reached / near target, optional LEVEL reached (e.g. gap fill), or the 14:50 time warning.
Usage: python watch_trade.py SYMBOL ENTRY STOP TARGET|none QTY [LEVEL|none] [NEAR_FRACTION]
"""
import sys, time, datetime
sys.path.insert(0, ".")
from nse_scan import fetch, fees, IST  # noqa: E402

sym, entry, stop = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
tgt = None if sys.argv[4].lower() == "none" else float(sys.argv[4])
qty = int(sys.argv[5])
level = float(sys.argv[6]) if len(sys.argv) > 6 and sys.argv[6].lower() != "none" else None
near_frac = float(sys.argv[7]) if len(sys.argv) > 7 else 0.15
sgn = 1 if stop < entry else -1  # +1 long, -1 short
near = abs(entry - stop) * near_frac * 2


def pnl(px):
    buy, sell = (qty * entry, qty * px) if sgn == 1 else (qty * px, qty * entry)
    return qty * (px - entry) * sgn - fees(buy, sell)


def beyond(px, lvl):
    """True when px has reached lvl in the trade's favourable direction."""
    return px >= lvl if sgn == 1 else px <= lvl


last_check = None
started = datetime.datetime.now(IST)
while True:
    now = datetime.datetime.now(IST)
    if last_check and (now - last_check).total_seconds() > 180:
        # the loop sleeps 60s; a much bigger gap means the computer slept or the process froze
        print("%s WATCHER STALLED for %d min (computer asleep?). Check Groww now; alerts may have been missed." % (
            now.strftime("%H:%M:%S"), (now - last_check).total_seconds() // 60), flush=True)
        break
    last_check = now
    try:
        ts, q, meta = fetch(sym, "1d", "5m")
        px = meta["regularMarketPrice"]
        # highest high / lowest low since the watcher started, so a spike between checks is not missed
        since = started.timestamp() - 300
        hs = [h for t, h in zip(ts, q["high"]) if h is not None and t >= since] + [px]
        ls = [l for t, l in zip(ts, q["low"]) if l is not None and t >= since] + [px]
        best_px = max(hs) if sgn == 1 else min(ls)   # most favourable price touched
        worst_px = min(ls) if sgn == 1 else max(hs)  # least favourable price touched
    except Exception as e:  # noqa: BLE001
        print(now.strftime("%H:%M:%S"), "fetch failed:", e, flush=True)
        time.sleep(60)
        continue
    msg = None
    if (worst_px - stop) * sgn <= 0:
        msg = "STOP LEVEL TOUCHED (%.2f) - check Groww" % worst_px
    elif tgt is not None and beyond(best_px, tgt):
        msg = "TARGET TOUCHED (%.2f) - check Groww, it has probably filled" % best_px
    elif not beyond(px, stop) and (px - stop) * sgn <= 0:
        msg = "STOP LEVEL REACHED"
    elif near and (px - stop) * sgn <= near:
        msg = "NEAR STOP"
    elif tgt is not None and beyond(px, tgt):
        msg = "TARGET REACHED"
    elif tgt is not None and near and (tgt - px) * sgn <= near:
        msg = "NEAR TARGET"
    elif level is not None and beyond(px, level):
        msg = "LEVEL %.2f REACHED" % level
    elif now.time() >= datetime.time(14, 50):
        msg = "TIME: exit by 15:00"
    print("%s %s %.2f  net if closed now: Rs %.0f%s" % (now.strftime("%H:%M:%S"), sym, px, pnl(px),
                                                        ("  <-- " + msg) if msg else ""), flush=True)
    if msg:
        break
    time.sleep(60)
