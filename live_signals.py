"""Live signals for the tested setups, with the 2026-11-17 fixes:

- FRESH ONLY: a signal counts only if its bar closed within --max-age minutes (default 10)
  AND the price now is still on the right side of the trigger level
  (range edge for range/gap setups, VWAP for the VWAP setup).
- DIVIDENDS: yesterday's close is reduced by any dividend going ex today, so an
  ex-dividend drop is never read as a gap (the PFC 2026-11-17 mistake).
- LOG: every fresh signal is appended to trader/signal_log.jsonl for forward testing.
- REPLAY: --at HH:MM re-runs the scan as if it were that time today (for testing).

Plans use CLAUDE.md rules (qty = floor(5 x capital / entry), net loss <= max loss,
Target 1 = 1.5x net loss after Groww charges), re-priced at the current price.
Usage: python live_signals.py [--at 10:40] [--max-age 10] [--json]
"""
import argparse, csv, sys, json, math, time, datetime
sys.path.insert(0, ".")
from nse_scan import fetch, fees, ist, IST, CAPITAL, LEVERAGE, MAX_LOSS, RR_NET, dividends  # noqa: E402
import backtest_setups as bs  # noqa: E402

T = datetime.time
TICK = 0.05
SETUPS = [("Gap fade (toward fill)", bs.gap_fade), ("VWAP rejection (short)", bs.vwap_rejection_short),
          ("Short opening-range break", bs.orb_short), ("Long opening-range break", bs.orb_long),
          ("VWAP pullback (long)", bs.vwap_pullback), ("Gap and go (with gap)", bs.gap_go)]


def plan(entry, stop, side):
    sgn = 1 if side == "long" else -1
    stop = (math.floor(stop / TICK + 1e-9) if side == "long" else math.ceil(stop / TICK - 1e-9)) * TICK
    entry = round(round(entry / TICK) * TICK, 2)
    risk = (entry - stop) * sgn
    qty = int(CAPITAL * LEVERAGE // entry)
    if risk <= 0 or qty < 1:
        return None
    buy, sell = (qty * entry, qty * stop) if side == "long" else (qty * stop, qty * entry)
    loss = qty * risk + fees(buy, sell)
    tgt = round(entry + sgn * TICK, 2)
    while True:
        b2, s2 = (qty * entry, qty * tgt) if side == "long" else (qty * tgt, qty * entry)
        prof = qty * (tgt - entry) * sgn - fees(b2, s2)
        if prof >= RR_NET * loss:
            break
        tgt = round(tgt + sgn * TICK, 2)
    return dict(side=side, qty=qty, entry=entry, stop=round(stop, 2), target=round(tgt, 2),
                position=round(qty * entry), net_loss=round(loss), net_profit=round(prof),
                charges=round(fees(qty * entry, qty * entry)), stop_pct=round(risk / entry * 100, 2),
                target_pct=round(abs(tgt - entry) / entry * 100, 2), passes=loss <= MAX_LOSS)


def trigger_level(name, bars, side):
    """The level the price must stay beyond for the signal to still be valid."""
    if name.startswith("VWAP"):
        return bs.vwap_series(bars)[-1], "VWAP"
    orb = [b for b in bars if b["t"].time() < T(9, 30)]
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    return (hi, "range high") if side == "long" else (lo, "range low")


def scan(now, max_age):
    rows_meta = list(csv.DictReader(open("trader/nifty100.csv", encoding="utf-8")))
    names = {r["Symbol"] + ".NS": r["Company Name"] for r in rows_meta}
    out, stale, failed, exdiv = [], 0, 0, []
    for s in names:
        try:
            ts, q, meta = fetch(s, "5d", "5m")
        except Exception:  # noqa: BLE001
            failed += 1
            continue
        time.sleep(0.15)
        days = {}
        for i, t in enumerate(ts):
            if None in (q["close"][i], q["high"][i], q["low"][i]):
                continue
            dt = ist(t)
            if dt.second or dt.minute % 5 or dt + datetime.timedelta(minutes=5) > now:
                continue  # off-grid live tick, or bar not complete at `now`
            days.setdefault(dt.date(), []).append(dict(t=dt, h=q["high"][i], l=q["low"][i], c=q["close"][i],
                                                       v=q["volume"][i] or 0))
        if now.date() not in days or len(days) < 2:
            continue
        bars = sorted(days[now.date()], key=lambda b: b["t"])
        last = bars[-1]["c"]
        live = meta.get("regularMarketPrice")
        if live and abs((now - datetime.datetime.now(IST)).total_seconds()) < 120:
            last = float(live)  # live run: judge validity and re-price at the live price, not the last bar
        if not (50 <= last <= 1500) or len(bars) < 3:
            continue
        prev_days = sorted(d for d in days if d < now.date())
        prev = prev_days[-1]
        pc = days[prev][-1]["c"]
        # liquidity: average daily traded value (Rs) over the previous sessions in the 5-day window
        liq = sum(sum(b["c"] * b["v"] for b in days[d]) for d in prev_days) / len(prev_days)
        ctx = dict(pc=pc)
        for name, fn in SETUPS:
            sig = fn(bars, ctx)
            if not sig:
                continue
            if name.startswith("Gap"):  # only gap setups depend on the prior close: check dividends
                try:
                    dv = dividends(s, "1mo").get(now.date(), 0.0)
                except Exception:  # noqa: BLE001
                    dv = 0.0
                if dv:
                    exdiv.append("%s ex-dividend Rs %.2f today" % (s, dv))
                    sig = fn(bars, dict(pc=pc - dv))
                    if not sig:
                        continue
            k, side, stop = sig
            sig_time = bars[k]["t"] + datetime.timedelta(minutes=5)
            age = (now - sig_time).total_seconds() / 60
            level, level_name = trigger_level(name, bars, side)
            valid = last > level if side == "long" else last < level
            p = plan(last, stop, side)
            row = dict(symbol=s, company=names[s], setup=name, signal_time=sig_time.strftime("%H:%M"),
                       age_min=round(age), last=round(last, 2), level=round(level, 2), level_name=level_name,
                       still_valid=valid, prev_close=round(pc, 2), liq_cr=round(liq / 1e7, 1), plan=p)
            if age <= max_age and valid and p and p["passes"]:
                out.append(row)
            else:
                stale += 1
    return out, stale, failed, exdiv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", help="replay as of HH:MM today (IST)")
    ap.add_argument("--max-age", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    now = datetime.datetime.now(IST)
    if a.at:
        h, m = map(int, a.at.split(":"))
        now = now.replace(hour=h, minute=m, second=0, microsecond=0)
    rows, stale, failed, exdiv = scan(now, a.max_age)
    rows.sort(key=lambda r: r["age_min"])
    if not a.at:
        with open("trader/signal_log.jsonl", "a") as f:
            for r in rows:
                f.write(json.dumps(dict(date=now.date().isoformat(), logged=now.strftime("%H:%M"), **r)) + "\n")
    json.dump(dict(as_of=now.isoformat(timespec="minutes"), rows=rows), open("trader/live_signals.json", "w"),
              indent=1, default=str)
    if a.json:
        print(json.dumps(dict(as_of=now.strftime("%H:%M"), fresh=rows, stale_or_failing=stale, failed=failed,
                              exdiv=exdiv), default=str))
        return
    print("as of %s IST: %d fresh signals (<= %d min old, price still beyond trigger, passes rules); "
          "%d stale/invalid dropped; %d fetch failures" % (now.strftime("%H:%M"), len(rows), a.max_age, stale, failed))
    for e in exdiv:
        print("  note:", e)
    for r in rows:
        p = r["plan"]
        print("%-14s %-26s %s (%2d min) last %.2f vs %s %.2f | %s %d @%.2f stop %.2f tgt %.2f loss %d prof %d" % (
            r["symbol"], r["setup"], r["signal_time"], r["age_min"], r["last"], r["level_name"], r["level"],
            p["side"], p["qty"], p["entry"], p["stop"], p["target"], p["net_loss"], p["net_profit"]))


if __name__ == "__main__":
    main()
