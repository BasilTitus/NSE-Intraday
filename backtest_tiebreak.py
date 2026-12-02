"""Which tie-breaker should pick among signals that fire at the same moment?

Setup: short opening-range break, stop = range midpoint, hold to 15:00 (the top-ranked setup),
CLAUDE.md sizing, Groww charges, slippage SLIP_PCT per fill (default 0.03%).
Each day: take the EARLIEST signal time across the universe; if several stocks signal then,
pick one with each tie-breaker and record that one trade. Compare the 1-trade-a-day totals.
"""
import sys, datetime, statistics, random
sys.path.insert(0, ".")
from backtest_variants import load  # noqa: E402
import backtest_setups as bs  # noqa: E402

T = datetime.time


def features(bars, k, idx_bars):
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    or_vol = statistics.mean(b["v"] for b in orb) or 1
    open_px = bars[0]["c"]
    day_chg = bars[k]["c"] / open_px - 1
    idx_chg = 0.0
    if idx_bars:
        im = {b["t"]: b["c"] for b in idx_bars}
        if bars[k]["t"] in im:
            idx_chg = im[bars[k]["t"]] / idx_bars[0]["c"] - 1
    return dict(depth=(lo - bars[k]["c"]) / lo,          # how far the close broke below the range
                vol=bars[k]["v"] / or_vol,                 # breakout-bar volume vs range bars
                rel=day_chg - idx_chg,                     # weakness vs Nifty (more negative = weaker)
                risk=((hi + lo) / 2 - bars[k]["c"]) / bars[k]["c"])  # stop distance


RULES = {
    "list order (today's tool)": lambda c: c["order"],
    "random": lambda c: c["rand"],
    "deepest break below range": lambda c: -c["depth"],
    "heaviest breakout volume": lambda c: -c["vol"],
    "weakest vs Nifty": lambda c: c["rel"],
    "tightest stop": lambda c: c["risk"],
    "widest stop": lambda c: -c["risk"],
}


def main():
    data = load(False)
    idx = data.pop("^NSEI", {})
    syms = sorted(s for s, d in data.items() if d and 50 <= d[max(d)][-1]["c"] <= 1500)
    days = sorted({d for s in syms for d in data[s]} - {datetime.date.today()})
    random.seed(7)
    per_rule = {r: [] for r in RULES}
    ties = 0
    for d in days:
        cands = []
        for order, s in enumerate(syms):
            bars = data[s].get(d)
            if not bars or len(bars) < 60:
                continue
            sig = bs.orb_short(bars, {})
            if not sig:
                continue
            r = bs.simulate(bars, sig[0], sig[1], sig[2], "hold")
            if not r:
                continue
            f = features(bars, sig[0], idx.get(d))
            cands.append(dict(t=bars[sig[0]]["t"], net=r["net"], order=order, rand=random.random(), **f))
        if not cands:
            continue
        t0 = min(c["t"] for c in cands)
        tied = [c for c in cands if c["t"] == t0]
        ties += len(tied) > 1
        for name, key in RULES.items():
            per_rule[name].append((d, min(tied, key=key)["net"]))
    half = days[len(days) // 2]
    print("short opening-range break, hold, slippage %.3f%%/fill; %d trading days, %d with tied signals" % (
        bs.SLIP * 100, len(per_rule["random"]), ties))
    print("%-28s %8s %6s %8s %8s %8s" % ("tie-breaker", "total", "win%", "avg", "1st half", "2nd half"))
    for name, res in per_rule.items():
        nets = [n for _, n in res]
        print("%-28s %8.0f %6.0f %8.1f %8.0f %8.0f" % (
            name, sum(nets), 100 * sum(n > 0 for n in nets) / len(nets), statistics.mean(nets),
            sum(n for d, n in res if d < half), sum(n for d, n in res if d >= half)))


if __name__ == "__main__":
    main()
