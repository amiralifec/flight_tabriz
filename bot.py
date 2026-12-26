import asyncio, csv, json, os, re, urllib.parse, urllib.request
import datetime as dt
from zoneinfo import ZoneInfo
import jdatetime
from mrbilit_mcp.http import fetch, FLIGHT

TOKEN = os.environ["TELEGRAM_TOKEN"]
API = "https://api.telegram.org/bot" + TOKEN
STATE_FILE = "state.json"
HIST_FILE = "history.csv"
NOW = dt.datetime.now(ZoneInfo("Asia/Tehran"))
TODAY = NOW.date()

DROP_PERCENT = 0.20
DROP_MIN = 500_000

CITIES = {"شیراز": "SYZ", "تبریز": "TBZ", "عسلویه": "PGU"}
NAMES = {v: k for k, v in CITIES.items()}
MONTHS = {"فروردین": 1, "اردیبهشت": 2, "خرداد": 3, "تیر": 4, "مرداد": 5,
          "شهریور": 6, "مهر": 7, "آبان": 8, "آذر": 9, "دی": 10,
          "بهمن": 11, "اسفند": 12}

HELP = (
    "سلام! من قیمت بلیط رو چک می‌کنم و اگه زیر سقف قیمت بود خبر می‌دم.\n\n"
    "نمونه دستورها:\n"
    "• شیراز تبریز این هفته\n"
    "• عسلویه تبریز از 25 تا 30 دی\n"
    "• تبریز شیراز 28 دی\n"
    "• جنوب تبریز این هفته  (شیراز و عسلویه، هر دو)\n"
    "• تبریز جنوب این هفته  (برگشت از تبریز به هر دو)\n"
    "• سقف 5  (یعنی ۵ میلیون تومان)\n"
    "• قیمت  (ارزان‌ترین الان)\n"
    "• تاریخچه  (کمترین قیمت‌های ثبت‌شده)\n"
    "• وضعیت\n"
    "• توقف\n\n"
    "هر ۳۰ دقیقه چک می‌کنم، پس جواب دستورها ممکنه تا نیم‌ساعت دیر برسه."
)


def load():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save(st):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def init_hist():
    if not os.path.exists(HIST_FILE):
        with open(HIST_FILE, "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow(["time", "o", "d", "date", "price", "airline"])


def log_hist(o, d, date, price, airline):
    with open(HIST_FILE, "a", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow([NOW.strftime("%Y-%m-%d %H:%M"), o, d, date, price, airline])


def history_summary():
    try:
        with open(HIST_FILE, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception:
        rows = []
    if not rows:
        return "هنوز تاریخچه‌ای ثبت نشده."
    best = {}
    for r in rows:
        try:
            k = (r["o"], r["d"])
            p = int(r["price"])
        except Exception:
            continue
        if k not in best or p < best[k][0]:
            best[k] = (p, r)
    out = ["تعداد ثبت‌ها: {}".format(len(rows))]
    for (o, d), (p, r) in best.items():
        try:
            left = (dt.date.fromisoformat(r["date"]) - dt.date.fromisoformat(r["time"][:10])).days
            extra = "، {} روز مونده به پرواز".format(left)
        except Exception:
            extra = ""
        out.append("• {} ← {}: کمترین {:,} تومان برای {} ({}{})".format(
            NAMES.get(o, o), NAMES.get(d, d), p, jd(r["date"]), r["airline"], extra))
    return "\n".join(out)


def tg(method, **params):
    data = urllib.parse.urlencode(params).encode()
    r = urllib.request.urlopen(urllib.request.Request(API + "/" + method, data), timeout=30)
    return json.loads(r.read())


def send(chat, text):
    try:
        tg("sendMessage", chat_id=chat, text=text)
    except Exception as e:
        print("SEND ERROR", repr(e)[:200])


def norm(t):
    t = t.replace("ي", "ی").replace("ك", "ک")
    return t.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def jd(iso):
    d = dt.date.fromisoformat(iso)
    return jdatetime.date.fromgregorian(date=d).strftime("%Y/%m/%d")


def link(o, d, iso):
    j = jdatetime.date.fromgregorian(date=dt.date.fromisoformat(iso))
    return "https://mrbilit.com/flights/{}-{}?departureDate={}".format(o, d, j.strftime("%Y-%m-%d"))


def to_greg(day, month_name, min_date):
    m = MONTHS.get(month_name)
    if not m:
        return None
    jy = jdatetime.date.fromgregorian(date=min_date).year
    for y in (jy, jy + 1):
        try:
            g = jdatetime.date(y, m, int(day)).togregorian()
        except ValueError:
            return None
        if g >= min_date:
            return g
    return None


def parse_routes(t):
    if "جنوب" in t and "تبریز" in t:
        if t.find("جنوب") < t.find("تبریز"):
            return [("SYZ", "TBZ"), ("PGU", "TBZ")]
        return [("TBZ", "SYZ"), ("TBZ", "PGU")]
    pos = sorted((t.find(n), n) for n in CITIES if n in t)
    if len(pos) != 2:
        return None
    return [(CITIES[pos[0][1]], CITIES[pos[1][1]])]


def parse_dates(t):
    if "هفته" in t:
        return TODAY, TODAY + dt.timedelta(days=6)
    m = re.search(r"(\d{1,2})\s+([آ-ی]+)\s+تا\s+(\d{1,2})\s+([آ-ی]+)", t)
    if m:
        s = to_greg(m[1], m[2], TODAY)
        e = s and to_greg(m[3], m[4], s)
        return (s, e) if s and e else None
    m = re.search(r"(\d{1,2})\s*تا\s*(\d{1,2})\s+([آ-ی]+)", t)
    if m:
        s = to_greg(m[1], m[3], TODAY)
        e = s and to_greg(m[2], m[3], s)
        return (s, e) if s and e else None
    for m in re.finditer(r"(\d{1,2})\s+([آ-ی]+)", t):
        s = to_greg(m[1], m[2], TODAY)
        if s:
            return s, s
    return None


async def minprices(w):
    start = max(dt.date.fromisoformat(w["start"]), TODAY)
    end = dt.date.fromisoformat(w["end"])
    rows = await fetch(FLIGHT + "/api/Flights/MinPrices", method="POST", json={
        "AdultCount": 1, "ChildCount": 0, "InfantCount": 0,
        "Origin": w["o"], "Destination": w["d"],
        "StartDate": start.isoformat() + "T00:00:00",
        "EndDate": end.isoformat() + "T00:00:00"})
    out = []
    for r in rows or []:
        if r.get("TotalFare"):
            out.append(((r.get("Date") or "")[:10], int(r["TotalFare"]) // 10, r.get("AirlineCode")))
    return out


async def live_info(o, d, date):
    try:
        res = await fetch(FLIGHT + "/api/Flights", method="POST", json={
            "AdultCount": 1, "ChildCount": 0, "InfantCount": 0,
            "CabinClass": "All", "Baggage": True, "IncludeFlightsWithHigherCapacity": False,
            "Routes": [{"OriginCode": o, "DestinationCode": d, "DepartureDate": date}]})
        best = None
        for f in (res.get("Flights") or []):
            for p in (f.get("Prices") or []):
                fare = None
                for x in (p.get("PassengerFares") or []):
                    if x.get("PaxType") == "ADL" and x.get("TotalFare"):
                        fare = int(x["TotalFare"]) // 10
                if fare is None:
                    continue
                if best is None or fare < best["price"]:
                    best = {"price": fare, "seats": p.get("Capacity"), "time": None}
                    try:
                        seg = (f.get("Segments") or [{}])[0]
                        for k, v in seg.items():
                            if "departure" in k.lower() and isinstance(v, str) and "T" in v:
                                best["time"] = v[11:16]
                                break
                    except Exception:
                        pass
        return best
    except Exception as e:
        print("LIVE ERR", repr(e)[:200])
        return None


def status(st):
    lines = ["سقف قیمت: {:,} تومان".format(st["threshold"])]
    if not st["watches"]:
        lines.append("الان هیچ جستجوی فعالی نیست.")
    for w in st["watches"]:
        lines.append("• {} ← {}: {} تا {}".format(NAMES[w["o"]], NAMES[w["d"]], jd(w["start"]), jd(w["end"])))
    return "\n".join(lines)


async def prices_now(st):
    if not st["watches"]:
        return "اول یه جستجو فعال کن، مثلا: شیراز تبریز این هفته"
    out = []
    for w in st["watches"]:
        name = "{} ← {}".format(NAMES[w["o"]], NAMES[w["d"]])
        try:
            rows = await minprices(w)
        except Exception as e:
            print("ERR", repr(e)[:200])
            out.append(name + ": خطا در دریافت قیمت")
            continue
        if not rows:
            out.append(name + ": قیمتی پیدا نشد")
            continue
        best = min(rows, key=lambda r: r[1])
        out.append("{}: ارزان‌ترین {} با {:,} تومان ({})\n{}".format(
            name, jd(best[0]), best[1], best[2], link(w["o"], w["d"], best[0])))
    return "\n\n".join(out)


async def handle(st, t):
    if "سقف" in t:
        m = re.search(r"(\d+(?:\.\d+)?)", t)
        if not m:
            return "مثال: سقف 5"
        st["threshold"] = int(float(m[1]) * 1_000_000)
        return "سقف قیمت شد {:,} تومان.".format(st["threshold"])
    if "توقف" in t:
        st["watches"] = []
        return "همه‌ی جستجوها متوقف شد."
    if "وضعیت" in t:
        return status(st)
    if "تاریخچه" in t:
        return history_summary()
    if "قیمت" in t:
        return await prices_now(st)
    if t.startswith("/start") or "راهنما" in t:
        return HELP
    routes = parse_routes(t)
    if not routes:
        return "مسیر رو نفهمیدم. دو شهر بنویس (شیراز، تبریز، عسلویه) یا «جنوب تبریز».\n\n" + HELP
    dates = parse_dates(t)
    if not dates:
        return "تاریخ رو نفهمیدم. مثال: این هفته / 25 تا 30 دی / 28 دی"
    s, e = dates
    if (e - s).days > 30 or e < s:
        return "بازه‌ی تاریخ باید حداکثر ۳۰ روز باشه."
    for r in routes:
        st["watches"] = [w for w in st["watches"] if (w["o"], w["d"]) != r]
        st["watches"].append({"o": r[0], "d": r[1], "start": s.isoformat(), "end": e.isoformat()})
    return "✅ فعال شد.\n\n" + status(st)


async def main():
    st = load()
    st.setdefault("offset", 0)
    st.setdefault("threshold", 5_000_000)
    st.setdefault("watches", [])
    st.setdefault("notified", {})
    st.setdefault("last", {})
    st.setdefault("fail", 0)
    init_hist()
    try:
        upd = tg("getUpdates", offset=st["offset"], timeout=0).get("result", [])
        for u in upd:
            st["offset"] = u["update_id"] + 1
            msg = u.get("message") or {}
            text = msg.get("text")
            chat = (msg.get("chat") or {}).get("id")
            if not text or chat is None:
                continue
            if not st.get("chat_id"):
                if text.strip().startswith("/start"):
                    st["chat_id"] = chat
                else:
                    continue
            if chat != st["chat_id"]:
                continue
            send(chat, await handle(st, norm(text)))

        today = TODAY.isoformat()
        st["watches"] = [w for w in st["watches"] if w["end"] >= today]
        st["notified"] = {k: v for k, v in st["notified"].items() if k[-10:] >= today}
        st["last"] = {k: v for k, v in st["last"].items() if k[-10:] >= today}

        if st["watches"] and st.get("chat_id"):
            ok = 0
            for w in st["watches"]:
                try:
                    rows = await minprices(w)
                except Exception as e:
                    print("ERR", w, repr(e)[:200])
                    continue
                ok += 1
                for date, price, airline in rows:
                    key = "{}-{}-{}".format(w["o"], w["d"], date)
                    prev = st["last"].get(key)
                    st["last"][key] = price
                    if prev != price:
                        log_hist(w["o"], w["d"], date, price, airline)

                    if price < st["threshold"]:
                        old = st["notified"].get(key)
                        if old is None or price < old:
                            info = await live_info(w["o"], w["d"], date)
                            if info and info["price"] >= st["threshold"]:
                                continue
                            extra = ""
                            shown = price
                            if info:
                                shown = info["price"]
                                if info.get("seats") is not None:
                                    extra += "💺 صندلی باقی‌مونده: {}\n".format(info["seats"])
                                if info.get("time"):
                                    extra += "🕒 ساعت پرواز: {}\n".format(info["time"])
                            st["notified"][key] = price
                            send(st["chat_id"],
                                 "✈️ بلیط ارزان!\n{} ← {}\n📅 {} ({})\n💰 {:,} تومان\n🛫 ایرلاین: {}\n{}🔗 {}\n\n"
                                 "منبع: مستربلیط. قبل از خرید قیمت رو توی صفحه تأیید کن."
                                 .format(NAMES[w["o"]], NAMES[w["d"]], jd(date), date, shown, airline, extra,
                                         link(w["o"], w["d"], date)))
                    elif prev and price < prev * (1 - DROP_PERCENT) and prev - price >= DROP_MIN:
                        send(st["chat_id"],
                             "📉 افت قیمت!\n{} ← {}\n📅 {} ({})\n💰 {:,} تومان (قبلاً {:,})\n🛫 ایرلاین: {}\n🔗 {}"
                             .format(NAMES[w["o"]], NAMES[w["d"]], jd(date), date, price, prev, airline,
                                     link(w["o"], w["d"], date)))
            if ok == 0:
                st["fail"] += 1
                if st["fail"] == 3:
                    send(st["chat_id"], "⚠️ سه بار پشت‌سرهم نتونستم قیمت بگیرم. ممکنه سایت تغییر کرده باشه.")
            else:
                st["fail"] = 0
    finally:
        save(st)


asyncio.run(main())
