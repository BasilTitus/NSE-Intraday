"""Local trading web app (2026-11-25). Standard library only.

  python app/server.py          then open the printed URL on the laptop or the phone (same Wi-Fi)

Pages: Today (run the morning scan), Trade (live monitor with phone alerts), Check (buy/sell
pressure + market trend for any stock), Journal, Alerts (ntfy setup).
It never places orders: every trade is still entered by hand on Groww.
Alerts go to the free ntfy app (https://ntfy.sh) on a random topic stored in app/config.json.
While a trade is being monitored, Windows is asked not to idle-sleep (a closed lid still sleeps).
"""
import os, sys, json, time, secrets, socket, threading, datetime, subprocess, re, ctypes, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
os.chdir(ROOT)
sys.path.insert(0, ROOT)
from nse_scan import fetch, fees, IST, LEVERAGE, MAX_LOSS  # noqa: E402
import morning  # noqa: E402

PORT = 8765
CFG_PATH = os.path.join(APP, "config.json")
STATE_PATH = os.path.join(APP, "state.json")
JOURNAL = "trader/journal.json"
PAPER = "trader/paper_journal.json"
LOCK = threading.Lock()


def now_ist():
    return datetime.datetime.now(IST)


def capital():
    """Read CAPITAL from nse_scan.py each time, so a balance update needs no restart."""
    m = re.search(r"CAPITAL, LEVERAGE, MAX_LOSS, RR_NET = (\d+)", open("nse_scan.py", encoding="utf-8").read())
    return int(m.group(1)) if m else None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def config():
    cfg = load_json(CFG_PATH, {})
    changed = False
    if "key" not in cfg:
        cfg["key"] = secrets.token_urlsafe(9)
        changed = True
    if "ntfy_topic" not in cfg:
        cfg["ntfy_topic"] = "nse-trade-" + secrets.token_hex(6)
        changed = True
    if changed:
        save_json(CFG_PATH, cfg)
    return cfg


CFG = config()


# ---------------------------------------------------------------- alerts
def send_alert(title, msg, priority="default", tags=""):
    """Push to the ntfy app. Returns (ok, error)."""
    try:
        req = urllib.request.Request("https://ntfy.sh/" + CFG["ntfy_topic"], data=msg.encode("utf-8"), method="POST",
                                     headers={"Title": title, "Priority": priority, "Tags": tags})
        urllib.request.urlopen(req, timeout=10).read()
        return True, None
    except Exception as e:  # noqa: BLE001
        return False, str(e)


# ---------------------------------------------------------------- keep awake
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def keep_awake(on):
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- trade monitor
class Monitor:
    """Watches one open trade: price, net P&L after charges, alerts once per event."""

    def __init__(self):
        self.trade = None      # dict: symbol, side, entry, stop, target, qty, paper, journal_index, started
        self.status = {}
        self.log = []
        self.sent = set()
        self.thread = None
        self.stop_flag = threading.Event()

    def note(self, text, alert=None, priority="default", tags=""):
        t = now_ist().strftime("%H:%M:%S")
        entry = {"t": t, "text": text}
        if alert:
            ok, err = send_alert(alert, text, priority, tags)
            entry["alert"] = "sent" if ok else "FAILED: %s" % err
        self.log.append(entry)
        self.log = self.log[-200:]

    def once(self, key, text, title, priority="default", tags=""):
        if key not in self.sent:
            self.sent.add(key)
            self.note(text, title, priority, tags)

    def net(self, px):
        tr = self.trade
        q, e = tr["qty"], tr["entry"]
        if tr["side"] == "long":
            return q * (px - e) - fees(q * e, q * px)
        return q * (e - px) - fees(q * px, q * e)

    def start(self, trade, resumed=False):
        self.stop()
        self.trade = trade
        self.sent = set(trade.get("sent", []))
        self.log = [] if not resumed else self.log
        self.status = {}
        self.stop_flag = threading.Event()
        save_json(STATE_PATH, trade)
        sgn = "short" if trade["side"] == "short" else "long"
        self.note("%s monitoring %s %s %d @ %.2f, stop %.2f, target %s" % (
            "Resumed" if resumed else "Started", sgn.upper(), trade["symbol"], trade["qty"], trade["entry"],
            trade["stop"], "%.2f" % trade["target"] if trade.get("target") else "none (hold to 15:00)"),
            None if resumed else "Trade monitor on", "default", "eyes")
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        if self.thread and self.thread.is_alive():
            self.stop_flag.set()
            self.thread.join(timeout=5)
        self.thread = None

    def clear(self):
        self.stop()
        self.trade = None
        self.status = {}
        try:
            os.remove(STATE_PATH)
        except OSError:
            pass

    def run(self):
        keep_awake(True)
        tr = self.trade
        sym = tr["symbol"] if tr["symbol"].endswith(".NS") else tr["symbol"] + ".NS"
        sgn = 1 if tr["side"] == "long" else -1
        risk = abs(tr["entry"] - tr["stop"])
        started = datetime.datetime.fromisoformat(tr["started"])
        last = None
        try:
            while not self.stop_flag.is_set():
                n = now_ist()
                if last and (n - last).total_seconds() > 180:
                    self.note("Monitor was paused for %d min (laptop asleep?). Check Groww: alerts may have been missed."
                              % ((n - last).total_seconds() // 60), "Monitor paused", "high", "warning")
                last = n
                try:
                    ts, q, meta = fetch(sym, "1d", "5m")
                    px = meta["regularMarketPrice"]
                    since = started.timestamp() - 300
                    hs = [h for t, h in zip(ts, q["high"]) if h is not None and t >= since] + [px]
                    lws = [lo for t, lo in zip(ts, q["low"]) if lo is not None and t >= since] + [px]
                except Exception as e:  # noqa: BLE001
                    self.status.update(error="price fetch failed: %s" % e, checked=n.strftime("%H:%M:%S"))
                    self.stop_flag.wait(30)
                    continue
                best = max(hs) if sgn == 1 else min(lws)
                worst = min(lws) if sgn == 1 else max(hs)
                net = self.net(px)
                tgt = tr.get("target")
                self.status = dict(price=px, net=round(net), checked=n.strftime("%H:%M:%S"), best=best, worst=worst,
                                   to_stop=round((px - tr["stop"]) * sgn, 2),
                                   to_target=round((tgt - px) * sgn, 2) if tgt else None, error=None)
                name = sym.replace(".NS", "")
                if (worst - tr["stop"]) * sgn <= 0:
                    self.once("stop", "%s touched the stop %.2f (worst %.2f). Check Groww: the SL-M has probably filled. "
                              "Net about Rs %.0f." % (name, tr["stop"], worst, self.net(tr["stop"])),
                              "STOP HIT: " + name, "urgent", "rotating_light")
                elif tgt and (best - tgt) * sgn >= 0:
                    self.once("target", "%s touched the target %.2f (best %.2f). Check Groww. Net about Rs %.0f." % (
                        name, tgt, best, self.net(tgt)), "TARGET HIT: " + name, "high", "tada")
                else:
                    if risk and (px - tr["stop"]) * sgn <= 0.3 * risk:
                        self.once("near_stop", "%s at %.2f is close to the stop %.2f. Net now Rs %.0f." % (
                            name, px, tr["stop"], net), "Near stop: " + name, "high", "warning")
                    if tgt and risk and (tgt - px) * sgn <= 0.3 * risk:
                        self.once("near_target", "%s at %.2f is close to the target %.2f. Net now Rs %.0f." % (
                            name, px, tgt, net), "Near target: " + name, "default", "chart_with_upwards_trend")
                if n.time() >= datetime.time(14, 50):
                    self.once("t1450", "14:50 - exit %s by 15:00 (net now Rs %.0f)." % (name, net),
                              "Exit by 15:00: " + name, "high", "alarm_clock")
                if n.time() >= datetime.time(15, 0):
                    self.once("t1500", "15:00 - close %s NOW at market if it is still open." % name,
                              "15:00 EXIT NOW: " + name, "urgent", "alarm_clock")
                tr["sent"] = sorted(self.sent)
                save_json(STATE_PATH, tr)
                self.stop_flag.wait(30)
        finally:
            keep_awake(False)


MON = Monitor()


# ---------------------------------------------------------------- scan
def parse_ticket(out):
    t = {}
    m = re.search(r"-> (LONG|SHORT) (\S+?)(?:\.NS)?: ([^,]+), signal", out)
    if m:
        t.update(side=m.group(1).lower(), symbol=m.group(2), setup=m.group(3).strip())
    m = re.search(r"\n  (BUY|SELL) (\d+) (\S+) \| Intraday \(MIS\) \| LIMIT ([\d.]+)", out)
    if m:
        t.update(qty=int(m.group(2)), symbol=m.group(3), entry=float(m.group(4)))
    m = re.search(r"Stop-loss : \w+ trigger ([\d.]+)", out)
    if m:
        t["stop"] = float(m.group(1))
    m = re.search(r"attach Target\s+: \w+ limit ([\d.]+)", out) or re.search(r"Target 1 for your 1.5x rule check: ([\d.]+)", out)
    if m:
        t["target"] = float(m.group(1))
    m = re.search(r"CALL QUALITY: ([A-Z ]+?) -", out)
    if m:
        t["call_quality"] = m.group(1).strip()
    return t if "entry" in t else None


def run_scan(paper=False, max_age=10):
    cmd = [sys.executable, "morning.py", "--max-age", str(int(max_age))]
    if paper:
        cmd.append("--paper")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, timeout=600)
    out = p.stdout + (("\n" + p.stderr) if p.returncode else "")
    return dict(output=out, ticket=parse_ticket(out), ran=now_ist().strftime("%H:%M:%S"))


# ---------------------------------------------------------------- check a stock
def check_stock(sym, side):
    sym = sym.upper().strip()
    if not sym.endswith(".NS"):
        sym += ".NS"
    n = now_ist()
    pr = morning.pressure(sym, n)
    nchg = morning.nifty_change()
    res = dict(symbol=sym.replace(".NS", ""), pressure=morning.pressure_text(pr, side) if pr else "no data",
               nifty=None if nchg is None else round(nchg, 2))
    if pr:
        res.update(price=pr["last"], vwap=round(pr["vwap"], 2), sell=pr["sell"], trend=pr["trend"])
    if nchg is not None:
        sgn = 1 if side == "long" else -1
        res["market"] = "WITH" if nchg * sgn > 0.15 else "AGAINST" if nchg * sgn < -0.15 else "FLAT"
    try:
        ts, q, meta = fetch(sym, "1d", "5m")
        bars = [dict(t=datetime.datetime.fromtimestamp(t, IST).strftime("%H:%M"), o=q["open"][i], h=q["high"][i],
                     l=q["low"][i], c=q["close"][i], v=q["volume"][i] or 0)
                for i, t in enumerate(ts) if q["close"][i] is not None and q["open"][i] is not None]
        res.update(bars=bars, prev_close=meta.get("chartPreviousClose"),
                   day_high=max(b["h"] for b in bars), day_low=min(b["l"] for b in bars))
    except Exception as e:  # noqa: BLE001
        res["error"] = str(e)
    return res


# ---------------------------------------------------------------- journal
def plan_numbers(side, entry, stop, target, qty):
    if side == "long":
        loss = qty * (entry - stop) + fees(qty * entry, qty * stop)
        prof = qty * (target - entry) - fees(qty * entry, qty * target) if target else None
        ch = fees(qty * entry, qty * (target or stop))
    else:
        loss = qty * (stop - entry) + fees(qty * stop, qty * entry)
        prof = qty * (entry - target) - fees(qty * target, qty * entry) if target else None
        ch = fees(qty * (target or stop), qty * entry)
    return round(loss), None if prof is None else round(prof), round(ch)


def open_trade(d):
    side = d["side"]
    entry, stop, qty = float(d["entry"]), float(d["stop"]), int(d["qty"])
    target = float(d["target"]) if d.get("target") not in (None, "", 0) else None
    if side == "long" and stop >= entry or side == "short" and stop <= entry:
        raise ValueError("stop must be below the entry for a long and above it for a short")
    sym = d["symbol"].upper().replace(".NS", "")
    loss, prof, ch = plan_numbers(side, entry, stop, target, qty)
    n = now_ist()
    paper = bool(d.get("paper"))
    warn = []
    if loss > MAX_LOSS:
        warn.append("planned loss Rs %d is above the Rs %d limit" % (loss, MAX_LOSS))
    if prof is not None and prof < 1.5 * loss:
        warn.append("target gives %.2fx the loss, below the 1.5x rule" % (prof / loss))
    with LOCK:
        path = PAPER if paper else JOURNAL
        j = load_json(path, [])
        if not paper and any(t.get("date") == n.date().isoformat() for t in j):
            warn.append("a real trade is already logged today (1 trade per day rule)")
        if paper:
            j.append(dict(date=n.date().isoformat(), entry_time=n.strftime("%H:%M:%S"), symbol=sym + ".NS",
                          setup=d.get("setup") or "manual", call_quality=d.get("call_quality") or "", side=side,
                          qty=qty, entry=entry, stop=stop, target=target,
                          exit_rule="stop/target or 15:00", planned_net_loss=loss, result=None, exit=None,
                          exit_reason=None, source="app"))
        else:
            j.append(dict(date=n.date().isoformat(), symbol=sym + ".NS", setup=d.get("setup") or "manual",
                          call_quality=d.get("call_quality") or "", side=side, product="MIS", qty=qty,
                          entry_fill=entry, stop=stop, target=target, time_exit="15:00", planned_net_loss=loss,
                          planned_net_profit=prof, est_charges=ch, exit_fill=None, exit_reason=None,
                          gross_pnl=None, actual_charges=None, net_pnl=None, followed_plan=True,
                          notes=(d.get("notes") or "") + " Logged from the app %s." % n.strftime("%H:%M")))
        save_json(path, j)
        idx = len(j) - 1
    MON.start(dict(symbol=sym, side=side, entry=entry, stop=stop, target=target, qty=qty, paper=paper,
                   journal_index=idx, started=n.isoformat(), sent=[]))
    return dict(ok=True, planned_loss=loss, planned_profit=prof, charges=ch, warnings=warn)


def close_trade(d):
    tr = MON.trade
    if not tr:
        raise ValueError("no open trade")
    px = float(d["exit_fill"])
    reason = d.get("reason") or "manual exit"
    q, e = tr["qty"], tr["entry"]
    if tr["side"] == "long":
        gross, ch = q * (px - e), fees(q * e, q * px)
    else:
        gross, ch = q * (e - px), fees(q * px, q * e)
    with LOCK:
        path = PAPER if tr.get("paper") else JOURNAL
        j = load_json(path, [])
        k = tr.get("journal_index")
        if k is None or k >= len(j) or j[k].get("symbol", "").replace(".NS", "") != tr["symbol"]:
            raise ValueError("journal entry for this trade not found; nothing written")
        if tr.get("paper"):
            j[k].update(exit=px, exit_reason=reason, result=round(gross - ch, 2))
        else:
            j[k].update(exit_fill=px, exit_reason=reason + " (logged from the app)", gross_pnl=round(gross, 2),
                        actual_charges=round(ch, 2), net_pnl=round(gross - ch, 2))
        save_json(path, j)
    MON.note("Closed at %.2f: gross Rs %.2f, charges Rs %.2f, net Rs %.2f" % (px, gross, ch, gross - ch))
    MON.clear()
    return dict(ok=True, gross=round(gross, 2), charges=round(ch, 2), net=round(gross - ch, 2))


def journal_view():
    real = load_json(JOURNAL, [])
    paper = load_json(PAPER, [])
    closed = [t for t in real if t.get("net_pnl") is not None]
    wins = [t["net_pnl"] for t in closed if t["net_pnl"] > 0]
    losses = [t["net_pnl"] for t in closed if t["net_pnl"] <= 0]
    return dict(real=real, paper=paper, totals=dict(
        trades=len(closed), wins=len(wins), losses=len(losses),
        gross=round(sum(t.get("gross_pnl") or 0 for t in closed), 2),
        charges=round(sum(t.get("actual_charges") or 0 for t in closed), 2),
        net=round(sum(t["net_pnl"] for t in closed), 2),
        avg_win=round(sum(wins) / len(wins), 2) if wins else None,
        avg_loss=round(sum(losses) / len(losses), 2) if losses else None))


def status():
    n = now_ist()
    cap = capital()
    nchg = morning.nifty_change()
    real = load_json(JOURNAL, [])
    today = [t for t in real if t.get("date") == n.date().isoformat()]
    return dict(time=n.strftime("%H:%M:%S"), date=n.date().isoformat(), capital=cap,
                max_position=cap * LEVERAGE if cap else None, max_loss=MAX_LOSS,
                window=("open" if datetime.time(9, 30) <= n.time() < datetime.time(14, 15) else "closed"),
                nifty=None if nchg is None else round(nchg, 2), traded_today=len(today),
                trade=MON.trade, monitor=MON.status, log=MON.log[-40:], topic=CFG["ntfy_topic"])


# ---------------------------------------------------------------- http
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def authed(self, qs):
        if qs.get("key", [""])[0] == CFG["key"]:
            return True
        ck = self.headers.get("Cookie", "")
        return ("tk=" + CFG["key"]) in ck

    def send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if not self.authed(qs):
            return self.send(403, b"Open the full link printed by the app (it includes ?key=...).", "text/plain")
        try:
            if u.path in ("/", "/index.html"):
                html = open(os.path.join(APP, "index.html"), "rb").read()
                return self.send(200, html, "text/html; charset=utf-8",
                                 {"Set-Cookie": "tk=%s; Path=/; Max-Age=31536000; SameSite=Strict" % CFG["key"]})
            if u.path == "/api/status":
                return self.send(200, status())
            if u.path == "/api/journal":
                return self.send(200, journal_view())
            if u.path == "/api/check":
                return self.send(200, check_stock(qs.get("symbol", [""])[0], qs.get("side", ["long"])[0]))
            self.send(404, {"error": "not found"})
        except Exception as e:  # noqa: BLE001
            self.send(500, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        if not self.authed(parse_qs(u.query)):
            return self.send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            d = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/scan":
                return self.send(200, run_scan(bool(d.get("paper")), d.get("max_age", 10)))
            if u.path == "/api/trade/open":
                return self.send(200, open_trade(d))
            if u.path == "/api/trade/close":
                return self.send(200, close_trade(d))
            if u.path == "/api/trade/stop-monitor":
                MON.clear()
                return self.send(200, {"ok": True})
            if u.path == "/api/alert/test":
                ok, err = send_alert("Test alert", "Alerts from your trading app are working.", "default", "white_check_mark")
                return self.send(200, {"ok": ok, "error": err})
            self.send(404, {"error": "not found"})
        except Exception as e:  # noqa: BLE001
            self.send(400, {"error": str(e)})


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


def main():
    st = load_json(STATE_PATH, None)
    if st and st.get("started", "")[:10] == now_ist().date().isoformat():
        MON.start(st, resumed=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    print("Trading app running.")
    print("  On this laptop : http://localhost:%d/?key=%s" % (PORT, CFG["key"]))
    print("  On your phone  : http://%s:%d/?key=%s   (same Wi-Fi)" % (lan_ip(), PORT, CFG["key"]))
    print("  Alerts topic   : %s  (subscribe to it in the ntfy app)" % CFG["ntfy_topic"])
    print("Keep this window open. Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        MON.stop()
        keep_awake(False)


if __name__ == "__main__":
    main()
