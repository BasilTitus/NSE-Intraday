"""One command for the trading morning (run any time 9:35-14:15 IST):

  python morning.py            # live
  python morning.py --at 10:40 # replay today as of 10:40 (testing; no log written)

1. Rules gate: inside the 9:30-14:15 entry window, and no trade already in trader/journal.json today.
   Market-trend comparison (2026-11-25): signals against the Nifty's move since the open are flagged, not dropped.
2. Live scan (live_signals.py): fresh signals only, dividend-adjusted, re-priced at the current price.
3. The user's rule: highest call rating, then the uncapped evidence score (fragility and the
   stock's own history break ties inside a grade, 2026-11-20), then best-tested setup, then
   freshest, then random (least-liquid quarter excluded). Per-stock history comes from
   trader/stock_setup_stats.json (python stock_history.py); under 20 past trades = unreliable, not scored.
   Setup ranking comes from trader/setup_stats.json (backtest WITH slippage). If the best setup's
   tested average is negative after slippage, it says so in plain words before any ticket.
4. News: Google News headlines for the company (last 2 days).
5. Ticket: exact Groww order (Intraday/MIS, limit entry, SL-M stop and target attached).
It never places an order and never decides for the user.
"""
import argparse, json, sys, datetime, os
sys.path.insert(0, ".")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # headlines contain the rupee sign
from nse_scan import IST, CAPITAL, LEVERAGE, MAX_LOSS, news  # noqa: E402
import live_signals as ls  # noqa: E402

T = datetime.time


def setup_rank():
    st = json.load(open("trader/setup_stats.json"))
    best = {}
    for key, v in st["stats"].items():
        name, exit_mode = key.split("|")
        if name not in best or v["avg_net"] > best[name]["avg_net"]:
            best[name] = dict(v, exit=exit_mode)
    return st, best


GRADES = ["SKIP - signal too weak", "LOW PROBABILITY - only if you accept likely loss",
          "COIN TOSS - take the chance only with money you accept losing",
          "FAIR - reasonable chance, still no proven edge", "GOOD - conditions line up (still not certain)"]


def nifty_change():
    """Nifty % change since today's open (None if unavailable)."""
    from nse_scan import fetch
    try:
        ts, q, meta = fetch("^NSEI", "1d", "5m")
        opens = [x for x in q["open"] if x]
        return (meta["regularMarketPrice"] / opens[0] - 1) * 100
    except Exception:  # noqa: BLE001
        return None


def stock_hist():
    """Per-stock history per setup from stock_history.py ({} if not built yet)."""
    try:
        return json.load(open("trader/stock_setup_stats.json"))["stats"]
    except Exception:  # noqa: BLE001
        return {}


def hist_text(h):
    if not h:
        return "no past signals for this stock"
    return "n=%d%s: target %d%%, stop %d%%, net-win %d%%, avg Rs %+d" % (
        h["n"], "" if h["reliable"] else " UNRELIABLE (small sample)", h["target"], h["stop"], h["win"], h["avg"])


def rate_call(pick, rows, stats, nchg, hist=None):
    """Score 0-4 from evidence, capped by the setup's tested edge. Never says 'mandatory'.
    Returns (score, grade text, reasons, raw score). The raw (uncapped) score separates
    signals that share a capped grade, so a fragile or historically weak signal ranks lower."""
    why, score = [], 2
    # cap from the tested edge (after slippage)
    if stats["avg_net"] > 50:
        cap = 4
    elif stats["avg_net"] > 0:
        cap = 3
    else:
        cap = 2
        why.append("setup's tested average is negative after slippage (Rs %+.0f/trade): capped at COIN TOSS" % stats["avg_net"])
    side = pick["plan"]["side"]
    sgn = 1 if side == "long" else -1
    # breadth: many stocks signalling the same way = the market is moving that way
    same = sum(1 for r in rows if r["plan"]["side"] == side)
    if same >= 6:
        score += 1
        why.append("%d stocks signalling %s together: broad market move (+)" % (same, side))
    elif same <= 2:
        score -= 1
        why.append("only %d stock(s) signalling: isolated move (-)" % same)
    # market direction: Nifty vs its open today
    if nchg is None:
        why.append("Nifty direction unavailable (neutral)")
    elif nchg * sgn > 0.15:
        score += 1
        why.append("Nifty %+.2f%% since the open, same direction as the trade (+)" % nchg)
    elif nchg * sgn < -0.15:
        score -= 1
        why.append("Nifty %+.2f%% since the open, AGAINST the trade (-)" % nchg)
    else:
        why.append("Nifty flat since the open (%+.2f%%) (neutral)" % nchg)
    # fragility: how far past the trigger level the price is
    dist = (pick["last"] - pick["level"]) / pick["level"] * 100 * sgn
    if dist < 0.05:
        score -= 1
        why.append("price only %.2f%% past the trigger: one tick could invalidate it (-)" % dist)
    else:
        why.append("price %.2f%% past the trigger (ok)" % dist)
    # this stock's own history with this setup (2026-11-20): only counted with >= 20 past trades
    h = (hist or {}).get("%s|%s" % (pick["setup"], pick["symbol"]))
    if h and h["reliable"] and h["avg"] > 0 and h["win"] >= 50:
        score += 1
        why.append("this stock's history with this setup is positive, %s (+)" % hist_text(h))
    elif h and h["reliable"] and (h["avg"] < -100 or h["win"] < 35):
        score -= 1
        why.append("this stock's history with this setup is poor, %s (-)" % hist_text(h))
    else:
        why.append("this stock's history: %s (neutral)" % hist_text(h))
    raw = score
    score = max(0, min(score, cap))
    return score, GRADES[score], why, raw


def pressure(sym, now):
    """Buy/sell pressure today up to `now` (user's rule, 2026-11-25: compare it on every call).
    sell% = share of today's volume on 5-min bars that closed below their open; also price vs VWAP
    and the last 3 bars' direction. Shown on every signal; not part of the rating."""
    from nse_scan import fetch
    try:
        ts, q, meta = fetch(sym, "1d", "5m")
    except Exception:  # noqa: BLE001
        return None
    B = [(datetime.datetime.fromtimestamp(t, IST), q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i] or 0)
         for i, t in enumerate(ts) if q["close"][i] is not None and q["open"][i] is not None]
    B = [b for b in B if b[0] < now]
    if len(B) < 2:
        return None
    dn = sum(b[5] for b in B if b[4] < b[1])
    up = sum(b[5] for b in B if b[4] >= b[1])
    vol = sum(b[5] for b in B) or 1
    vwap = sum((b[2] + b[3] + b[4]) / 3 * b[5] for b in B) / vol
    c = [b[4] for b in B[-4:]]
    trend = ("falling" if all(x > y for x, y in zip(c, c[1:])) else
             "rising" if all(x < y for x, y in zip(c, c[1:])) else "mixed")
    return dict(sell=round(100 * dn / ((dn + up) or 1)), vwap=vwap, last=B[-1][4], trend=trend)


def pressure_text(pr, side):
    """Pressure line plus a verdict for the trade side: AGREES / MIXED / AGAINST."""
    if not pr:
        return "pressure unavailable"
    sgn = 1 if side == "long" else -1
    lean = (50 - pr["sell"]) * sgn  # >0 = volume on the trade's side
    votes = (1 if lean >= 10 else -1 if lean <= -10 else 0)
    votes += 1 if (pr["last"] - pr["vwap"]) * sgn > 0 else -1
    votes += {"rising": 1, "falling": -1}.get(pr["trend"], 0) * sgn
    verdict = ("AGREES with the %s" % side if votes >= 2 else
               "AGAINST the %s" % side if votes <= -1 else "MIXED")
    return "sell %d%% / buy %d%% of volume, price %.2f %s VWAP %.2f, last 3 bars %s -> %s" % (
        pr["sell"], 100 - pr["sell"], pr["last"], "above" if pr["last"] > pr["vwap"] else "below",
        pr["vwap"], pr["trend"], verdict)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--at")
    ap.add_argument("--max-age", type=int, default=10)
    ap.add_argument("--paper", action="store_true", help="paper trade: no one-trade check, logs to trader/paper_journal.json")
    ap.add_argument("--exclude", default="", help="comma-separated symbol prefixes to skip, e.g. ADANI,AMBUJACEM,ACC")
    a = ap.parse_args()
    excl = [x.strip().upper() for x in a.exclude.split(",") if x.strip()]
    now = datetime.datetime.now(IST)
    if a.at:
        h, m = map(int, a.at.split(":"))
        now = now.replace(hour=h, minute=m, second=0, microsecond=0)
    print("== Morning run %s IST | capital Rs %s x%d = Rs %s max position | max loss Rs %s ==" % (
        now.strftime("%Y-%m-%d %H:%M"), f"{CAPITAL:,}", LEVERAGE, f"{CAPITAL * LEVERAGE:,}", f"{MAX_LOSS:,}"))
    # 1. rules gate
    if not (T(9, 30) <= now.time() < T(14, 15)):
        print("OUTSIDE the 9:30-14:15 entry window: no new trade. (Exits are always allowed.)")
        return
    if a.paper:
        print("PAPER MODE: nothing to place in Groww; the pick is recorded in trader/paper_journal.json.")
    if os.path.exists("trader/journal.json") and not a.at and not a.paper:
        if any(t.get("date") == now.date().isoformat() for t in json.load(open("trader/journal.json"))):
            print("A trade is already logged today: one trade per day, so no new entry.")
            return
    # 2. scan
    rows, stale, failed, exdiv = ls.scan(now, a.max_age)
    print("Scan: %d fresh signals, %d stale/invalid dropped, %d fetch failures." % (len(rows), stale, failed))
    if excl:
        kept = [r for r in rows if not any(r["symbol"].upper().startswith(x) for x in excl)]
        print("Excluded by you (%s): %d signals dropped." % (",".join(excl), len(rows) - len(kept)))
        rows = kept
    for e in exdiv:
        print("  note:", e)
    # market-trend COMPARISON (user, 2026-11-25; briefly a filter, reverted to compare-only the same day
    # after ADANIENSOL reached its target once the Nifty turned). Signals against the Nifty's move since
    # the open are flagged, not dropped; rate_call already scores them -1.
    # Backtest 08-21..11-18: against -Rs177/trade (34% win), flat -97 (36%), with -20 (41%); all 6 setups worse against.
    nchg = nifty_change()
    if nchg is None:
        print("Market trend: Nifty direction unavailable (check it yourself).")
    else:
        against = [r for r in rows if nchg * (1 if r["plan"]["side"] == "long" else -1) < -0.15]
        print("Market trend: Nifty %+.2f%% since the open. %d signal(s) go AGAINST it%s. Backtest: against -Rs177/trade "
              "(34%% win) vs with -Rs20 (41%%); compare, not a filter." % (
                  nchg, len(against), " (%s)" % ", ".join(sorted({r["symbol"].replace(".NS", "") for r in against}))[:150]
                  if against else ""))
    if not rows:
        print("\nNo fresh signal right now. Re-run in 5-10 minutes, or no trade today.")
        return
    # 3. the user's rule
    st, best = setup_rank()
    print("\nSetup ranking (backtest %s to %s, slippage %.3f%% per fill, after Groww charges):" % (
        st["sessions"][0], st["sessions"][1], st["slippage_pct"]))
    order = sorted(best, key=lambda n: -best[n]["avg_net"])
    for n in order:
        b = best[n]
        print("  %-26s best exit %-6s avg net per trade Rs %+.0f over %d trades (halves Rs %+d / %+d)" % (
            n, b["exit"], b["avg_net"], b["trades"], b["half1"], b["half2"]))
    # rate EVERY fresh signal (long and short, all setups), then pick: highest rating ->
    # best-tested setup -> freshest -> random (least-liquid quarter excluded). User's rule, 2026-11-19.
    import random
    hist = stock_hist()
    for r in rows:
        r["score"], r["grade"], r["why"], r["raw"] = rate_call(r, rows, best[r["setup"]], nchg, hist)
    key = lambda r: (r["score"], r["raw"], best[r["setup"]]["avg_net"])  # noqa: E731
    top = max(key(r) for r in rows)
    cands = [r for r in rows if key(r) == top]
    fresh = min(r["age_min"] for r in cands)
    tied = [r for r in cands if r["age_min"] == fresh]
    n_tied = len(tied)
    if n_tied > 2:
        liq_cut = sorted(r["liq_cr"] for r in tied)[n_tied // 4]
        pool = [r for r in tied if r["liq_cr"] >= liq_cut] or tied
    else:
        pool = tied
    pick = random.SystemRandom().choice(pool)
    b = best[pick["setup"]]
    print("\nYour rule (highest rating, then uncapped evidence score, then best-tested setup, then freshest, then random) -> %s %s: %s, signal %s (%d min ago)." % (
        pick["plan"]["side"].upper(), pick["symbol"], pick["setup"], pick["signal_time"], pick["age_min"]))
    if n_tied > 1:
        print("  NOTE: %d equally rated signals tied on time; picked at random from %d of them (least liquid excluded).\n"
              "  In testing no tie-breaker beat random; which tied stock you get is close to a coin toss." % (n_tied, len(pool)))
    if b["avg_net"] < 0:
        print("  WARNING: this setup's tested average is NEGATIVE after slippage (Rs %+.0f/trade). "
              "No tested setup currently has a positive edge after realistic costs." % b["avg_net"])
    grade, why = pick["grade"], pick["why"]
    print("\n  CALL QUALITY: %s" % grade)
    for w in why:
        print("    - %s" % w)
    print("\n  BUY/SELL PRESSURE (your rule: compare on every call): %s" % pressure_text(pressure(pick["symbol"], now), pick["plan"]["side"]))
    # 4. news
    try:
        hl = news(pick["company"].replace(" Ltd.", "").replace(" Limited", ""))
    except Exception as e:  # noqa: BLE001
        hl = [("", "news fetch failed: %s" % e)]
    print("\nNews (Google News, last 2 days) for %s:" % pick["company"])
    for d, t in hl or [("", "no headlines found")]:
        print("  %s | %s" % (d, t[:120]))
    print("  Check for results, board meetings, dividends or block deals before entering.")
    # 5. ticket
    p = pick["plan"]
    sym = pick["symbol"].replace(".NS", "")
    entry_side, exit_side = ("BUY", "SELL") if p["side"] == "long" else ("SELL", "BUY")
    print("\n--- GROWW TICKET (manual entry; only if YOU decide to take it) ---")
    print("  %s %d %s | Intraday (MIS) | LIMIT %.2f" % (entry_side, p["qty"], sym, p["entry"]))
    print("  attach Stop-loss : %s trigger %.2f (SL-M)" % (exit_side, p["stop"]))
    if b["exit"] == "hold":
        print("  Target           : NONE attached - this setup tested best as stop + hold to 15:00.")
        print("                     (Target 1 for your 1.5x rule check: %.2f, profit Rs %d.)" % (p["target"], p["net_profit"]))
    else:
        print("  attach Target    : %s limit %.2f" % (exit_side, p["target"]))
    print("  Time exit        : %s %d at MARKET by 15:00 if still open" % (exit_side, p["qty"]))
    print("  Position Rs %s | loss at stop Rs %d | profit at target Rs %d | charges ~Rs %d" % (
        f"{p['position']:,}", p["net_loss"], p["net_profit"], p["charges"]))
    print("  Price still beyond trigger: %.2f vs %s %.2f. Re-run if the price moves before you order." % (
        pick["last"], pick["level_name"], pick["level"]))
    print("  Check Groww's MIS margin for %s; if it needs more than Rs %s, reduce the quantity." % (sym, f"{CAPITAL:,}"))
    if a.paper and not a.at:
        path = "trader/paper_journal.json"
        pj = json.load(open(path)) if os.path.exists(path) else []
        pj.append(dict(date=now.date().isoformat(), entry_time=now.strftime("%H:%M:%S"), symbol=pick["symbol"],
                       setup=pick["setup"], call_quality=pick["grade"].split(" - ")[0], side=p["side"], qty=p["qty"],
                       entry=p["entry"], stop=p["stop"], target=p["target"] if b["exit"] != "hold" else None,
                       exit_rule="stop/target or 15:00" if b["exit"] != "hold" else "stop or 15:00",
                       planned_net_loss=p["net_loss"], result=None))
        json.dump(pj, open(path, "w"), indent=1)
        print("\n  PAPER TRADE RECORDED in %s (entry at the live price %.2f)." % (path, p["entry"]))
    others = [r for r in rows if r is not pick]
    if others:
        print("\nOther fresh signals (for reference, not picks):")
        others.sort(key=lambda r: (-r["score"], -r["raw"], -best[r["setup"]]["avg_net"]))
        for r in others[:10]:
            q = r["plan"]
            print("  %-11s %-26s %s %-5s %d @%.2f stop %.2f loss %d | %s (evidence %+d)" % (
                r["symbol"].replace(".NS", ""), r["setup"], r["signal_time"], q["side"], q["qty"], q["entry"],
                q["stop"], q["net_loss"], r["grade"].split(" - ")[0], r["raw"] - 2))
            print("              history %s" % hist_text(hist.get("%s|%s" % (r["setup"], r["symbol"]))))
            print("              pressure %s" % pressure_text(pressure(r["symbol"], now), q["side"]))


if __name__ == "__main__":
    main()
