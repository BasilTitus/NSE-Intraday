"""NSE pre-market scan (Nifty 100, .NS) using trader-scanner's setup rules.

Adapts the US-built trader-scanner to NSE per CLAUDE.md:
- universe = Nifty 100 constituents (trader/nifty100.csv), price filter Rs 50-1,500
- daily bars dated in IST, setups from scan.py's find_setups (same rules)
- adds opening-range stats (9:15-9:30 IST) from 5-minute bars and the
  Groww fee engine, to pre-check whether the 1.5x net reward:risk rule is reachable.

Usage: python nse_scan.py  -> trader/watchlist_nse.json + printed table
"""
import csv, json, math, sys, time, datetime, urllib.request, statistics

SCANNER = r"C:/Users/a/.claude/plugins/cache/day-trader-skill/day-trader-skill/2.0.0/trader-scanner"
sys.path.insert(0, SCANNER)
try:
    from scan import find_setups  # noqa: E402  (same setup rules as the skill)
except ImportError:  # laptop-only plugin; cloud sessions only need the helpers (morning.py)
    def find_setups(closes):
        raise SystemExit("nse_scan.py's own scan needs scan.py from the trader-scanner plugin "
                         "(laptop only). morning.py does not need it.")

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0"}
CAPITAL, LEVERAGE, MAX_LOSS, RR_NET = 21871, 5, 2000, 1.5
PMIN, PMAX = 50, 1500


def fees(buy_value, sell_value):
    """Groww round-trip charges per CLAUDE.md section 2."""
    brk = sum(min(20.0, max(5.0, 0.001 * v)) for v in (buy_value, sell_value))
    stt = round(0.00025 * sell_value)
    stamp = 0.00003 * buy_value
    exch = 0.0000327 * (buy_value + sell_value)
    gst = 0.18 * (brk + exch)
    return brk + stt + stamp + exch + gst


def fetch(sym, rng, interval):
    url = ("https://query2.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=%s"
           % (sym, rng, interval))
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                res = json.load(r)["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            return res["timestamp"], q, res.get("meta", {})
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 + 3 * attempt)
    raise err


def dividends(sym, rng="3mo"):
    """{date (IST): amount} of cash dividends by ex-date, from Yahoo chart events."""
    url = ("https://query2.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=1d&events=div"
           % (sym, rng))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    return {ist(int(k)).date(): v["amount"] for k, v in res.get("events", {}).get("dividends", {}).items()}


def news(company, days=2, limit=8):
    """Recent Google News RSS headlines for a company name: [(published, title)]."""
    import re, html, urllib.parse
    q = urllib.parse.quote('"%s" when:%dd' % (company, days))
    url = "https://news.google.com/rss/search?q=%s&hl=en-IN&gl=IN&ceid=IN:en" % q
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        x = r.read().decode("utf-8", "replace")
    items = re.findall(r"<item>.*?<title>(.*?)</title>.*?<pubDate>(.*?)</pubDate>", x, re.S)
    return [(d[5:22], html.unescape(t)) for t, d in items[:limit]]


def ist(ts):
    return datetime.datetime.fromtimestamp(ts, IST)


def daily(sym):
    ts, q, meta = fetch(sym, "6mo", "1d")
    rows = {}
    for i, t in enumerate(ts):
        if None in (q["close"][i], q["high"][i], q["low"][i]):
            continue
        rows[ist(t).date()] = dict(o=q["open"][i], h=q["high"][i], l=q["low"][i],
                                   c=q["close"][i], v=q["volume"][i] or 0)
    now = datetime.datetime.now(IST)
    if now.time() < datetime.time(15, 30):
        rows.pop(now.date(), None)  # today's bar is not complete until the close
    return [(d, rows[d]) for d in sorted(rows)], meta


def opening_ranges(sym):
    """Per day: 9:15-9:30 IST range (3 x 5m bars) and the rest-of-day high/low."""
    ts, q, _ = fetch(sym, "60d", "5m")
    days = {}
    for i, t in enumerate(ts):
        if q["close"][i] is None or q["high"][i] is None:
            continue
        dt = ist(t)
        days.setdefault(dt.date(), []).append((dt.time(), q["high"][i], q["low"][i], q["close"][i]))
    out = []
    for d, bars in sorted(days.items()):
        orb = [b for b in bars if datetime.time(9, 15) <= b[0] < datetime.time(9, 30)]
        rest = [b for b in bars if datetime.time(9, 30) <= b[0] < datetime.time(15, 0)]
        if len(orb) < 3 or len(rest) < 20:
            continue
        hi, lo = max(b[1] for b in orb), min(b[2] for b in orb)
        out.append(dict(date=d, hi=hi, lo=lo, width_pct=(hi - lo) / hi * 100,
                        rest_hi=max(b[1] for b in rest)))
    return out


def plan_check(price, or_width_pct):
    """Typical plan: entry at OR high, stop at OR midpoint (exit skill default)."""
    qty = int(CAPITAL * LEVERAGE // price)
    entry = price
    stop = entry * (1 - or_width_pct / 200)
    buy = qty * entry
    loss = qty * (entry - stop) + fees(buy, qty * stop)
    # smallest target where net profit >= 1.5 x net loss
    need_net = RR_NET * loss
    tgt = entry
    while True:
        tgt += 0.05
        if qty * (tgt - entry) - fees(buy, qty * tgt) >= need_net:
            break
    return dict(qty=qty, net_loss=round(loss, 1), target_move_pct=round((tgt / entry - 1) * 100, 2),
                fits_max_loss=loss <= MAX_LOSS)


def main():
    syms = [r["Symbol"] for r in csv.DictReader(open("trader/nifty100.csv", encoding="utf-8"))]
    hits, failed, skipped_price, scanned = [], [], 0, 0
    last_dates = {}
    for s in syms:
        y = s + ".NS"
        try:
            bars, meta = daily(y)
        except Exception as e:  # noqa: BLE001
            failed.append((y, str(e)[:60]))
            continue
        time.sleep(0.3)
        if len(bars) < 40:
            failed.append((y, "short history"))
            continue
        last_d, last = bars[-1]
        last_dates[last_d] = last_dates.get(last_d, 0) + 1
        if not (PMIN <= last["c"] <= PMAX):
            skipped_price += 1
            continue
        scanned += 1
        closes = [b["c"] for _, b in bars]
        tags, nums = find_setups(closes)
        trs = [max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"]))
               for (_, p), (_, b) in zip(bars[:-1], bars[1:])][-14:]
        atr_pct = sum(trs) / len(trs) / last["c"] * 100
        val_cr = statistics.mean(b["c"] * b["v"] for _, b in bars[-20:]) / 1e7
        if not tags:
            continue
        try:
            ors = opening_ranges(y)
        except Exception:  # noqa: BLE001
            ors = []
        time.sleep(0.3)
        orw = statistics.median(o["width_pct"] for o in ors) if ors else None
        # how often the rest of the day traded >= X% above the OR high (rough reach odds)
        hits.append(dict(symbol=y, name=s, setups=tags, close=round(last["c"], 2),
                         close_date=last_d.isoformat(), prev_high=round(last["h"], 2),
                         prev_low=round(last["l"], 2), rsi=round(nums["rsi"], 1),
                         atr_pct=round(atr_pct, 2), avg_value_cr=round(val_cr, 1),
                         or_width_med_pct=None if orw is None else round(orw, 2),
                         or_days=len(ors), _ors=ors))
    for h in hits:
        ors = h.pop("_ors")
        if h["or_width_med_pct"] is None:
            continue
        pc = plan_check(h["close"], h["or_width_med_pct"])
        h.update(pc)
        reach = [o for o in ors if (o["rest_hi"] / o["hi"] - 1) * 100 >= pc["target_move_pct"]]
        h["hist_reach_pct"] = round(100 * len(reach) / len(ors), 0)
    hits.sort(key=lambda h: -h["avg_value_cr"])
    as_of = max(last_dates, key=lambda d: (last_dates[d], d)).isoformat() if last_dates else None
    out = dict(mode="daily_nse", as_of=as_of, generated=datetime.datetime.now(IST).isoformat(timespec="minutes"),
               universe="Nifty 100", requested=len(syms), failed=failed, outside_price=skipped_price,
               scanned=scanned, hits=hits)
    json.dump(out, open("trader/watchlist_nse.json", "w"), indent=1, default=str)
    print("as_of %s | requested %d, failed %d, outside Rs50-1500 %d, scanned %d, matched a rule %d"
          % (as_of, len(syms), len(failed), skipped_price, scanned, len(hits)))
    print("%-14s %-28s %8s %5s %5s %6s %6s %4s %7s %7s %6s" % (
        "symbol", "setups", "close", "rsi", "atr%", "valCr", "ORw%", "qty", "netLoss", "tgtMv%", "reach%"))
    for h in hits:
        print("%-14s %-28s %8.2f %5.1f %5.2f %6.0f %6s %4s %7s %7s %6s" % (
            h["symbol"], ",".join(h["setups"])[:28], h["close"], h["rsi"], h["atr_pct"], h["avg_value_cr"],
            h.get("or_width_med_pct"), h.get("qty"), h.get("net_loss"), h.get("target_move_pct"),
            h.get("hist_reach_pct")))
    if failed:
        print("failed:", failed)


if __name__ == "__main__":
    main()
