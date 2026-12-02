"""Test other intraday setup types on the cached 5-minute bars (trader/bars5m_cache.json).

Rules shared by all setups (CLAUDE.md): Rs 10,000 position (floor qty), Groww charges,
max loss Rs 200 at the stop (else skipped), entry on a COMPLETED 5-min bar's close between
9:30 and 14:15 IST, hard exit 15:00, stop checked before target inside a bar.
Each setup is run with two exits: 1.5x-net target + stop, and stop + hold to 15:00.

Reported: avg GROSS per trade (before charges: the edge), avg NET, the realistic
"1 trade a day" result (first signal across the universe), and the same split into the
first and second half of the sample as a robustness check.
"""
import sys, statistics, datetime
sys.path.insert(0, ".")
from nse_scan import fees, CAPITAL, LEVERAGE, MAX_LOSS  # noqa: E402
from backtest_variants import load  # noqa: E402

T = datetime.time


def vwap_series(bars):
    pv = vv = 0.0
    out = []
    for b in bars:
        tp = (b["h"] + b["l"] + b["c"]) / 3
        pv += tp * b["v"]
        vv += b["v"]
        out.append(pv / vv if vv else b["c"])
    return out


def in_window(b):
    return T(9, 30) <= b["t"].time() < T(14, 15)


# ---- setups: (bars, ctx) -> (k, side, stop) or None ; k = index of the signal bar ----

def vwap_pullback(bars, ctx):
    """Uptrend day: price above VWAP and above prior close; dips to touch VWAP,
    then a bar closes back above VWAP and above the previous bar's high. Stop = pullback low."""
    vw = vwap_series(bars)
    touched, low = False, None
    for k in range(4, len(bars)):
        b = bars[k]
        if not in_window(b):
            continue
        if b["l"] <= vw[k] and bars[k - 1]["c"] > ctx["pc"]:
            touched, low = True, min(low or b["l"], b["l"])
            continue
        if touched:
            low = min(low, b["l"])
            if b["c"] > vw[k] and b["c"] > bars[k - 1]["h"] and b["c"] > ctx["pc"]:
                return k, "long", low - 0.05
    return None


def vwap_rejection_short(bars, ctx):
    """Mirror: downtrend day, rallies to VWAP, closes back below it. Stop = rally high."""
    vw = vwap_series(bars)
    touched, high = False, None
    for k in range(4, len(bars)):
        b = bars[k]
        if not in_window(b):
            continue
        if b["h"] >= vw[k] and bars[k - 1]["c"] < ctx["pc"]:
            touched, high = True, max(high or b["h"], b["h"])
            continue
        if touched:
            high = max(high, b["h"])
            if b["c"] < vw[k] and b["c"] < bars[k - 1]["l"] and b["c"] < ctx["pc"]:
                return k, "short", high + 0.05
    return None


def gap_fade(bars, ctx):
    """Gap >= 1% from prior close; trade toward the gap fill once price closes beyond
    the opening-range edge on the fill side. Stop = the other edge of the range."""
    op = bars[0]["c"] if bars[0]["t"].time() == T(9, 15) else None
    if op is None:
        return None
    gap = bars[0]["c"] / ctx["pc"] - 1  # first bar close vs prior close
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    if len(orb) < 3 or abs(gap) < 0.01:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    for k, b in enumerate(bars):
        if not in_window(b):
            continue
        if gap > 0 and b["c"] < lo:
            return k, "short", hi + 0.05
        if gap < 0 and b["c"] > hi:
            return k, "long", lo - 0.05
    return None


def gap_go(bars, ctx):
    """Gap >= 1% and it HOLDS: trade in the gap's direction on a break of the opening range."""
    gap = bars[0]["c"] / ctx["pc"] - 1
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    if len(orb) < 3 or abs(gap) < 0.01:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    for k, b in enumerate(bars):
        if not in_window(b):
            continue
        if gap > 0 and b["c"] > hi:
            return k, "long", lo - 0.05
        if gap < 0 and b["c"] < lo:
            return k, "short", hi + 0.05
    return None


def dip_in_uptrend(bars, ctx):
    """Daily uptrend (prior close > its 20-day average, average rising); intraday dip
    >= 1% below prior close, then the first bar that closes above the previous bar's high.
    Stop = day's low so far."""
    if not ctx.get("uptrend"):
        return None
    for k in range(1, len(bars)):
        b = bars[k]
        if not in_window(b) or b["t"].time() < T(10, 0):
            continue
        day_low = min(x["l"] for x in bars[:k + 1])
        if day_low <= ctx["pc"] * 0.99 and b["c"] > bars[k - 1]["h"] and b["c"] < ctx["pc"]:
            return k, "long", day_low - 0.05
    return None


def rally_in_downtrend(bars, ctx):
    """Mirror of the dip buy: daily downtrend, intraday pop >= 1% above prior close,
    first bar that closes below the previous bar's low. Stop = day's high so far."""
    if not ctx.get("downtrend"):
        return None
    for k in range(1, len(bars)):
        b = bars[k]
        if not in_window(b) or b["t"].time() < T(10, 0):
            continue
        day_high = max(x["h"] for x in bars[:k + 1])
        if day_high >= ctx["pc"] * 1.01 and b["c"] < bars[k - 1]["l"] and b["c"] > ctx["pc"]:
            return k, "short", day_high + 0.05
    return None


def orb_short(bars, ctx):
    """Short opening-range break: first close below the 9:15-9:30 low. Stop = range midpoint."""
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    if len(orb) < 3:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    for k, b in enumerate(bars):
        if in_window(b) and b["c"] < lo:
            return k, "short", (hi + lo) / 2
    return None


def orb_long(bars, ctx):
    """Long opening-range break: first close above the 9:15-9:30 high. Stop = range midpoint."""
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    if len(orb) < 3:
        return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    for k, b in enumerate(bars):
        if in_window(b) and b["c"] > hi:
            return k, "long", (hi + lo) / 2
    return None


SLIP = float(__import__("os").environ.get("SLIP_PCT", "0.03")) / 100  # per fill

SETUPS = [
    ("Short opening-range break", orb_short),
    ("Long opening-range break", orb_long),
    ("VWAP pullback (long)", vwap_pullback),
    ("VWAP rejection (short)", vwap_rejection_short),
    ("Gap fade (toward fill)", gap_fade),
    ("Gap and go (with gap)", gap_go),
    ("Dip buy in daily uptrend", dip_in_uptrend),
    ("Rally short in downtrend", rally_in_downtrend),
]


def simulate(bars, k, side, stop, target_mode):
    entry = bars[k]["c"]
    sgn = 1 if side == "long" else -1
    risk = (entry - stop) * sgn
    if risk <= 0:
        return None
    qty = int(CAPITAL * LEVERAGE // entry)
    if qty < 1:
        return None
    if qty * risk + fees(qty * entry, qty * stop) > MAX_LOSS:
        return None
    tgt = None
    if target_mode == "net1.5":
        loss = qty * risk + fees(qty * entry, qty * stop)
        tgt = entry + sgn * 0.05
        while qty * (tgt - entry) * sgn - fees(qty * entry, qty * tgt) < 1.5 * loss:
            tgt += sgn * 0.05
    exit_px = None
    for x in bars[k + 1:]:
        if x["t"].time() >= T(15, 0):
            exit_px = x["c"]
            break
        if (x["l"] <= stop) if side == "long" else (x["h"] >= stop):
            exit_px = stop
            break
        if tgt is not None and ((x["h"] >= tgt) if side == "long" else (x["l"] <= tgt)):
            exit_px = tgt
            break
    if exit_px is None:
        exit_px = bars[-1]["c"]
    # slippage: every fill is SLIP worse than the planned price (entry and exit)
    entry = entry * (1 + sgn * SLIP)
    exit_px = exit_px * (1 - sgn * SLIP)
    gross = qty * (exit_px - entry) * sgn
    buy, sell = (qty * entry, qty * exit_px) if side == "long" else (qty * exit_px, qty * entry)
    return dict(t=bars[k]["t"], gross=gross, net=gross - fees(buy, sell))


def main():
    data = load(False)
    idx = data.pop("^NSEI", None)
    syms = [s for s, d in data.items() if d and 50 <= d[max(d)][-1]["c"] <= 1500]
    days = sorted({d for s in syms for d in data[s]})
    today = datetime.date.today()
    days = [d for d in days if d != today]
    # dividends by ex-date (cached), so a dividend drop is not mistaken for a gap
    import json, os
    from nse_scan import dividends
    dpath = "trader/dividends.json"
    divs = json.load(open(dpath)) if os.path.exists(dpath) else {}
    for s in syms:
        if s not in divs:
            try:
                divs[s] = {d.isoformat(): a for d, a in dividends(s, "6mo").items()}
            except Exception:  # noqa: BLE001
                divs[s] = {}
    json.dump(divs, open(dpath, "w"))
    # daily context from the 5-minute bars: prior close (dividend-adjusted) and 20-day trend
    ctx = {}
    for s in syms:
        dd = sorted(data[s])
        closes = [data[s][d][-1]["c"] for d in dd]
        for i, d in enumerate(dd):
            if i == 0:
                continue
            c = dict(pc=closes[i - 1] - divs[s].get(d.isoformat(), 0.0))
            if i >= 22:
                ma = statistics.mean(closes[i - 20:i])
                ma_prev = statistics.mean(closes[i - 21:i - 1])
                c["uptrend"] = closes[i - 1] > ma and ma > ma_prev
                c["downtrend"] = closes[i - 1] < ma and ma < ma_prev
            ctx[(s, d)] = c
    half = days[len(days) // 2]
    stats = {}
    print("stocks %d, sessions %d (%s to %s); halves split at %s; capital %d x%d, max loss %d, slippage %.3f%%/fill" % (
        len(syms), len(days), days[0], days[-1], half, CAPITAL, LEVERAGE, MAX_LOSS, SLIP * 100))
    print("%-26s %-9s %6s %5s %8s %8s | %5s %8s %8s %8s" % (
        "setup", "exit", "trades", "win%", "avgGROSS", "avgNET", "days", "1/day", "1st half", "2nd half"))
    for name, fn in SETUPS:
        for tm in ("net1.5", "hold"):
            trades, first = [], {}
            for s in syms:
                for d in days:
                    bars = data[s].get(d)
                    c = ctx.get((s, d))
                    if not bars or not c or len(bars) < 60:
                        continue
                    sig = fn(bars, c)
                    if not sig:
                        continue
                    r = simulate(bars, sig[0], sig[1], sig[2], tm)
                    if not r:
                        continue
                    trades.append(r)
                    if d not in first or r["t"] < first[d]["t"]:
                        first[d] = r
            if not trades:
                print("%-26s %-9s none" % (name, tm))
                continue
            n = len(trades)
            f1 = sum(first[d]["net"] for d in first if d < half)
            f2 = sum(first[d]["net"] for d in first if d >= half)
            print("%-26s %-9s %6d %5.0f %8.1f %8.1f | %5d %8.0f %8.0f %8.0f" % (
                name, tm, n, sum(t["net"] > 0 for t in trades) / n * 100,
                statistics.mean(t["gross"] for t in trades), statistics.mean(t["net"] for t in trades),
                len(first), f1 + f2, f1, f2))
            stats["%s|%s" % (name, tm)] = dict(trades=n, avg_net=round(statistics.mean(t["net"] for t in trades), 1),
                                              half1=round(f1), half2=round(f2))
    json.dump(dict(slippage_pct=SLIP * 100, capital=CAPITAL, sessions=[str(days[0]), str(days[-1])], stats=stats),
              open("trader/setup_stats.json", "w"), indent=1)


if __name__ == "__main__":
    main()
