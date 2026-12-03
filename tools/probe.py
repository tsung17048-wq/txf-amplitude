"""實測：從 GitHub Actions 抓期交所、證交所公開資料，記錄能否取得、何時取得。"""
import io, json, time, zipfile, datetime as dt, urllib.request, urllib.parse, os

TPE = dt.timezone(dt.timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}
now = dt.datetime.now(TPE)
log = {"run_at": now.strftime("%Y-%m-%d %H:%M:%S"), "event": os.environ.get("GITHUB_EVENT_NAME", ""), "tests": {}}

def get(url, data=None, timeout=60):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, dict(r.headers), r.read()

def sessions(txt):
    out = {}
    for ln in txt.splitlines():
        f = ln.split(",")
        if len(f) < 6 or not f[0][:1].isdigit() or f[1].strip() != "TX":
            continue
        mo = f[2].strip()
        if "/" in mo or "W" in mo:
            continue
        t, p, v = int(f[3]), float(f[4]), int(f[5]) / 2
        if 84500 <= t <= 134500: s, first = "D", t < 94500
        elif 150000 <= t < 213000: s, first = "A", t < 160000
        elif t >= 213000 or t <= 50000: s, first = "N", 213000 <= t < 223000
        else: continue
        o = out.setdefault(mo + "|" + s, {"o": p, "h": p, "l": p, "c": p, "fh": None, "fl": None, "vol": 0, "first_t": f[0] + " " + f[3]})
        o["h"], o["l"], o["c"] = max(o["h"], p), min(o["l"], p), p
        o["vol"] += v
        o["last_t"] = f[0] + " " + f[3]
        if first:
            o["fh"] = p if o["fh"] is None else max(o["fh"], p)
            o["fl"] = p if o["fl"] is None else min(o["fl"], p)
    return {k: v for k, v in out.items() if v["vol"] > 500}

def run(name, fn):
    t0 = time.time()
    try:
        log["tests"][name] = fn()
    except Exception as e:
        log["tests"][name] = {"error": repr(e)[:300]}
    log["tests"][name]["sec"] = round(time.time() - t0, 1)

# 1. 期交所每筆成交檔：今天起連續 4 天的檔名都試，看哪個已經出來
def daily():
    res = {}
    for i in range(4):
        d = (now + dt.timedelta(days=i)).strftime("%Y_%m_%d")
        url = f"https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV/Daily_{d}.zip"
        try:
            st, h, b = get(url)
        except Exception as e:
            res[d] = {"error": repr(e)[:120]}; continue
        r = {"status": st, "bytes": len(b), "last_modified": h.get("Last-Modified"), "is_zip": b[:2] == b"PK"}
        if r["is_zip"]:
            z = zipfile.ZipFile(io.BytesIO(b))
            r["sessions"] = sessions(z.read(z.namelist()[0]).decode("cp950", "replace"))
        res[d] = r
        time.sleep(1.5)
    return res
run("taifex_daily_ticks", daily)

# 2. 期交所每日行情（一般／盤後各一組高低開收）
def market():
    q = now.strftime("%Y/%m/%d")
    st, h, b = get("https://www.taifex.com.tw/cht/3/futDataDown",
                   {"down_type": "1", "commodity_id": "TX", "commodity_id2": "", "queryStartDate": q, "queryEndDate": q})
    txt = b.decode("cp950", "replace")
    return {"status": st, "bytes": len(b), "rows": [l for l in txt.splitlines() if ",TX," in l][:6], "head": txt[:200]}
run("taifex_daily_market", market)

# 3. 證交所與期交所籌碼
def chips():
    d = now.strftime("%Y%m%d"); q = now.strftime("%Y/%m/%d"); r = {}
    for name, url in [("BFI82U", f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={d}&response=json"),
                      ("MI_MARGN", f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={d}&selectType=MS&response=json"),
                      ("FMTQIK", f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={d}&response=json"),
                      ("MI_5MINS_HIST", f"https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={d[:6]}01&response=json")]:
        try:
            st, h, b = get(url); j = json.loads(b)
            rows = j.get("data") or (j.get("tables") or [{}])[0].get("data") or []
            r[name] = {"status": st, "stat": j.get("stat"), "rows": len(rows), "last_row": rows[-1] if rows else None}
        except Exception as e:
            r[name] = {"error": repr(e)[:150]}
        time.sleep(3)
    try:
        st, h, b = get("https://www.taifex.com.tw/cht/3/futContractsDateDown", {"queryStartDate": q, "queryEndDate": q, "commodityId": "TXF"})
        r["futContractsDate"] = {"status": st, "rows": [l for l in b.decode("cp950", "replace").splitlines() if "外資" in l][:2]}
    except Exception as e:
        r["futContractsDate"] = {"error": repr(e)[:150]}
    return r
run("chips", chips)

os.makedirs("probe", exist_ok=True)
with open(f"probe/{now:%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(log, ensure_ascii=False) + "\n")
print(json.dumps(log, ensure_ascii=False)[:3000])
