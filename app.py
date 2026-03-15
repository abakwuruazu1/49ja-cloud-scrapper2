import os, json, time, threading, re
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
import requests

PORT = int(os.environ.get("PORT", 3000))
INTERVAL = 35  # seconds

GAME_URL = "https://logigames.bet9ja.com/Games/Launcher?gameId=11000&provider=0&pff=1&skin=201"
CNT = "https://cnt.bet9ja.com"

APIS = [
    "/api/v1/games/11000/draws/latest",
    "/api/games/11000/result/latest",
    "/api/draw/latest?gameId=11000",
    "/api/v1/draw/11000/current",
    "/api/results?gameId=11000",
    "/api/game/result/11000",
    "/api/v1/lottery/11000/draw",
    "/api/live/11000",
    "/games/api/draw/current?gameId=11000",
    "/api/game/11000/result",
    "/api/draws/11000",
    "/api/v2/games/11000/draws",
    "/api/v1/game-results/11000",
]

H = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/121.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://cnt.bet9ja.com/",
    "Origin": "https://cnt.bet9ja.com",
}

CM = {}
for b in range(1, 50):
    CM[b] = "RED" if (b-1)%3==0 else "BLUE" if (b-1)%3==1 else "GREEN"
CM[49] = "YELLOW"
HEX = {"RED":"#ff3b5c","GREEN":"#00e676","BLUE":"#3d8aff","YELLOW":"#ffd600","NONE":"#9ca3af"}

def winner(b):
    cc = {"RED":0,"GREEN":0,"BLUE":0}
    for x in b:
        c = CM.get(x)
        if c in cc: cc[c] += 1
    if cc["RED"]>=3: return "RED"
    if cc["GREEN"]>=3: return "GREEN"
    if cc["BLUE"]>=3: return "BLUE"
    return "NONE"

def rng(b):
    s = sum(b)
    return ("HI" if s>=152 else "LO" if s<=148 else "MID"), s

draws = []
c_sigs = set(); c_ids = set()
lock = threading.Lock()
info = {"status":"starting","probes":0,"hits":0,"errors":0,"t0":time.time(),"last":None,"good_url":None}

DB = "draws.json"
def load():
    global draws
    try:
        if os.path.exists(DB):
            draws = json.load(open(DB))
            for d in draws:
                if d.get("balls"): c_sigs.add(sig(d["balls"]))
                if d.get("draw_id"): c_ids.add(str(d["draw_id"]))
            print(f"Loaded {len(draws)} draws")
    except: draws = []

def save():
    try: json.dump(draws, open(DB,"w"))
    except: pass

def sig(b): return ",".join(str(x) for x in sorted(b))

def valid(b):
    return isinstance(b,list) and len(b)==6 and all(isinstance(x,int) and 1<=x<=49 for x in b)

def ex_balls(data):
    if not data: return None
    if isinstance(data, list):
        n = [int(x) for x in data if str(x).isdigit() and 1<=int(x)<=49]
        if len(n)==6: return n
    if not isinstance(data, dict): return None
    for k in ["balls","numbers","drawn","draw","result","results","winningNumbers",
              "winning_numbers","drawnNumbers","drawn_numbers","drawBalls",
              "Numbers","WinningNumbers","Balls","DrawNumbers","winning","selection"]:
        v = data.get(k)
        if isinstance(v, list) and len(v)>=5:
            n = []
            for x in v:
                try:
                    nx = int(x.get("number") or x.get("value") or x.get("ball") or 0) if isinstance(x,dict) else int(x)
                    if 1<=nx<=49: n.append(nx)
                except: pass
            if len(n)==6: return n
    for w in ["data","result","draw","game","current","latest","last","response"]:
        v = data.get(w)
        if isinstance(v,dict):
            f = ex_balls(v)
            if f: return f
    for k in ["draws","results","history","items","records","entries","events"]:
        v = data.get(k)
        if isinstance(v,list) and len(v)>0:
            f = ex_balls(v[0])
            if f: return f
    return None

def ex_id(data):
    if not isinstance(data,dict): return None
    for k in ["drawId","draw_id","id","Id","DrawId","roundId","eventId","drawNumber",
              "draw_number","DrawNumber","sequenceId","game_id","gameId"]:
        v = data.get(k)
        if v is not None and len(str(v))>=3: return str(v)
    for w in ["data","result","draw","game"]:
        v = data.get(w)
        if isinstance(v,dict):
            f = ex_id(v)
            if f: return f
    return None

def capture(balls, draw_id, src):
    if not valid(balls): return False
    s = sig(balls); id_s = str(draw_id) if draw_id else None
    with lock:
        if s in c_sigs: return False
        if id_s and id_s in c_ids: return False
        c_sigs.add(s)
        if id_s: c_ids.add(id_s)
        r, total = rng(balls)
        entry = {"draw_id":id_s,"balls":balls,"winner":winner(balls),"sum":total,
                 "range":r,"colours":[CM.get(b,"?") for b in balls],
                 "captured_at":int(time.time()*1000),"src":src}
        draws.append(entry)
        info["hits"] += 1; info["last"] = entry
        save()
    print(f"CAPTURED #{id_s or '?'} | {' '.join(str(b) for b in balls)} | {winner(balls)} {total}({r}) | {src} | total={len(draws)}")
    return True

def try_url(url, sess):
    try:
        r = sess.get(url, headers=H, timeout=10)
        if r.status_code == 200:
            try:
                data = r.json()
                b = ex_balls(data)
                if b: return b, ex_id(data)
            except: pass
            try:
                t = r.text.strip()
                if t and t[0] in "{[":
                    data = json.loads(t)
                    b = ex_balls(data)
                    if b: return b, ex_id(data)
            except: pass
    except: pass
    return None, None

def loop():
    sess = requests.Session()
    try:
        sess.get(GAME_URL, headers=H, timeout=15)
        sess.get(CNT+"/", headers=H, timeout=10)
        print("Session established")
    except Exception as e:
        print(f"Session init: {e}")

    while True:
        info["probes"] += 1
        info["status"] = "probing"
        found = False

        # Try last known good URL first
        if info["good_url"]:
            b, did = try_url(info["good_url"], sess)
            if b:
                capture(b, did, "api")
                found = True

        # Try all API endpoints
        if not found:
            for path in APIS:
                url = CNT + path
                b, did = try_url(url, sess)
                if b:
                    info["good_url"] = url
                    print(f"Found API: {url}")
                    capture(b, did, f"api:{path.split('/')[-1][:12]}")
                    found = True
                    break

        # HTML fallback
        if not found:
            try:
                r = sess.get(GAME_URL, headers=H, timeout=20)
                for m in re.finditer(r'\{[^{}]{30,600}\}', r.text):
                    try:
                        data = json.loads(m.group())
                        b = ex_balls(data)
                        if b:
                            capture(b, ex_id(data), "html")
                            found = True
                            break
                    except: pass
            except Exception as e:
                info["errors"] += 1
                print(f"HTML error: {e}")

        up = int(time.time()-info["t0"])
        h, r2 = divmod(up, 3600); m, s2 = divmod(r2, 60)
        info["status"] = "watching"
        print(f"Probe #{info['probes']} | draws:{len(draws)} | uptime:{h:02d}:{m:02d}:{s2:02d}")
        time.sleep(INTERVAL)

def to_csv():
    rows = ["\ufeff#,Draw ID,Date,Time,Ball1,Ball2,Ball3,Ball4,Ball5,Ball6,C1,C2,C3,C4,C5,C6,Winner,Sum,Range"]
    for i, d in enumerate(draws):
        b = d.get("balls",[])
        dt = datetime.fromtimestamp(d.get("captured_at",0)/1000)
        rows.append(",".join([str(i+1), str(d.get("draw_id","")),
            dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S")] +
            [str(x) for x in b] + d.get("colours",[]) +
            [d.get("winner",""), str(d.get("sum",0)), d.get("range","")]))
    return "\r\n".join(rows)

class App(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, ctype, data):
        if isinstance(data, str): data = data.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = self.path.split("?")[0]

        if p == "/health":
            self.send(200, "application/json", '{"ok":true}')
            return

        if p == "/export/csv":
            csv = to_csv().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv;charset=utf-8")
            self.send_header("Content-Disposition", f'attachment;filename="49ja_{int(time.time())}.csv"')
            self.send_header("Content-Length", str(len(csv)))
            self.end_headers(); self.wfile.write(csv); return

        if p == "/api/draws":
            self.send(200, "application/json", json.dumps({"count":len(draws),"draws":draws[-1000:]}))
            return

        if p == "/api/stats":
            self.send(200, "application/json", json.dumps({**info,"total":len(draws),"uptime":int(time.time()-info["t0"])}))
            return

        # Dashboard
        last = draws[-1] if draws else None
        lw = winner(last["balls"]) if last else "NONE"
        lw_col = HEX.get(lw,"#9ca3af")
        today_ms = datetime.now().replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000
        today = sum(1 for d in draws if d.get("captured_at",0)>=today_ms)
        up = int(time.time()-info["t0"]); hh,rr = divmod(up,3600); mm,ss = divmod(rr,60)
        sc = "#00e676" if "watching" in info["status"] else "#ff9100"

        rows_html = ""
        for i,d in enumerate(reversed(draws[:300])):
            b = d.get("balls",[]); w = d.get("winner",""); r = d.get("range",""); s = d.get("sum",0)
            rc = "#ff9100" if r=="HI" else "#3d8aff" if r=="LO" else "#ffd600"
            dt = datetime.fromtimestamp(d.get("captured_at",0)/1000)
            balls_h = "".join(f'<div style="background:{HEX.get(CM.get(x,"?"),"#6b7290")};width:24px;height:24px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:9px;font-weight:700;color:#fff;margin:1px">{x}</div>' for x in b)
            rows_html += f'<tr><td style="padding:5px 8px;font-size:11px;color:#6b7290;font-family:monospace">{len(draws)-i}</td><td style="padding:5px 8px;font-size:11px;color:#7c4dff;font-family:monospace">{d.get("draw_id","—")}</td><td style="padding:5px 8px;font-size:11px;color:#6b7290">{dt.strftime("%d/%m %H:%M:%S")}</td><td style="padding:4px 8px">{balls_h}</td><td style="padding:5px 8px;font-weight:700;font-size:12px;color:{HEX.get(w,"#9ca3af")}">{w}</td><td style="padding:5px 8px;font-family:monospace;font-size:11px;color:{rc};font-weight:700">{s} ({r})</td></tr>'

        if not rows_html:
            rows_html = '<tr><td colspan="6" style="text-align:center;padding:40px;color:#6b7290">Probing Bet9ja API every 35s — draws appear here automatically...</td></tr>'

        html = f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>49JA Scraper</title><meta http-equiv="refresh" content="10">
<style>*{{box-sizing:border-box;margin:0;padding:0}}body{{font-family:'Segoe UI',sans-serif;background:#07080f;color:#eef0f8;font-size:14px}}
.hdr{{background:#12152a;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #ffffff14}}
.logo{{font-size:18px;font-weight:800}}.logo em{{color:#7c4dff;font-style:normal}}
.pill{{font-size:10px;padding:3px 10px;border-radius:20px;font-weight:700}}
.sg{{display:flex;gap:10px;padding:12px 20px;border-bottom:1px solid #ffffff10;flex-wrap:wrap}}
.sc{{background:#12152a;border-radius:9px;padding:10px 14px;text-align:center;border:1px solid #ffffff0e;min-width:90px}}
.sn{{font-size:20px;font-weight:800;color:#7c4dff;line-height:1}}.sl{{font-size:9px;color:#6b7290;font-weight:700;text-transform:uppercase;margin-top:3px}}
.btns{{padding:10px 20px;display:flex;gap:8px;border-bottom:1px solid #ffffff10}}
.btn{{padding:9px 18px;border:none;border-radius:7px;font-size:12px;font-weight:700;cursor:pointer;text-decoration:none;display:inline-block}}
table{{width:100%;border-collapse:collapse}}th{{background:#12152a;padding:7px 8px;font-size:9px;font-weight:700;text-transform:uppercase;letter-spacing:.8px;color:#6b7290;text-align:left}}
tr:hover td{{background:#0d0f1c}}.wrap{{padding:0 20px 24px;overflow-x:auto}}</style></head>
<body>
<div class="hdr"><div class="logo"><em>49</em>JA Draw Scraper</div>
<span class="pill" style="background:{sc}22;color:{sc}">{info['status'].upper()} · Probe #{info['probes']}</span></div>
<div class="sg">
<div class="sc"><div class="sn">{len(draws)}</div><div class="sl">Total</div></div>
<div class="sc"><div class="sn">{today}</div><div class="sl">Today</div></div>
<div class="sc"><div class="sn" style="color:{lw_col};font-size:16px">{lw}</div><div class="sl">Last Win</div></div>
<div class="sc"><div class="sn" style="font-size:16px">{hh:02d}:{mm:02d}</div><div class="sl">Uptime</div></div>
<div class="sc"><div class="sn" style="font-size:16px;color:#{'ff3b5c' if info['errors']>0 else '00e676'}">{info['errors']}</div><div class="sl">Errors</div></div>
</div>
<div class="btns">
<a class="btn" style="background:#217346;color:#fff" href="/export/csv">⬇ Download CSV</a>
<a class="btn" style="background:#7c4dff;color:#fff" href="/api/draws" target="_blank">JSON API</a>
<span style="font-size:11px;color:#6b7290;align-self:center">Auto-refreshes every 10s</span>
</div>
<div class="wrap"><table>
<thead><tr><th>#</th><th>Draw ID</th><th>Date/Time</th><th>Balls</th><th>Winner</th><th>Sum/Range</th></tr></thead>
<tbody>{rows_html}</tbody></table></div></body></html>"""
        self.send(200, "text/html;charset=utf-8", html)

if __name__ == "__main__":
    print(f"49JA Scraper starting on port {PORT}")
    load()
    threading.Thread(target=loop, daemon=True).start()
    HTTPServer(("0.0.0.0", PORT), App).serve_forever()
