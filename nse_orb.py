"""NSE opening-range breakout check + exit plan + history replay + Groww fee/risk check.

Rules (CLAUDE.md + trader-entry/exit defaults, IST):
- Opening range = 9:15, 9:20, 9:25 five-minute bars. Entry trigger = first COMPLETED
  bar after 9:30 that CLOSES above the range high, inside 9:30-14:15.
- Stop = range midpoint (trader-exit default), rounded down to the 0.05 tick.
- Target = smallest price where net profit >= 1.5 x net loss (after Groww charges).
- Qty = floor(10,000 / entry); net loss at stop must be <= Rs 200.
- History: same rule on the last ~60 sessions; outcome by 15:00 (target / stop / neither).
Usage: python nse_orb.py SYM1,SYM2,...   (no .NS needed)
"""
import sys, json, math, datetime
sys.path.insert(0, ".")
from nse_scan import fetch, fees, ist, IST, CAPITAL, LEVERAGE, MAX_LOSS, RR_NET  # noqa: E402

T = datetime.time
TICK = 0.05


def floor_tick(x):
    return math.floor(x / TICK + 1e-9) * TICK


def ceil_tick(x):
    return math.ceil(x / TICK - 1e-9) * TICK


def bars_by_day(sym, rng):
    ts, q, _ = fetch(sym, rng, "5m")
    days = {}
    for i, t in enumerate(ts):
        if None in (q["close"][i], q["high"][i], q["low"][i]):
            continue
        dt = ist(t)
        if dt.second or dt.minute % 5:
            continue  # live tick off the grid
        days.setdefault(dt.date(), {})[dt] = dict(t=dt, h=q["high"][i], l=q["low"][i], c=q["close"][i],
                                                    v=q["volume"][i] or 0)
    return {d: [b[k] for k in sorted(b)] for d, b in days.items()}


def plan_for(entry, stop):
    qty = int(CAPITAL * LEVERAGE // entry)
    if qty < 1 or stop >= entry:
        return None
    buy = qty * entry
    loss = qty * (entry - stop) + fees(buy, qty * stop)
    tgt = ceil_tick(entry + TICK)
    while qty * (tgt - entry) - fees(buy, qty * tgt) < RR_NET * loss:
        tgt = round(tgt + TICK, 2)
    profit = qty * (tgt - entry) - fees(buy, qty * tgt)
    return dict(qty=qty, entry=round(entry, 2), stop=round(stop, 2), target=round(tgt, 2),
                position=round(buy, 0), net_loss=round(loss, 2), net_profit=round(profit, 2),
                charges_at_stop=round(fees(buy, qty * stop), 2),
                stop_pct=round((entry - stop) / entry * 100, 2), target_pct=round((tgt - entry) / entry * 100, 2),
                passes=loss <= MAX_LOSS)


def signal(day_bars, now=None):
    """Returns (or_hi, or_lo, trigger bar or None, bars after trigger)."""
    orb = [b for b in day_bars if T(9, 15) <= b["t"].time() < T(9, 30)]
    if len(orb) < 3:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    after = [b for b in day_bars if b["t"].time() >= T(9, 30)
             and (now is None or b["t"] + datetime.timedelta(minutes=5) <= now)]
    for k, b in enumerate(after):
        if b["t"].time() >= T(14, 15):
            break
        if b["c"] > hi:
            return hi, lo, b, after[k + 1:]
    return hi, lo, None, after


def replay(day_bars, p):
    """Outcome after entry by 15:00 using later bars. Stop checked first in a bar (conservative)."""
    for b in day_bars:
        if b["t"].time() >= T(15, 0):
            return "neither", b["c"]
        if b["l"] <= p["stop"]:
            return "stop", p["stop"]
        if b["h"] >= p["target"]:
            return "target", p["target"]
    return "neither", day_bars[-1]["c"] if day_bars else p["entry"]


def main():
    syms = [s.strip().upper().replace(".NS", "") + ".NS" for s in sys.argv[1].split(",") if s.strip()]
    now = datetime.datetime.now(IST)
    out = []
    for sym in syms:
        try:
            days = bars_by_day(sym, "60d")
        except Exception as e:  # noqa: BLE001
            out.append(dict(symbol=sym, error=str(e)[:80]))
            continue
        today = days.get(now.date(), [])
        sig = signal(today, now)
        row = dict(symbol=sym, last=today[-1]["c"] if today else None)
        if not sig:
            row["status"] = "no opening range yet"
            out.append(row)
            continue
        hi, lo, trig, rest = sig
        row.update(or_high=round(hi, 2), or_low=round(lo, 2), or_width_pct=round((hi - lo) / hi * 100, 2))
        # history replay: same rule, past sessions
        res = {"target": 0, "stop": 0, "neither": 0}
        nets = []
        for d, bars in sorted(days.items()):
            if d == now.date():
                continue
            s = signal(bars)
            if not s or not s[2]:
                continue
            h, l, tb, after = s
            pp = plan_for(tb["c"], floor_tick((h + l) / 2))
            if not pp:
                continue
            outc, px = replay(after, pp)
            res[outc] += 1
            q = pp["qty"]
            nets.append(q * (px - pp["entry"]) - fees(q * pp["entry"], q * px))
        n = sum(res.values())
        row["history"] = dict(signals=n, **res, avg_net_rs=round(sum(nets) / n, 1) if n else None)
        if not trig:
            row["status"] = "waiting: no 5-min close above %.2f yet (last %.2f, %.2f%% away)" % (
                hi, row["last"], (hi / row["last"] - 1) * 100)
            out.append(row)
            continue
        p = plan_for(trig["c"], floor_tick((hi + lo) / 2))
        row["status"] = "triggered %s close %.2f" % ((trig["t"] + datetime.timedelta(minutes=5)).strftime("%H:%M"),
                                                     trig["c"])
        row["plan"] = p
        if rest:
            outc, _ = replay(rest, p)
            row["since_trigger"] = outc
            row["high_since"] = max(b["h"] for b in rest)
            row["low_since"] = min(b["l"] for b in rest)
        out.append(row)
    json.dump(dict(as_of=now.isoformat(timespec="minutes"), rows=out),
              open("trader/orb_nse.json", "w"), indent=1, default=str)
    for r in out:
        print(json.dumps(r, default=str))


if __name__ == "__main__":
    main()
