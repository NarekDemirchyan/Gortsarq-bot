# -*- coding: utf-8 -*-
import os, re, sys, json, time, requests

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

TOKEN   = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID_AUTO", "")

STATE        = "state_auto.json"
INTERVAL     = 0
QUEUE_MAX    = 2000
FRESH_DAYS   = 7
RESET_ONCE   = True
TEST         = False
ONLY_PRIVATE = True
LIMIT        = 1000

START      = time.time()
RUN_LIMIT  = 9 * 60
HARD_LIMIT = 11 * 60

def over(limit):
    return time.time() - START > limit

JINA = "https://r.jina.ai/"
JINA_KEY = os.environ.get("JINA_API_KEY", "")

SOURCES = [
    {"name": "ivi",      "url": "https://ivi.am/search/transport/avtomeqenaner/cars/"},
    {"name": "gortsarq", "url": "https://gortsarq.am/ru/2378c-legkovye-avtomobili/"},
    {"name": "igma",     "url": "https://igma.am/hy/listings/207"},
]

HDRS = {"User-Agent": "curl/8.5.0"}

IMG_HDRS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "ru,hy;q=0.9,en;q=0.8",
}

BLOCKED = (
    "just a moment",
    "attention required",
    "enable javascript",
    "checking your browser",
    "cloudflare",
)

DEALER_WORDS = (
    "организаци",
    "сотрудничаем",
    "наш автосалон",
    "наш салон",
    "наши менеджеры",
    "наш менеджер",
    "автосалон",
    "дилер",
)

def is_blocked(text):
    t = (text or "").strip()
    return len(t) < 800 or any(m in t.lower() for m in BLOCKED)

def jina(sess, url, extra=None):
    h = dict(HDRS)
    if extra:
        h.update(extra)
    if JINA_KEY:
        h["Authorization"] = "Bearer " + JINA_KEY
    for attempt in range(3):
        if over(HARD_LIMIT):
            print("  время вышло, jina пропущен")
            return ""
        try:
            r = sess.get(JINA + url, headers=h, timeout=40)
            if r.status_code == 200 and not is_blocked(r.text):
                return r.text
            print(f"  jina {r.status_code} / защита, попытка {attempt + 1}")
            if r.status_code == 401:
                print("  jina требует ключ (JINA_API_KEY), повторы бесполезны")
                return ""
        except Exception as e:
            print(f"  jina ошибка: {type(e).__name__}: {e}")
        time.sleep(5 * (attempt + 1))
    return ""

def today_iso():
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 4 * 3600))

def has_cyr(s):
    return bool(re.search(r"[А-Яа-яЁё]", s or ""))

def translate_ru(sess, text):
    text = (text or "").strip()
    if not text or has_cyr(text):
        return text
    try:
        r = sess.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": "auto",
                "tl": "ru",
                "dt": "t",
                "q": text[:2000],
            },
            timeout=30,
        )
        res = "".join(p[0] for p in r.json()[0] if p and p[0]).strip()
        if res:
            return res
    except Exception as e:
        print("  перевод недоступен:", type(e).__name__)
    return text

def extract_offer_urls(src_name, base_url, md):
    urls = []
    seen = set()
    raw = re.findall(r"https?://[^\s\)\]>\"']+", md)
    for u in raw:
        u = u.rstrip(".,);]")
        if u == base_url or u in seen:
            continue
        if src_name == "ivi" and "ivi.am" in u and "/search/" not in u:
            seen.add(u)
            urls.append(u)
        elif src_name == "gortsarq" and "gortsarq.am" in u and "2378c-" not in u:
            seen.add(u)
            urls.append(u)
        elif src_name == "igma" and "igma.am" in u and "/listings/" not in u:
            seen.add(u)
            urls.append(u)
    return urls

def get_offers(sess):
    offers = []
    for src in SOURCES:
        if over(4 * 60):
            print("  время на сбор ссылок вышло, берём что есть")
            break
        md = jina(sess, src["url"])
        if not md:
            print(f"  {src['name']}: пустой ответ")
            continue
        found = extract_offer_urls(src["name"], src["url"], md)
        for u in found:
            offers.append((src["name"], u, ""))
        print(f"  {src['name']}: найдено ссылок {len(found)}")
        time.sleep(1)
    return offers

def guess_source(url_or_id):
    s = str(url_or_id or "").lower()
    for src in SOURCES:
        if src["name"] in s:
            return src["name"]
    return SOURCES[0]["name"]

def normalize_queue(queue):
    norm = []
    for item in queue or []:
        if isinstance(item, dict) and item.get("url"):
            norm.append({
                "source": item.get("source") or guess_source(item["url"]),
                "url": item["url"],
            })
        elif isinstance(item, str) and item.strip().startswith("http"):
            u = item.strip()
            norm.append({"source": guess_source(u), "url": u})
    return norm

def interleave_by_source(items):
    """Հերթագայում է հայտարարությունները՝ կայք 1, կայք 2, կայք 3, կայք 1..."""
    norm_items = normalize_queue(items)
    buckets = {src["name"]: [] for src in SOURCES}
    order = [src["name"] for src in SOURCES]
    for item in norm_items:
        s = item["source"]
        buckets.setdefault(s, []).append(item)
        if s not in order:
            order.append(s)

    out = []
    while True:
        moved = False
        for s in order:
            if buckets.get(s):
                out.append(buckets[s].pop(0))
                moved = True
        if not moved:
            break
    return out

def collect_photos(md):
    urls, seen = [], set()
    for m in re.finditer(r"https?://[^\s\)\]>\"']+\.(?:webp|jpg|jpeg|png)", md, re.I):
        u = m.group(0).rstrip(".,);]")
        if u not in seen:
            seen.add(u)
            urls.append(u)
    return urls[:10]

def img_ok(r):
    b = r.content or b""
    if r.status_code != 200 or len(b) < 1500:
        return False
    return b.lstrip()[:1] != b"<"

def photo_bytes(sess, url, ref):
    if over(HARD_LIMIT):
        return None
    h = dict(IMG_HDRS)
    h["Referer"] = ref
    h["Accept"] = "image/avif,image/webp,image/jpeg,image/*,*/*;q=0.8"
    try:
        r = sess.get(url, headers=h, timeout=30)
        if img_ok(r):
            return r.content
    except Exception:
        pass
    bare = url.split("://", 1)[-1]
    for relay in (f"https://images.weserv.nl/?url={bare}", f"https://wsrv.nl/?url={bare}"):
        try:
            r = sess.get(relay, headers=IMG_HDRS, timeout=30)
            if img_ok(r):
                return r.content
        except Exception:
            pass
    return None

def extract_spec(md, labels):
    for lbl in labels:
        m = re.search(rf"(?:^|\n|\*|-)\s*{re.escape(lbl)}\s*[:\-–—]?\s*([^\n]+)", md, re.I)
        if m:
            val = m.group(1).strip(" *|-")
            if val and len(val) < 80:
                return val
    return ""

def item_data(sess, source_name, offer_url):
    md = jina(sess, offer_url)

    title = ""
    m = re.search(r"^Title:\s*(.+)$", md, re.M)
    if m:
        title = translate_ru(sess, m.group(1).strip())

    usd = re.search(r"([\d][\d\s]*)\s*\$", md)
    amd = re.search(r"([\d][\d\s]*)\s*(?:֏|դր)", md)
    price = " · ".join(
        x for x in [
            f"{usd.group(1).strip()} $" if usd else "",
            f"{amd.group(1).strip()} ֏" if amd else "",
        ] if x
    )

    mileage = extract_spec(md, ["Пробег", "Վազք", "Mileage"])
    body    = translate_ru(sess, extract_spec(md, ["Кузов", "Тип кузова", "Թափք", "Body"]))
    fuel    = translate_ru(sess, extract_spec(md, ["Двигатель", "Շարժիչ", "Fuel", "Engine"]))
    gear    = translate_ru(sess, extract_spec(md, ["Коробка", "Коробка передач", "Փոխանցման տուփ", "Transmission"]))
    wheel   = translate_ru(sess, extract_spec(md, ["Руль", "Ղեկ", "Steering"]))
    color   = translate_ru(sess, extract_spec(md, ["Цвет", "Գույն", "Color"]))
    state   = translate_ru(sess, extract_spec(md, ["Состояние", "Վիճակ", "Condition"]))

    place = ""
    for city_hy, city_ru in (
        ("Երևան", "Ереван"),
        ("Գյումրի", "Гюмри"),
        ("Վանաձոր", "Ванадзор"),
        ("Աբովյան", "Абовян"),
        ("Էջմիածին", "Эчмиадзин"),
        ("Արմավիր", "Армавир"),
        ("Արարատ", "Арарат"),
        ("Իջևան", "Иджеван"),
    ):
        if city_hy in md or city_ru.lower() in md.lower():
            place = f"Армения, {city_ru}"
            break

    date_m = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", md)
    date_str = date_m.group(1) if date_m else ""

    phone = ""
    m = re.search(r"tel:(\+?\d+)", md)
    if m:
        phone = "+" + re.sub(r"\D", "", m.group(1))
        if phone.startswith("+374") and len(phone) == 12:
            phone = f"{phone[:4]} {phone[4:6]} {phone[6:]}"

    desc = translate_ru(sess, md[:900].strip())
    is_dealer = any(w in desc.lower() or w in md.lower() for w in DEALER_WORDS)
    photos = collect_photos(md)

    return {
        "source": source_name,
        "title": title,
        "price": price,
        "mileage": mileage,
        "body": body,
        "fuel": fuel,
        "gear": gear,
        "wheel": wheel,
        "color": color,
        "state": state,
        "place": place,
        "date_str": date_str,
        "desc": desc,
        "phone": phone,
        "photos": photos,
        "is_dealer": is_dealer,
    }

def hashtags(d):
    tags = []
    title = d.get("title") or ""
    m = re.search(r"\b([A-Za-zА-Яа-яЁё]{2,})\b", title)
    if m:
        tags.append("#" + m.group(1))

    body_map = {
        "Внедорожник": "#внедорожник",
        "Седан": "#седан",
        "Хетчбэк": "#хетчбэк",
        "Универсал": "#универсал",
        "Купе": "#купе",
        "Кабриолет": "#кабриолет",
        "Пикап": "#пикап",
        "Фургон": "#фургон",
        "Минивэн": "#минивэн",
    }
    if d.get("body") in body_map:
        tags.append(body_map[d["body"]])

    place = (d.get("place") or "").lower()
    if "ереван" in place:
        tags.append("#ереван")
    elif "гюмри" in place:
        tags.append("#гюмри")

    if len(tags) < 2:
        tags.append("#авто")
    return " ".join(tags[:3])

def cut(text, n):
    text = (text or "").strip()
    if n <= 3:
        return ""
    if len(text) <= n:
        return text
    return text[:n - 3].rstrip(" ,.;:-") + "..."

def make_caption(d):
    def join(parts):
        return "\n\n".join(x for x in parts if x)

    head = []
    if d.get("title"):
        head.append("🚗 " + d["title"])
    if d.get("price"):
        head.append("💰 " + d["price"])

    spec = []
    for label, key in (
        ("Пробег", "mileage"),
        ("Кузов", "body"),
        ("Двигатель", "fuel"),
        ("Коробка", "gear"),
        ("Руль", "wheel"),
        ("Цвет", "color"),
        ("Состояние", "state"),
    ):
        if d.get(key):
            spec.append(f"• {label}: {d[key]}")
    if spec:
        head.append("📊 Характеристики\n" + "\n".join(spec))

    mid = []
    if d.get("place"):
        mid.append("📍 " + d["place"])
    if d.get("date_str"):
        mid.append("🗓 Размещено: " + d["date_str"])

    tail = []
    if d.get("phone"):
        tail.append("📞 " + d["phone"])
    tags = hashtags(d)
    if tags:
        tail.append(tags)

    desc_h = "📝 Дополнительно\n"
    budget = LIMIT - len(join(head + mid + tail)) - len(desc_h) - 4
    desc_txt = cut(d.get("desc") or "", budget) if budget > 20 else ""

    parts = list(head)
    parts += mid
    if desc_txt:
        parts.append(desc_h + desc_txt)
    parts += tail
    return join(parts)[:1024]

def send(sess, d, caption):
    blobs = []
    for u in d["photos"][:10]:
        b = photo_bytes(sess, u, f"https://{d['source']}.am/")
        if b:
            blobs.append(b)
    if blobs:
        if len(blobs) >= 2:
            files = {f"p{i}": (f"p{i}.jpg", b) for i, b in enumerate(blobs)}
            media = [{"type": "photo", "media": "attach://p0", "caption": caption}]
            for i in range(1, len(blobs)):
                media.append({"type": "photo", "media": f"attach://p{i}"})
            r = sess.post(
                f"https://api.telegram.org/bot{TOKEN}/sendMediaGroup",
                data={"chat_id": CHAT_ID, "media": json.dumps(media, ensure_ascii=False)},
                files=files,
                timeout=120,
            )
            if r.ok:
                return True
        r = sess.post(
            f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
            data={"chat_id": CHAT_ID, "caption": caption},
            files={"photo": ("p.jpg", blobs[0])},
            timeout=120,
        )
        return bool(r.ok)

    r = sess.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": caption[:4096]},
        timeout=40,
    )
    return bool(r.ok)

def load():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"seen": {}, "queue": [], "last_publish": 0, "published": {}, "failed": {}}

def save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def main():
    st = load()
    st.setdefault("seen", {})
    st["queue"] = normalize_queue(st.get("queue"))
    st.setdefault("failed", {})
    st.setdefault("published", {})
    st.setdefault("last_publish", 0)
    sess = requests.Session()

    raw_offers = get_offers(sess)
    print("всего найдено ссылок:", len(raw_offers))

    queued_urls = {x["url"] for x in st["queue"] if isinstance(x, dict)}
    new_items = []
    for src_name, offer_url, date in raw_offers:
        if offer_url in st["published"] or offer_url in queued_urls:
            continue
        st["seen"][offer_url] = date or today_iso()
        new_items.append({"source": src_name, "url": offer_url})

    if new_items:
        st["queue"].extend(interleave_by_source(new_items))
        st["queue"] = interleave_by_source(st["queue"])

    while len(st["queue"]) > QUEUE_MAX:
        st["queue"].pop(0)

    if TEST and st["queue"]:
        entry = st["queue"][0]
        d = item_data(sess, entry["source"], entry["url"])
        send(sess, d, make_caption(d))
        return

    now = time.time()
    if st["queue"] and now - st["last_publish"] >= INTERVAL:
        tries = 0
        while st["queue"] and tries < 120:
            if over(RUN_LIMIT):
                break
            tries += 1
            entry = st["queue"].pop(0)
            offer_url = entry["url"]
            src_name = entry["source"]
            ok = False
            try:
                d = item_data(sess, src_name, offer_url)
                if ONLY_PRIVATE and d.get("is_dealer"):
                    st["published"][offer_url] = now
                    continue
                if not d.get("title") and not d.get("price"):
                    st["failed"][offer_url] = st["failed"].get(offer_url, 0) + 1
                    if st["failed"][offer_url] < 3:
                        st["queue"].append(entry)
                    continue
                cap = make_caption(d)
                ok = bool(cap) and send(sess, d, cap)
            except Exception as e:
                print("ошибка публикации:", e)
            if ok:
                st["last_publish"] = now
                st["published"][offer_url] = now
                st["queue"] = interleave_by_source(st["queue"])
                print("опубликовано:", src_name, offer_url)
                break
            st["failed"][offer_url] = st["failed"].get(offer_url, 0) + 1
            if st["failed"][offer_url] < 2:
                st["queue"].append(entry)

    save(st)

main()
