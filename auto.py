# -*- coding: utf-8 -*-
import os, re, sys, json, time, html as htmllib, requests

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

TOKEN   = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID_AUTO", "")

STATE      = "state_auto.json"
QUEUE_MAX  = 2000
FRESH_DAYS = 7
LIST_PAGES = 3
TEST       = False
ONLY_PRIVATE = True
LIMIT = 1000

START      = time.time()
RUN_LIMIT  = 9 * 60
HARD_LIMIT = 11 * 60

def over(limit):
    return time.time() - START > limit

JINA = "https://r.jina.ai/"
JINA_KEY = os.environ.get("JINA_API_KEY", "")

BROWSER = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "hy,ru;q=0.9,en;q=0.8",
}
IMG_HDRS = BROWSER

BLOCKED = ("just a moment", "attention required", "enable javascript",
           "checking your browser", "cloudflare")

# «Նմանատիպ / Похожие / Similar» բլոկից սկսած նկարները ուրիշ հայտարարություններինն են
SIMILAR_RE = re.compile(r"նմանատիպ|похожи[ех]|similar", re.I)

SOURCES = {
    "ivi": {
        "base": "https://ivi.am",
        "list_url": lambda p: ("https://ivi.am/search/transport/avtomeqenaner/cars/?lt=2"
                               + (f"&page={p}" if p > 1 else "")),
        "link_re": re.compile(r"(https?://ivi\.am)?(/item/[a-z0-9\-_%]+?-(\d+)\.html)", re.I),
        "photo_re": re.compile(r"https://ivi\.am/files/images/items/\d+/\d+z[0-9a-f]+\.(?:jpg|jpeg|png|webp)", re.I),
    },
    "gortsarq": {
        "base": "https://gortsarq.am",
        "list_url": lambda p: ("https://gortsarq.am/ru/2378c-legkovye-avtomobili/"
                               + (f"page-{p}/" if p > 1 else "")),
        "link_re": re.compile(r"(https?://gortsarq\.am)?(/ru/(\d+)p-[a-z0-9\-_%]+/)", re.I),
        "photo_re": re.compile(r"https://gortsarq\.am/images/detailed/[^\s\"'<>)]+?\.(?:jpg|jpeg|png|webp)", re.I),
    },
    "igma": {
        "base": "https://igma.am",
        "list_url": lambda p: ("https://igma.am/hy/listings/207"
                               + (f"?page={p}" if p > 1 else "")),
        "link_re": re.compile(r"(https?://igma\.am)?(/(?:hy/|ru/|en/)?ads/(\d+))", re.I),
        "photo_re": re.compile(r"https://pub-[0-9a-f]+\.r2\.dev/ads/uploads/\d+/[0-9a-f\-]+\.(?:jpg|jpeg|png|webp)", re.I),
    },
}

def is_blocked(text):
    t = (text or "").strip()
    return len(t) < 800 or any(m in t.lower() for m in BLOCKED)

def get_page(sess, url):
    if over(HARD_LIMIT):
        return ""
    try:
        r = sess.get(url, headers=BROWSER, timeout=40)
        if r.status_code == 200 and not is_blocked(r.text):
            return r.text
        print(f"  напрямую {r.status_code}, {len(r.text)} байт: {url}")
    except Exception as e:
        print("  напрямую ошибка:", type(e).__name__)
    h = {"User-Agent": "curl/8.5.0"}
    if JINA_KEY:
        h["Authorization"] = "Bearer " + JINA_KEY
    for attempt in range(2):
        if over(HARD_LIMIT):
            return ""
        try:
            r = sess.get(JINA + url, headers=h, timeout=40)
            if r.status_code == 200 and not is_blocked(r.text):
                return r.text
            print(f"  jina {r.status_code}, попытка {attempt + 1}")
            if r.status_code == 401:
                return ""
        except Exception as e:
            print(f"  jina ошибка: {type(e).__name__}")
        time.sleep(4 * (attempt + 1))
    return ""

def to_lines(page):
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|td|th|dt|dd|h\d|span|a|b|strong)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmllib.unescape(t)
    lines = []
    for ln in t.split("\n"):
        ln = " ".join(ln.replace("\xa0", " ").split())
        if ln:
            lines.append(ln)
    return lines

# ---------- հայերեն թարգմանություն ----------

def translate(sess, text, tl="hy"):
    text = (text or "").strip()
    if not text:
        return text
    try:
        r = sess.get("https://translate.googleapis.com/translate_a/single",
                     params={"client": "gtx", "sl": "auto", "tl": tl,
                             "dt": "t", "q": text[:2000]}, timeout=30)
        res = "".join(p[0] for p in r.json()[0] if p and p[0]).strip()
        if res:
            return res
    except Exception as e:
        print("  перевод недоступен:", type(e).__name__)
    return text

def has_cyr(s):
    return bool(re.search(r"[А-Яа-яЁё]", s or ""))

def arm_share(s):
    arm = len(re.findall(r"[\u0531-\u058F]", s or ""))
    other = len(re.findall(r"[A-Za-zА-Яа-яЁё]", s or ""))
    tot = arm + other
    return (arm / tot) if tot else 1.0

def to_hy(sess, text, long_text=False):
    """Կարճ արժեքներ՝ թարգմանվում են, եթե կա կիրիլիցա։
    Երկար տեքստ՝ եթե հայերենը <60% է։"""
    text = (text or "").strip()
    if not text:
        return text
    if long_text:
        return translate(sess, text) if arm_share(text) < 0.6 else text
    return translate(sess, text) if has_cyr(text) else text

URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[\w\-]+\.(?:am|com|ru|org|net|info)\b\S*")

def strip_links(s):
    s = URL_RE.sub("", s or "")
    return " ".join(s.split())

DEALER_WORDS = ("организаци", "сотрудничаем", "наш автосалон", "наш салон",
                "наши менеджеры", "наш менеджер", "автосалон", "под ключ",
                "ավտոսրահ", "կազմակերպություն", "դիլեր", "մենեջեր", "մեր սրահ")
DEALER_HY = ("Կազմակերպություն", "Ավտոսրահ", "Դիլեր")

# ---------- список объявлений ----------

def get_ids(sess):
    keys, urls = [], {}
    for name, src in SOURCES.items():
        found = 0
        for p in range(1, LIST_PAGES + 1):
            if over(4 * 60):
                print("  время на списки вышло")
                break
            page = get_page(sess, src["list_url"](p))
            if not page:
                break
            n = 0
            for m in src["link_re"].finditer(page):
                path, iid = m.group(2), m.group(3)
                key = f"{name}:{iid}"
                if key in urls:
                    continue
                urls[key] = src["base"] + path
                keys.append(key)
                n += 1
            print(f"  {name} стр.{p}: {n} новых ссылок")
            if n == 0:
                break
            found += n
            time.sleep(1)
        print(f"  {name}: всего {found}")
    return keys, urls

# ---------- разбор объявления ----------

def spec(lines, names):
    low = [n.lower() for n in names]
    for i, ln in enumerate(lines):
        l = ln.lower()
        for n in low:
            if l == n or l == n + ":":
                if i + 1 < len(lines):
                    return lines[i + 1][:80]
            elif l.startswith(n + ":") or l.startswith(n + " :"):
                v = ln.split(":", 1)[1].strip()
                if v:
                    return v[:80]
    return ""

def meta(page, prop):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']*)' % prop, page, re.I)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']%s["\']' % prop, page, re.I)
    return htmllib.unescape(m.group(1)).strip() if m else ""

def photo_key(u):
    key = u.rsplit("/", 1)[-1].lower()
    return re.sub(r"^(\d+x\d+_|m-|s-)", "", key)

def collect_photos(page, src):
    """Միայն տվյալ հայտարարության նկարները (առանց «Նմանատիպ» բլոկի)։"""
    rx = src["photo_re"]
    ms = list(rx.finditer(page))
    if not ms:
        return []

    # 1) կտրում ենք «նմանատիպ հայտարարություններ» բլոկից
    cut_at = len(page)
    sm = SIMILAR_RE.search(page, ms[0].end())
    if sm:
        cut_at = sm.start()
    in_main = [m.group(0) for m in ms if m.start() < cut_at]

    # 2) նույն թղթապանակի նկարներ (og:image-ի կամ առաջին նկարի հետ)
    base_dir = None
    og = meta(page, "og:image")
    mo = rx.search(og) if og else None
    if mo:
        base_dir = mo.group(0).rsplit("/", 1)[0]
    elif in_main:
        base_dir = in_main[0].rsplit("/", 1)[0]

    cands = in_main
    if base_dir:
        same = [u for u in in_main if u.rsplit("/", 1)[0] == base_dir]
        if same:
            cands = same
        elif not in_main:
            cands = [m.group(0) for m in ms if m.group(0).rsplit("/", 1)[0] == base_dir]
    if not cands:
        cands = [ms[0].group(0)]

    out, seen = [], set()
    for u in cands:
        k = photo_key(u)
        if k in seen:
            continue
        seen.add(k)
        out.append(u)
    return out[:10]

def item_data(sess, key, url):
    name = key.split(":", 1)[0]
    src = SOURCES[name]
    page = get_page(sess, url)
    if not page or len(page) < 1500:
        time.sleep(3)
        page = get_page(sess, url)
    lines = to_lines(page)
    text = "\n".join(lines)

    title = meta(page, "og:title")
    if not title:
        m = re.search(r"(?is)<title>(.*?)</title>", page) or re.search(r"^Title:\s*(.+)$", page, re.M)
        title = htmllib.unescape(m.group(1)).strip() if m else ""
    # հանում ենք կայքի անունը վերնագրից («— Igma.am» և այլն)
    title = re.split(r"\s+[|\-–—]\s+(?:IVI|Gortsarq|Igma)", title, flags=re.I)[0]
    title = re.sub(r"\s*[|\-–—]?\s*(?:IVI|Gortsarq|Igma)(?:\.am)?\s*$", "", title, flags=re.I)
    title = strip_links(title).strip(" -–—|")

    usd = re.search(r"(\d[\d\s,.]*?)\s*\$", text)
    amd = re.search(r"(\d[\d\s,.]*?)\s*(?:֏|դր|AMD)", text)
    eur = re.search(r"(\d[\d\s,.]*?)\s*€", text)
    def clean_num(s):
        s = s.strip().replace(",", " ")
        s = re.sub(r"\.00$", "", s)
        return " ".join(s.split())
    price = " · ".join(x for x in [
        f"{clean_num(usd.group(1))} $" if usd else "",
        f"{clean_num(amd.group(1))} ֏" if amd else "",
        f"{clean_num(eur.group(1))} €" if (eur and not usd and not amd) else ""] if x)

    L = lambda *n: spec(lines, n)
    mileage = L("Пробег", "Վազք", "Mileage")
    body    = L("Тип кузова", "Кузов", "Թափք", "Body type", "Body", "Տիպ")
    fuel    = L("Двигатель", "Тип двигателя", "Շարժիչ", "Շարժիչի տեսակ", "Engine type", "Engine")
    gear    = L("Коробка передач", "Коробка", "Փոխանցման տուփ", "Gearbox", "Transmission")
    wheel   = L("Руль", "Ղեկ", "Steering wheel", "Steering")
    color   = L("Цвет", "Գույն", "Colour", "Color", "Արտաքին գույն")
    drive   = L("Привод", "Ձգում", "Քարշակ", "Drive")
    year    = L("Год выпуска", "Տարեթիվ", "Թողարկման տարեթիվ", "Year", "Year of release")
    state   = L("Состояние", "Վիճակ", "Condition")
    modif   = L("Модификация", "Modification")
    salon   = L("Салон", "Սրահ", "Interior")
    options = L("Опции", "Օպցիաներ", "Options")

    m = re.search(r"(\d{2}\.\d{2}\.\d{4})", text)
    date_str = m.group(1) if m else ""
    place = L("Местоположение", "Расположение", "Регион", "Տեղ", "Տեղադրություն",
              "Գտնվելու վայր", "Location", "Район")

    desc = ""
    for head in ("Описание", "Նկարագրություն", "Description", "Дополнительно"):
        for i, ln in enumerate(lines):
            if ln.lower() == head.lower() or ln.lower() == head.lower() + ":":
                chunk = []
                for nx in lines[i + 1:i + 12]:
                    if re.match(r"(?i)(продавец|похож|seller|վաճառող|նմանատիպ|телефон|show phone)", nx):
                        break
                    chunk.append(nx)
                desc = " ".join(chunk)[:900]
                break
        if desc:
            break
    if not desc:
        desc = meta(page, "og:description")[:900]

    # телефон
    phone = ""
    m = re.search(r"tel:(\+?[\d\-\s()]{7,})", page)
    raw = m.group(1) if m else ""
    if not raw:
        m = re.search(r"(?:\+374|\b0)[\s\-]?\(?\d{2}\)?[\s\-]?\d{2,3}[\s\-]?\d{2,3}[\s\-]?\d{0,3}", text)
        raw = m.group(0) if m else ""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("374") and len(digits) == 11:
        phone = f"+374 {digits[3:5]} {digits[5:8]}{digits[8:]}"
    elif digits.startswith("0") and len(digits) == 9:
        phone = f"+374 {digits[1:3]} {digits[3:]}"
    elif digits and "x" not in raw.lower() and 9 <= len(digits) <= 12:
        phone = "+" + digits

    photos = collect_photos(page, src)

    # дилер / организация (проверяем по оригинальному тексту)
    is_dealer = any(w in text for w in DEALER_HY)
    if name == "gortsarq" and re.search(r"company_id=\d+", page) and "Мой магазин" in text:
        is_dealer = True
    if any(w in (desc or "").lower() for w in DEALER_WORDS):
        is_dealer = True

    print(f"  {key}: фото {len(photos)}, цена «{price}», тел {phone or '—'}, "
          f"дата {date_str or '—'}, продавец {'дилер' if is_dealer else 'частный'}")

    return {"title": title, "title_raw": title, "price": price,
            "desc": strip_links(desc), "phone": phone,
            "photos": photos, "is_dealer": is_dealer, "mileage": mileage,
            "body": body, "body_raw": body, "fuel": fuel, "gear": gear,
            "wheel": wheel, "color": color, "drive": drive, "year": year,
            "state": state, "modif": modif, "salon": salon,
            "date_str": date_str, "place": place, "place_raw": place,
            "options": strip_links(options), "url": url, "site": name}

def to_armenian(sess, d):
    """Բոլոր տեքստային դաշտերը՝ հայերեն։"""
    for k in ("title", "mileage", "body", "fuel", "gear", "wheel", "color",
              "drive", "year", "state", "modif", "salon", "place"):
        if d.get(k):
            d[k] = to_hy(sess, d[k])
    for k in ("options", "desc"):
        if d.get(k):
            d[k] = to_hy(sess, d[k], long_text=True)

def too_old(date_str):
    if not date_str:
        return False
    try:
        t = time.mktime(time.strptime(date_str, "%d.%m.%Y"))
    except Exception:
        return False
    return time.time() - t > (FRESH_DAYS + 1) * 24 * 3600

TWO_WORD_BRANDS = {"land rover", "range rover", "mercedes benz", "alfa romeo",
                   "great wall", "rolls royce", "aston martin", "lynk co"}
SKIP_WORDS = {"продажа", "продам", "продаётся", "продается", "վաճառք", "վաճառվում"}

def hashtags(d):
    out = []
    title = d.get("title_raw") or d.get("title") or ""
    words = [w for w in re.split(r"[\s,]+", title) if w and w[0].isalnum()]
    while words and words[0].lower() in SKIP_WORDS:
        words.pop(0)
    if words:
        bw = [words[0]]
        if len(words) > 1 and (words[0] + " " + words[1]).lower() in TWO_WORD_BRANDS:
            bw.append(words[1])
        brand = "".join(re.sub(r"[^0-9A-Za-z\u0531-\u058FА-Яа-яЁё]", "", w) for w in bw)
        if len(brand) > 1:
            out.append("#" + brand)
    body = (d.get("body_raw") or d.get("body") or "").lower()
    for key, tag in (("внедорожник", "#ջիպ"), ("suv", "#ջիպ"), ("ջիպ", "#ջիպ"),
                     ("кроссовер", "#քրոսովեր"), ("քրոսովեր", "#քրոսովեր"),
                     ("седан", "#սեդան"), ("sedan", "#սեդան"), ("սեդան", "#սեդան"),
                     ("хетчбэк", "#հետչբեք"), ("hatchback", "#հետչբեք"), ("հետչբեք", "#հետչբեք"),
                     ("универсал", "#ունիվերսալ"), ("ունիվերսալ", "#ունիվերսալ"),
                     ("купе", "#կուպե"), ("կուպե", "#կուպե"),
                     ("кабриолет", "#կաբրիոլետ"), ("կաբրիոլետ", "#կաբրիոլետ"),
                     ("пикап", "#պիկապ"), ("պիկապ", "#պիկապ"),
                     ("минивэн", "#մինիվեն"), ("մինիվեն", "#մինիվեն")):
        if key in body:
            out.append(tag)
            break
    where = (d.get("place_raw") or "") + " " + (d.get("title_raw") or "")
    for city, tag in (("Ереван", "#երևան"), ("Երևան", "#երևան"), ("Yerevan", "#երևան"),
                      ("Гюмри", "#գյումրի"), ("Գյումրի", "#գյումրի"),
                      ("Ванадзор", "#վանաձոր"), ("Վանաձոր", "#վանաձոր"),
                      ("Абовян", "#աբովյան"), ("Աբովյան", "#աբովյան")):
        if city in where:
            out.append(tag)
            break
    if len(out) < 2:
        out.append("#ավտոմեքենա")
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
    if d["title"]:
        head.append("🚗 " + d["title"])
    if d["price"]:
        head.append("💰 " + d["price"])

    spec_l = []
    for label, key in (("Տարեթիվ", "year"), ("Վազք", "mileage"), ("Թափք", "body"),
                       ("Շարժիչ", "fuel"), ("Փոխանցման տուփ", "gear"),
                       ("Քարշակ", "drive"), ("Ղեկ", "wheel"), ("Գույն", "color"),
                       ("Վիճակ", "state"), ("Մոդիֆիկացիա", "modif"),
                       ("Սրահ", "salon")):
        if d.get(key):
            spec_l.append(f"• {label}: {d[key]}")
    if spec_l:
        head.append("📊 Բնութագրեր\n" + "\n".join(spec_l))

    mid = []
    if d.get("place"):
        mid.append("📍 " + d["place"])
    if d.get("date_str"):
        mid.append("🗓 Տեղադրված է՝ " + d["date_str"])

    tail = []
    if d["phone"]:
        tail.append("📞 " + d["phone"])
    tags = hashtags(d)
    if tags:
        tail.append(tags)

    options = d.get("options") or ""
    desc = d["desc"]

    OPT_H, DESC_H = "⚙️ Օպցիաներ\n", "📝 Լրացուցիչ\n"
    budget = LIMIT - len(join(head + mid + tail)) - 4

    opt_txt = ""
    if options:
        room = min(len(options) + len(OPT_H) + 2, budget // 3)
        opt_txt = cut(options, room - len(OPT_H) - 2)
        if opt_txt:
            budget -= len(OPT_H) + len(opt_txt) + 2

    desc_txt = cut(desc, budget - len(DESC_H) - 2) if desc else ""

    parts = list(head)
    if opt_txt:
        parts.append(OPT_H + opt_txt)
    parts += mid
    if desc_txt:
        parts.append(DESC_H + desc_txt)
    parts += tail
    return join(parts)[:1024]

# ---------- фотографии и отправка ----------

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
        print(f"  фото напрямую {r.status_code}, {len(r.content or b'')} байт")
    except Exception as e:
        print("  фото напрямую ошибка:", type(e).__name__)
    bare = url.split("://", 1)[-1]
    for relay in (f"https://images.weserv.nl/?url={bare}",
                  f"https://wsrv.nl/?url={bare}"):
        try:
            r = sess.get(relay, headers=IMG_HDRS, timeout=30)
            if img_ok(r):
                return r.content
        except Exception:
            pass
    print("  фото не скачалось:", url)
    return None

def send_url(sess, urls, caption):
    if len(urls) >= 2:
        media = [{"type": "photo", "media": urls[0], "caption": caption}]
        for p in urls[1:10]:
            media.append({"type": "photo", "media": p})
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMediaGroup",
                      data={"chat_id": CHAT_ID,
                            "media": json.dumps(media, ensure_ascii=False)},
                      timeout=90)
        print("telegram album (ссылки):", r.status_code, r.text[:200])
        if r.ok:
            return True
    if urls:
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
                      data={"chat_id": CHAT_ID, "photo": urls[0],
                            "caption": caption}, timeout=60)
    else:
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHAT_ID, "text": caption,
                            "disable_web_page_preview": True}, timeout=40)
    print("telegram (ссылки):", r.status_code, r.text[:200])
    return r.ok

def send(sess, d, caption):
    blobs = []
    for u in d["photos"][:10]:
        b = photo_bytes(sess, u, d["url"])
        if b:
            blobs.append(b)

    if blobs:
        if len(blobs) >= 2:
            files = {f"p{i}": (f"p{i}.jpg", b) for i, b in enumerate(blobs)}
            media = [{"type": "photo", "media": "attach://p0", "caption": caption}]
            for i in range(1, len(blobs)):
                media.append({"type": "photo", "media": f"attach://p{i}"})
            r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMediaGroup",
                          data={"chat_id": CHAT_ID,
                                "media": json.dumps(media, ensure_ascii=False)},
                          files=files, timeout=120)
            print("telegram album:", r.status_code, r.text[:200])
            if r.ok:
                return True
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
                      data={"chat_id": CHAT_ID, "caption": caption},
                      files={"photo": ("p.jpg", blobs[0])}, timeout=120)
        print("telegram фото:", r.status_code, r.text[:200])
        if r.ok:
            return True
        if over(HARD_LIMIT):
            return False
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                      data={"chat_id": CHAT_ID, "caption": caption},
                      files={"document": ("p.jpg", blobs[0])}, timeout=120)
        print("telegram файлом:", r.status_code, r.text[:200])
        return bool(r.ok)

    print("  снимки не скачались, пробуем ссылками")
    return send_url(sess, d["photos"][:10], caption)

# ---------- состояние ----------

def load():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"seen": {}, "queue": [], "published": {}, "failed": {}, "urls": {}}

def save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def main():
    st = load()
    st.setdefault("seen", {})
    st.setdefault("queue", [])
    st.setdefault("failed", {})
    st.setdefault("published", {})
    st.setdefault("urls", {})
    def good(k):
        return isinstance(k, str) and k.split(":", 1)[0] in SOURCES and ":" in k
    if not isinstance(st["queue"], list):
        st["queue"] = []
    if not isinstance(st["seen"], dict):
        st["seen"] = {}
    if not isinstance(st["published"], dict):
        st["published"] = {}
    if not isinstance(st["failed"], dict):
        st["failed"] = {}
    if not isinstance(st["urls"], dict):
        st["urls"] = {}
    st["queue"] = [k for k in st["queue"] if good(k)]
    st["seen"] = {k: v for k, v in st["seen"].items() if good(k)}
    st["failed"] = {k: v for k, v in st["failed"].items() if good(k)}
    st["published"] = {k: v for k, v in st["published"].items() if good(k)}
    sess = requests.Session()

    keys, urls = get_ids(sess)
    print("всего объявлений в списках:", len(keys))
    st["urls"].update(urls)

    if TEST:
        if keys:
            d = item_data(sess, keys[0], urls[keys[0]])
            to_armenian(sess, d)
            send(sess, d, make_caption(sess, d))
        return

    in_queue = set(st["queue"])
    fresh = []
    for key in keys:
        if key in st["seen"]:
            continue
        st["seen"][key] = time.strftime("%Y-%m-%d")
        if key not in in_queue:
            fresh.append(key)

    if len(st["seen"]) > 20000:
        keep = list(st["seen"])[-20000:]
        st["seen"] = {k: st["seen"][k] for k in keep}
    if len(st["urls"]) > 5000:
        keep = list(st["urls"])[-5000:]
        st["urls"] = {k: st["urls"][k] for k in keep}

    by_site = {}
    for k in fresh:
        by_site.setdefault(k.split(":", 1)[0], []).append(k)
    mixed = []
    while any(by_site.values()):
        for s in list(by_site):
            if by_site[s]:
                mixed.append(by_site[s].pop(0))
    if mixed:
        st["queue"].extend(mixed)
        print("новых в очередь:", len(mixed))
    while len(st["queue"]) > QUEUE_MAX:
        st["queue"].pop(0)
    print("очередь:", len(st["queue"]))

    now = time.time()
    tries = 0
    while st["queue"] and tries < 120:
        if over(RUN_LIMIT):
            print("  время вышло, останавливаемся")
            break
        tries += 1
        key = st["queue"].pop(0)
        url = st["urls"].get(key)
        if not url:
            continue
        ok = False
        try:
            d = item_data(sess, key, url)
            if too_old(d.get("date_str")):
                print("  пропуск: старое", key, d["date_str"])
                st["published"][key] = now
                continue
            if ONLY_PRIVATE and d.get("is_dealer"):
                print("  пропуск: дилер", key)
                st["published"][key] = now
                continue
            if not d.get("title") and not d.get("price"):
                print("  пустые данные:", key)
                st["failed"][key] = st["failed"].get(key, 0) + 1
                if st["failed"][key] < 3:
                    st["queue"].append(key)
                continue
            to_armenian(sess, d)
            cap = make_caption(sess, d)
            ok = bool(cap) and send(sess, d, cap)
        except Exception as e:
            print("ошибка публикации:", e)
        if ok:
            st["published"][key] = now
            print("опубликовано:", key)
            break
        st["failed"][key] = st["failed"].get(key, 0) + 1
        if st["failed"][key] < 2:
            st["queue"].append(key)
        else:
            print("  брошен", key)

    if len(st["published"]) > 50000:
        keys_ = list(st["published"])[-20000:]
        st["published"] = {k: st["published"][k] for k in keys_}

    save(st)

main()
