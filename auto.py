Ստորև ամբողջական և մաքուր `auto.py` կոդն է՝ 3 կայքերով (`ivi.am`, `gortsarq.am`, `igma.am`), հերթագայությամբ (`1 -> 2 -> 3 -> 1...`), միայն ավտոմեքենաների ֆիլտրով, առանց հղումների և նկարի ձևաչափով։

```python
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

CAR_BRANDS_AND_WORDS = (
    "toyota", "nissan", "mercedes", "bmw", "audi", "volkswagen", "vw", "hyundai",
    "kia", "lexus", "mitsubishi", "ford", "chevrolet", "opel", "honda", "mazda",
    "subaru", "porsche", "volvo", "peugeot", "renault", "citroen", "skoda",
    "jeep", "land rover", "range rover", "fiat", "suzuki", "infiniti", "acura",
    "changan", "geely", "byd", "zeekr", "tesla", "lada", "ваз", "газ",
    "ավտոմեքենա", "մեքենա", "автомобил", "машин", "внедорожник", "седан",
    "хетчбэк", "хэтчбек", "универсал", "купе", "кабриолет", "пикап", "минивэн",
    "пробег", "վազք", "растоможен", "մաքսազերծված", "коробка", "двигатель",
)

NOT_CAR_WORDS = (
    "ноутбук", "пылесос", "морозильник", "холодильник", "телевизор", "смартфон",
    "iphone", "сапог", "обувь", "одежда", "куртка", "платье", "диван", "стол",
    "стул", "кровать", "квартира", "дом", "участок", "հողատարածք", "բնակարան",
    "սառցարան", "լվացքի մեքենա", "հեռուստացույց", "կոշիկ", "հագուստ", "կահույք",
    "посудомой", "микроволнов", "кондиционер", "дрель", "перфоратор", "сок", "հյութ",
)

def is_car(text):
    low = (text or "").lower()
    if any(w in low for w in NOT_CAR_WORDS):
        return False
    return any(w in low for w in CAR_BRANDS_AND_WORDS)

def is_blocked(text):
    t = (text or "").strip()
    return len(t) < 400 or any(m in t.lower() for m in BLOCKED)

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

def translate(sess, text):
    text = (text or "").strip()
    if not text:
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

def is_valid_offer_url(src_name, base_url, u):
    u_clean = u.rstrip(".,);]").split("#")[0]
    if not u_clean or u_clean == base_url:
        return False
    path = re.sub(r"^https?://[^/]+", "", u_clean).rstrip("/")
    if not path or path in ("/", "/hy", "/ru", "/en"):
        return False
    if src_name == "ivi":
        return "ivi.am" in u_clean and "/search/" not in path and len(path) > 5
    if src_name == "gortsarq":
        return "gortsarq.am" in u_clean and "2378c-" not in path and re.search(r"/\d+", path) is not None
    if src_name == "igma":
        return "igma.am" in u_clean and "/listings/" not in path and re.search(r"/\d+", path) is not None
    return False

def extract_offer_urls(src_name, base_url, md):
    urls = []
    seen = set()
    for u in re.findall(r"https?://[^\s\)\]>\"']+", md):
        u_clean = u.rstrip(".,);]").split("#")[0]
        if u_clean in seen:
            continue
        if is_valid_offer_url(src_name, base_url, u_clean):
            seen.add(u_clean)
            urls.append(u_clean)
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
            u = item["url"]
            src = item.get("source") or guess_source(u)
            if is_valid_offer_url(src, "", u):
                norm.append({"source": src, "url": u})
        elif isinstance(item, str) and item.strip().startswith("http"):
            u = item.strip()
            src = guess_source(u)
            if is_valid_offer_url(src, "", u):
                norm.append({"source": src, "url": u})
    return norm

def interleave_by_source(items):
    """Чередуем объявления: сайт 1, сайт 2, сайт 3, сайт 1..."""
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
    out, seen = [], set()
    for m in re.finditer(r"https?://[^\s\)\]>\"']+\.(?:webp|jpg|jpeg|png)", md, re.I):
        u = m.group(0).rstrip(".,);]")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:10]

def img_ok(r):
    b = r.content or b""
    if r.status_code != 200 or len(b) < 1500:
        return False
    return b.lstrip()[:1] != b"<"

def bytes_from(sess, url, ref):
    h = dict(IMG_HDRS)
    h["Referer"] = ref
    h["Accept"] = "image/avif,image/webp,image/jpeg,image/*,*/*;q=0.8"
    try:
        r = sess.get(url, headers=h, timeout=30)
        if img_ok(r):
            return r.content
        print(f"  фото напрямую {r.status_code}, {len(r.content or b'')} байт")
    except Exception as e:
        print("  фото напрямую ошибка:", type(e).__name__)
    return None

def photo_bytes(sess, url, ref):
    if over(HARD_LIMIT):
        return None
    b = bytes_from(sess, url, ref)
    if b:
        return b
    bare = url.split("://", 1)[-1]
    for relay in (f"https://images.weserv.nl/?url={bare}", f"https://wsrv.nl/?url={bare}"):
        try:
            r = sess.get(relay, headers=IMG_HDRS, timeout=30)
            if img_ok(r):
                return r.content
        except Exception:
            pass
    print("  фото не скачалось:", url)
    return None

def field(md, names):
    for name in names:
        m = re.search(rf"(?:^|\n|\*|-)\s*{re.escape(name)}\s*[:\-–—]?\s*([^\n\"]+?)(?:\s*\"|$)", md, re.M | re.I)
        if m:
            val = m.group(1).strip(" *|-")
            if val and len(val) < 100:
                return val
    return ""

def clean_block(md):
    lines = []
    skip_prefixes = ("Title:", "URL Source:", "Published Time:", "Markdown Content:")
    for line in (md or "").splitlines():
        s = line.strip()
        if not s or any(s.startswith(p) for p in skip_prefixes):
            continue
        s = re.sub(r"!\[[^\]]*\]\([^\)]*\)", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^\)]*\)", r"\1", s)
        s = re.sub(r"[*_`]+", "", s)
        s = re.sub(r"https?://\S+", "", s)
        s = " ".join(s.split()).strip()
        if s:
            lines.append(s)
    return "\n".join(lines)

def item_data(sess, source_name, offer_url):
    md = jina(sess, offer_url)
    if not md or len(md.strip()) < 800:
        time.sleep(3)
        md = jina(sess, offer_url)

    clean_txt = clean_block(md)

    raw_title = ""
    m = re.search(r"^Title:\s*(.+)$", md, re.M)
    if m:
        raw_title = re.sub(r"[*_`]+", "", m.group(1)).strip()
    if not raw_title and clean_txt:
        raw_title = clean_txt.splitlines()[0][:100]

    if not is_car(raw_title + "\n" + clean_txt[:500]):
        return {
            "source": source_name,
            "title": "",
            "price": "",
            "specs": "",
            "where": "",
            "desc": "",
            "phone": "",
            "photos": [],
            "is_dealer": False,
            "mileage": "", "body": "", "fuel": "", "gear": "",
            "wheel": "", "color": "", "state": "", "modif": "", "salon": "",
            "date_str": "", "place": "", "options": "",
        }

    title = raw_title if has_cyr(raw_title) else translate(sess, raw_title)

    usd = re.search(r"([\d][\d\s]{0,10})\s*\$", clean_txt)
    amd = re.search(r"([\d][\d\s]{0,12})\s*(?:֏|դր)", clean_txt)
    price = " · ".join(x for x in [
        f"{' '.join(usd.group(1).split())} $" if usd else "",
        f"{' '.join(amd.group(1).split())} ֏" if amd else "",
    ] if x)

    mileage = field(clean_txt, ["Пробег", "Վազք", "Mileage"])
    body    = field(clean_txt, ["Кузов", "Тип кузова", "Թափք", "Body"])
    fuel    = field(clean_txt, ["Двигатель", "Շարժիչ", "Fuel", "Engine"])
    gear    = field(clean_txt, ["Коробка передач", "Коробка", "Փոխանցման տուփ", "Transmission"])
    wheel   = field(clean_txt, ["Руль", "Ղեկ", "Steering"])
    color   = field(clean_txt, ["Цвет", "Գույն", "Color"])
    state   = field(clean_txt, ["Состояние", "Վիճակ", "Condition"])
    modif   = field(clean_txt, ["Модификация", "Մոդիֆիկացիա"])
    salon   = field(clean_txt, ["Салон", "Декор", "Սրահ"])

    body  = body  if has_cyr(body)  else translate(sess, body)
    fuel  = fuel  if has_cyr(fuel)  else translate(sess, fuel)
    gear  = gear  if has_cyr(gear)  else translate(sess, gear)
    wheel = wheel if has_cyr(wheel) else translate(sess, wheel)
    color = color if has_cyr(color) else translate(sess, color)
    state = state if has_cyr(state) else translate(sess, state)
    modif = modif if has_cyr(modif) else translate(sess, modif)
    salon = salon if has_cyr(salon) else translate(sess, salon)

    specs = " · ".join(x for x in (
        ("Пробег " + mileage) if mileage else "",
        body, fuel, gear,
        ("руль " + wheel.lower()) if wheel else "",
        color,
    ) if x)

    date_str = ""
    place = ""
    m = re.search(r"(\d{2}\.\d{2}\.\d{4})\s+([^\n]{2,60})", clean_txt)
    if m:
        date_str = m.group(1)
        place = m.group(2).strip()
    if not date_str:
        dm = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", clean_txt)
        if dm:
            date_str = dm.group(1)
    if not place:
        for city_hy, city_ru in (
            ("Երևան", "Ереван"), ("Գյումրի", "Гюмри"), ("Վանաձոր", "Ванадзор"),
            ("Աբովյան", "Абовян"), ("Էջմիածին", "Эчмиадзин"), ("Արմավիր", "Армавир"),
            ("Արարատ", "Арарат"), ("Իջևան", "Иджеван"),
        ):
            if city_hy in clean_txt or city_ru.lower() in clean_txt.lower():
                place = f"Армения, {city_ru}"
                break
    elif not has_cyr(place):
        place = translate(sess, place)

    where = " · ".join(x for x in [place] if x)
    options = field(clean_txt, ["Опции", "Օպցիաներ", "Options"])
    if options and not has_cyr(options):
        options = translate(sess, options)

    desc = ""
    m = re.search(r"(?:Дополнительно|Լրացուցիչ)\s*\n+(.+?)(?:\n\s*(?:Продавец|Похожие|Նմանատիպ)\b|\Z)",
                  clean_txt, re.S | re.I)
    if m:
        parts, seen = [], set()
        for p in m.group(1).split("\n"):
            p = " ".join(p.split())
            if p and p not in seen:
                seen.add(p)
                parts.append(p)
        desc = " ".join(parts)[:900]
    else:
        lines = [ln for ln in clean_txt.splitlines() if ln != raw_title]
        desc = " ".join(lines)[:900]

    if desc and not has_cyr(desc):
        desc = translate(sess, desc)

    phone = ""
    m = re.search(r"tel:(\+?\d+)", md)
    if m:
        phone = "+" + re.sub(r"\D", "", m.group(1))
        if phone.startswith("+374") and len(phone) == 12:
            phone = f"{phone[:4]} {phone[4:6]} {phone[6:]}"

    photos = collect_photos(md)
    is_dealer = ("/static/dealers/" in md or any(w in (desc + "\n" + clean_txt).lower() for w in DEALER_WORDS))

    print(f"  {source_name}: фото {len(photos)}, цена «{price}», тел {phone or '—'}, "
          f"продавец {'дилер' if is_dealer else 'частный'}")

    return {
        "source": source_name,
        "title": title, "price": price, "specs": specs, "where": where,
        "desc": desc, "phone": phone, "photos": photos,
        "is_dealer": is_dealer,
        "mileage": mileage, "body": body, "fuel": fuel, "gear": gear,
        "wheel": wheel, "color": color, "state": state,
        "modif": modif, "salon": salon,
        "date_str": date_str, "place": place, "options": options,
    }

TWO_WORD_BRANDS = {"land rover", "range rover", "mercedes benz", "alfa romeo",
                   "great wall", "rolls royce", "aston martin", "lynk co"}
SKIP_WORDS = {"продажа", "продам", "продаётся", "продается"}

def hashtags(d):
    out = []
    title = d.get("title") or ""
    words = [w for w in re.split(r"\s+", title) if w and w[0].isalnum()]
    while words and words[0].lower() in SKIP_WORDS:
        words.pop(0)
    if words:
        brand_words = [words[0]]
        if len(words) > 1 and (words[0] + " " + words[1]).lower() in TWO_WORD_BRANDS:
            brand_words.append(words[1])
        brand = "".join(re.sub(r"[^0-9A-Za-zА-Яа-яЁё]", "", w) for w in brand_words)
        if len(brand) > 1:
            out.append("#" + brand)
    body = (d.get("body") or "").strip()
    body_map = {
        "Внедорожник": "#внедорожник", "Седан": "#седан", "Хетчбэк": "#хетчбэк",
        "Универсал": "#универсал", "Купе": "#купе", "Кабриолет": "#кабриолет",
        "Пикап": "#пикап", "Фургон": "#фургон", "Минивэн": "#минивэн",
    }
    if body in body_map:
        out.append(body_map[body])
    where = d.get("place") or d.get("where") or ""
    for city, tag in (("Ереван", "#ереван"), ("Երևան", "#երեւան"),
                      ("Гюмри", "#гюмри"), ("Ванадзор", "#ванадзор"),
                      ("Абовян", "#абовян"), ("Котайк", "#котайк")):
        if city in where:
            out.append(tag)
            break
    if len(out) < 2:
        out.append("#автомобиль")
    return " ".join(out[:3])

def cut(text, n):
    text = (text or "").strip()
    if n <= 3:
        return ""
    if len(text) <= n:
        return text
    return text[:n - 3].rstrip(" ,.;:-") + "..."

def make_caption(sess, d):
    def join(parts):
        return "\n\n".join(x for x in parts if x)

    head = []
    if d.get("title"):
        head.append("🚗 " + d["title"])
    if d.get("price"):
        head.append("💰 " + d["price"])

    spec = []
    for label, key in (("Пробег", "mileage"), ("Кузов", "body"),
                       ("Двигатель", "fuel"), ("Коробка", "gear"),
                       ("Руль", "wheel"), ("Цвет", "color"),
                       ("Состояние", "state"), ("Модификация", "modif"),
                       ("Салон", "salon")):
        if d.get(key):
            spec.append(f"• {label}: {d[key]}")
    if spec:
        head.append("📊 Характеристики\n" + "\n".join(spec))

    mid = []
    loc = d.get("place") or d.get("where")
    if loc:
        mid.append("📍 " + loc)
    if d.get("date_str"):
        mid.append("🗓 Размещено: " + d["date_str"])

    tail = []
    if d.get("phone"):
        tail.append("📞 " + d["phone"])
    tags = hashtags(d)
    if tags:
        tail.append(tags)

    options = d.get("options") or ""
    desc = d.get("desc") or ""
    if desc and not has_cyr(desc):
        desc = translate(sess, desc)

    OPT_H, DESC_H = "⚙️ Опции\n", "📝 Дополнительно\n"
    budget = LIMIT - len(join(head + mid + tail)) - 4

    opt_txt = ""
    if options:
        room = min(len(options) + len(OPT_H) + 2, budget // 3)
        opt_txt = cut(options, room - len(OPT_H) - 2)
        if opt_txt:
            budget -= len(OPT_H) + len(opt_txt) + 2

    desc_txt = ""
    if desc:
        desc_txt = cut(desc, budget - len(DESC_H) - 2)

    parts = list(head)
    if opt_txt:
        parts.append(OPT_H + opt_txt)
    parts += mid
    if desc_txt:
        parts.append(DESC_H + desc_txt)
    parts += tail
    return join(parts)[:1024]

def send(sess, d, caption):
    blobs = []
    ref = f"https://{d['source']}.am/"
    for u in d["photos"][:10]:
        b = photo_bytes(sess, u, ref)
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
            print("telegram album:", r.status_code, r.text[:200])
            if r.ok:
                return True
            print("  альбом не прошёл, пробуем одним снимком")
        r = sess.post(
            f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
            data={"chat_id": CHAT_ID, "caption": caption},
            files={"photo": ("p.jpg", blobs[0])},
            timeout=120,
        )
        print("telegram фото:", r.status_code, r.text[:200])
        if r.ok:
            return True
        if over(HARD_LIMIT):
            return False
        r = sess.post(
            f"https://api.telegram.org/bot{TOKEN}/sendDocument",
            data={"chat_id": CHAT_ID, "caption": caption},
            files={"document": ("p.jpg", blobs[0])},
            timeout=120,
        )
        print("telegram файлом:", r.status_code, r.text[:200])
        return bool(r.ok)

    r = sess.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": caption},
        timeout=40,
    )
    print("telegram текст:", r.status_code, r.text[:200])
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

    if RESET_ONCE and not st.get("reset_done"):
        st["reset_done"] = True
        print("первый запуск новой версии")

    raw_offers = get_offers(sess)
    print("всего найдено ссылок:", len(raw_offers))

    if TEST and raw_offers:
        s_name, u_url, _ = raw_offers[0]
        d = item_data(sess, s_name, u_url)
        if d.get("title") or d.get("price"):
            send(sess, d, make_caption(sess, d))
        return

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
        print("новых в очередь:", len(new_items))

    while len(st["queue"]) > QUEUE_MAX:
        st["queue"].pop(0)

    now = time.time()
    print("очередь:", len(st["queue"]))

    if st["queue"] and now - st["last_publish"] >= INTERVAL:
        tries = 0
        while st["queue"] and tries < 120:
            if over(RUN_LIMIT):
                print("  время вышло, останавливаемся (состояние сохраним)")
                break
            tries += 1
            entry = st["queue"].pop(0)
            offer_url = entry["url"]
            src_name = entry["source"]
            ok = False
            try:
                d = item_data(sess, src_name, offer_url)
                if ONLY_PRIVATE and d.get("is_dealer"):
                    print("  пропуск: дилер", offer_url)
                    st["published"][offer_url] = now
                    continue
                if not d.get("title") and not d.get("price"):
                    print("  не машина / пустые данные, пропуск:", offer_url)
                    st["published"][offer_url] = now
                    continue
                cap = make_caption(sess, d)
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
                print("  вернём в конец очереди:", offer_url)
            else:
                print("  брошен", offer_url)

    if len(st["published"]) > 50000:
        keys = list(st["published"])[-20000:]
        st["published"] = {k: st["published"][k] for k in keys}

    save(st)

main()

```
