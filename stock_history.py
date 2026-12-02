"""Per-stock history for each live setup (added 2026-11-20).

For every (setup, stock) pair, replays the setup on the cached 5-minute bars
(trader/bars5m_cache.json, same rules as backtest_setups.py: stop checked before target,
1.5x net target, exit at 15:00, Groww charges, slippage per fill) and records:
  n       number of past signals
  target  % that hit the target first
  stop    % that hit the stop first
  win     % that ended with a net profit after charges
  avg     average net Rs per trade
Writes trader/stock_setup_stats.json, read by morning.py.
Samples under MIN_N trades are marked unreliable and are not used in the call rating.
Usage: python stock_history.py   (re-run after refreshing the bar cache)
"""
import sys, json, datetime
sys.path.insert(0, ".")
import backtest_setups as bs  # noqa: E402
from backtest_variants import load  # noqa: E402
import live_signals as ls  # noqa: E402

T = datetime.time
MIN_N = 20


def outcome(bars, k, side, stop):
    """'target', 'stop' or 'close' for the same plan bs.simulate uses."""
    entry = bars[k]["c"]
    sgn = 1 if side == "long" else -1
    qty = int(bs.CAPITAL * bs.LEVERAGE // entry)
    risk = (entry - stop) * sgn
    if risk <= 0 or qty < 1:
        return None
    loss = qty * risk + bs.fees(qty * entry, qty * stop)
    if loss > bs.MAX_LOSS:
        return None
    tgt = entry + sgn * 0.05
    while qty * (tgt - entry) * sgn - bs.fees(qty * entry, qty * tgt) < 1.5 * loss:
        tgt += sgn * 0.05
    for x in bars[k + 1:]:
        if x["t"].time() >= T(15, 0):
            break
        if (x["l"] <= stop) if sgn == 1 else (x["h"] >= stop):
            return "stop"
        if (x["h"] >= tgt) if sgn == 1 else (x["l"] <= tgt):
            return "target"
    return "close"


def main():
    data = load(False)
    data.pop("^NSEI", None)
    divs = json.load(open("trader/dividends.json"))
    today = datetime.date.today()
    res = {}
    sessions = set()
    for name, fn in ls.SETUPS:
        for s, dd in data.items():
            if not dd:
                continue
            days = sorted(dd)
            for i, d in enumerate(days):
                if i == 0 or d == today or len(dd[d]) < 60:
                    continue
                sessions.add(d)
                pc = dd[days[i - 1]][-1]["c"] - divs.get(s, {}).get(d.isoformat(), 0.0)
                sig = fn(dd[d], dict(pc=pc))
                if not sig:
                    continue
                o = outcome(dd[d], *sig)
                r = bs.simulate(dd[d], *sig, "net1.5")
                if o and r:
                    res.setdefault("%s|%s" % (name, s), []).append((o, r["net"]))
    stats = {}
    for key, L in res.items():
        n = len(L)
        stats[key] = dict(n=n, target=round(100 * sum(o == "target" for o, _ in L) / n),
                          stop=round(100 * sum(o == "stop" for o, _ in L) / n),
                          win=round(100 * sum(x > 0 for _, x in L) / n),
                          avg=round(sum(x for _, x in L) / n), reliable=n >= MIN_N)
    ss = sorted(sessions)
    out = dict(generated=datetime.datetime.now().isoformat(timespec="minutes"),
               sessions=[ss[0].isoformat(), ss[-1].isoformat()], slippage_pct=bs.SLIP * 100,
               min_n=MIN_N, stats=stats)
    json.dump(out, open("trader/stock_setup_stats.json", "w"), indent=1)
    print("wrote %d (setup, stock) pairs, %s to %s; %d with n >= %d" % (
        len(stats), ss[0], ss[-1], sum(v["reliable"] for v in stats.values()), MIN_N))


if __name__ == "__main__":
    main()
