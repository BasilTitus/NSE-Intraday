"""Score today's open paper trades from 5-minute bars (run after 15:00 IST).

Rules: from the entry time, the stop is checked before the target inside each bar (conservative);
exit at the 15:00 bar's close if neither is hit. Charges and 0.03% slippage per fill included.
Usage: python paper_eval.py            # score now
       python paper_eval.py --wait 15:06  # wait until 15:06 IST today, then score
--wait checks the clock every 30 s instead of one long sleep (a single long sleep woke
early on 2026-11-20 and scored nothing), and never scores before 15:01 IST.
"""
import sys, json, datetime
sys.path.insert(0, ".")
from nse_scan import fetch, fees, ist, IST  # noqa: E402

SLIP = 0.0003
T = datetime.time


def wait_until(hhmm):
    import time
    h, m = map(int, hhmm.split(":"))
    while True:
        now = datetime.datetime.now(IST)
        if now.time() >= T(h, m):
            return
        time.sleep(30)


def main():
    if "--wait" in sys.argv:
        wait_until(sys.argv[sys.argv.index("--wait") + 1])
    if datetime.datetime.now(IST).time() < T(15, 1):
        print("before 15:01 IST: trades are not finished; not scoring yet.")
        return
    path = "trader/paper_journal.json"
    pj = json.load(open(path))
    for t in pj:
        if t.get("result") is not None:
            continue
        ts, q, _ = fetch(t["symbol"], "5d", "5m")
        d = datetime.date.fromisoformat(t["date"])
        et = datetime.datetime.combine(d, T(*map(int, t["entry_time"].split(":")))).replace(tzinfo=IST)
        bars = [(ist(x), q["high"][i], q["low"][i], q["close"][i]) for i, x in enumerate(ts)
                if q["close"][i] is not None and ist(x).date() == d and ist(x) + datetime.timedelta(minutes=5) > et]
        sgn = 1 if t["side"] == "long" else -1
        px, why = None, "15:00"
        for bt, h, l, c in bars:
            if bt.time() >= T(15, 0):
                px = c
                break
            if (l <= t["stop"]) if sgn == 1 else (h >= t["stop"]):
                px, why = t["stop"], "stop"
                break
            if t["target"] and ((h >= t["target"]) if sgn == 1 else (l <= t["target"])):
                px, why = t["target"], "target"
                break
        if px is None:
            print(t["symbol"], "not finished yet (no 15:00 bar)")
            continue
        e, x, n = t["entry"] * (1 + sgn * SLIP), px * (1 - sgn * SLIP), t["qty"]
        buy, sell = (n * e, n * x) if sgn == 1 else (n * x, n * e)
        net = n * (x - e) * sgn - fees(buy, sell)
        t.update(exit=round(px, 2), exit_reason=why, result=round(net, 2))
        print("%s %s %s %d @%.2f -> %.2f (%s): net Rs %+.0f" % (t["date"], t["symbol"], t["side"], n, t["entry"], px, why, net))
    json.dump(pj, open(path, "w"), indent=1)
    done = [t["result"] for t in pj if t.get("result") is not None]
    if done:
        print("paper total: %d trades, Rs %+.0f" % (len(done), sum(done)))


if __name__ == "__main__":
    main()
