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
                      ("Абовян", "#абовян
