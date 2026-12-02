"""Compare opening-range setup variants on ~40 NSE sessions (5-minute Yahoo bars).

Every variant: Rs 10,000 position (floor qty), Groww charges, max loss Rs 200 (else skipped),
entries 9:30-14:15 on a completed 5-min close beyond the range, hard exit 15:00.
Stop is checked before target inside a bar (conservative).
Reports all signals and the realistic "1 trade per day" version (first trigger across the universe).

Usage: python backtest_variants.py [--refresh]
"""
import csv, json, os, sys, math, datetime, statistics, time
sys.path.insert(0, ".")
from nse_scan import fetch, fees, ist, IST, CAPITAL, LEVERAGE, MAX_LOSS  # noqa: E402

T = datetime.time
CACHE = "trader/bars5m_cache.json"


def load(refresh):
    if os.path.exists(CACHE) and not refresh:
        raw = json.load(open(CACHE))
    else:
        wl = json.load(open("trader/watchlist_nse.json"))
        syms = [r["Symbol"] + ".NS" for r in csv.DictReader(open("trader/nifty100.csv", encoding="utf-8"))]
        raw = {}
        for s in syms + ["^NSEI"]:
            try:
                ts, q, _ = fetch(s, "60d", "5m")
                raw[s] = dict(t=ts, h=q["high"], l=q["low"], c=q["close"], v=q["volume"])
            except Exception as e:  # noqa: BLE001
                print("fail", s, e)
            time.sleep(0.25)
        json.dump(raw, open(CACHE, "w"))
    data = {}
    for s, d in raw.items():
        days = {}
        for i, t in enumerate(d["t"]):
            if None in (d["c"][i], d["h"][i], d["l"][i]):
                continue
            dt = ist(t)
            if dt.second or dt.minute % 5:
                continue
            days.setdefault(dt.date(), []).append(dict(t=dt, h=d["h"][i], l=d["l"][i], c=d["c"][i],
                                                       v=(d["v"][i] or 0)))
        data[s] = {k: sorted(v, key=lambda b: b["t"]) for k, v in days.items()}
    return data


def run(bars, side, or_min, stop_mode, target_mode, vol_mult, idx_bars):
    """One session -> trade dict or None."""
    end_or = (datetime.datetime.combine(datetime.date.today(), T(9, 15)) + datetime.timedelta(minutes=or_min)).time()
    orb = [b for b in bars if T(9, 15) <= b["t"].time() < end_or]
    if len(orb) < or_min // 5:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    avg_v = statistics.mean(b["v"] for b in orb) / 1.0 or 1
    after = [b for b in bars if b["t"].time() >= end_or and b["t"].time() >= T(9, 30)]
    if idx_bars is not None:
        iorb = [b for b in idx_bars if T(9, 15) <= b["t"].time() < end_or]
        if len(iorb) < or_min // 5:
            return None
        ihi, ilo = max(b["h"] for b in iorb), min(b["l"] for b in iorb)
        imap = {b["t"]: b["c"] for b in idx_bars}
    for k, b in enumerate(after):
        if b["t"].time() >= T(14, 15):
            return None
        brk = b["c"] > hi if side == "long" else b["c"] < lo
        if not brk:
            continue
        if vol_mult and b["v"] < vol_mult * avg_v:
            continue
        if idx_bars is not None:
            ic = imap.get(b["t"])
            if ic is None or (side == "long" and ic <= ihi) or (side == "short" and ic >= ilo):
                continue
        entry = b["c"]
        sgn = 1 if side == "long" else -1
        if stop_mode == "mid":
            stop = (hi + lo) / 2
        elif stop_mode == "far":  # range low for longs, range high for shorts
            stop = lo if side == "long" else hi
        else:  # fixed percent
            stop = entry * (1 - sgn * stop_mode / 100)
        risk = (entry - stop) * sgn
        if risk <= 0:
            return None
        qty = int(CAPITAL * LEVERAGE // entry)
        loss = qty * risk + fees(qty * entry, qty * entry)
        if loss > MAX_LOSS:
            return None
        if target_mode == "net1.5":
            tgt = entry + sgn * 0.05
            while qty * (tgt - entry) * sgn - fees(qty * entry, qty * tgt) < 1.5 * loss:
                tgt += sgn * 0.05
        elif target_mode == "none":
            tgt = None
        else:  # R multiple on price
            tgt = entry + sgn * target_mode * risk
        exit_px, why = None, "15:00"
        st = stop
        for x in after[k + 1:]:
            if x["t"].time() >= T(15, 0):
                exit_px = x["c"]
                break
            if (x["l"] <= st) if side == "long" else (x["h"] >= st):
                exit_px, why = st, "stop"
                break
            if tgt is not None and ((x["h"] >= tgt) if side == "long" else (x["l"] <= tgt)):
                exit_px, why = tgt, "target"
                break
        if exit_px is None:
            exit_px = after[-1]["c"]
        gross = qty * (exit_px - entry) * sgn
        buy, sell = (qty * entry, qty * exit_px) if side == "long" else (qty * exit_px, qty * entry)
        return dict(t=b["t"], net=gross - fees(buy, sell), why=why)
    return None


VARIANTS = [
    # name, side, or_min, stop, target, vol_mult, nifty_filter
    ("A baseline: mid stop, 1.5x-net target", "long", 15, "mid", "net1.5", 0, False),
    ("B range-low stop, 1.5x-net target", "long", 15, "far", "net1.5", 0, False),
    ("C mid stop, no target (hold to 15:00)", "long", 15, "mid", "none", 0, False),
    ("D range-low stop, no target", "long", 15, "far", "none", 0, False),
    ("E baseline + Nifty above its range", "long", 15, "mid", "net1.5", 0, True),
    ("F baseline + breakout volume >= 1.5x", "long", 15, "mid", "net1.5", 1.5, False),
    ("G 30-min range, mid stop, 1.5x-net", "long", 30, "mid", "net1.5", 0, False),
    ("H 30-min range, range-low stop, no target", "long", 30, "far", "none", 0, False),
    ("I range-low stop, no target, + Nifty", "long", 15, "far", "none", 0, True),
    ("J SHORT mirror of baseline", "short", 15, "mid", "net1.5", 0, False),
    ("K SHORT range-high stop, no target, + Nifty", "short", 15, "far", "none", 0, True),
]


def main():
    data = load("--refresh" in sys.argv)
    idx = data.get("^NSEI", {})
    syms = []
    for s, days in data.items():
        if s == "^NSEI" or not days:
            continue
        last = days[max(days)][-1]["c"]
        if 50 <= last <= 1500:
            syms.append(s)
    all_days = sorted({d for s in syms for d in data[s]})
    today = datetime.datetime.now(IST).date()
    all_days = [d for d in all_days if d != today]
    print("stocks %d, sessions %d (%s to %s)" % (len(syms), len(all_days), all_days[0], all_days[-1]))
    print("%-44s %6s %5s %5s %5s %8s | %5s %6s %8s %7s" % (
        "variant", "trades", "win%", "tgt%", "stp%", "avg net", "days", "win%", "total", "maxDD"))
    for name, side, orm, stp, tgt, vm, nf in VARIANTS:
        trades, first = [], {}
        for s in syms:
            for d in all_days:
                bars = data[s].get(d)
                if not bars:
                    continue
                ib = idx.get(d) if nf else None
                if nf and not ib:
                    continue
                r = run(bars, side, orm, stp, tgt, vm, ib)
                if r:
                    trades.append(r)
                    if d not in first or r["t"] < first[d]["t"]:
                        first[d] = r
        if not trades:
            print("%-44s none" % name)
            continue
        n = len(trades)
        win = sum(t["net"] > 0 for t in trades) / n * 100
        tg = sum(t["why"] == "target" for t in trades) / n * 100
        sp = sum(t["why"] == "stop" for t in trades) / n * 100
        avg = statistics.mean(t["net"] for t in trades)
        f = [first[d]["net"] for d in sorted(first)]
        eq, peak, dd = 0, 0, 0
        for x in f:
            eq += x
            peak = max(peak, eq)
            dd = min(dd, eq - peak)
        print("%-44s %6d %5.0f %5.0f %5.0f %8.1f | %5d %6.0f %8.0f %7.0f" % (
            name, n, win, tg, sp, avg, len(f), sum(x > 0 for x in f) / len(f) * 100, sum(f), dd))


if __name__ == "__main__":
    main()
