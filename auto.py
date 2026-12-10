# -*- coding: utf-8 -*-
# Авто-объявления: igma.am + gortsarq.am + ivi.am -> Telegram.
# Одна карточка за запуск (каждые 15 минут), сайты по кругу; если на сайте нет нового — берём со следующего.
import os, re, sys, json, time, html as htmllib, requests

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

TOKEN   = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID_AUTO", "")

STATE          = "state_auto.json"
QUEUE_MAX      = 300      # максимум в очереди одного сайта
FRESH_DAYS     = 7        # если на странице есть дата и она старше — пропускаем
LIST_PAGES     = 3        # сколько страниц списка читаем на каждом сайте
FIRST_RUN_TAKE = 8        # при первом запуске сайта берём только N самых новых
TRIES_PER_SITE = 15       # сколько объявлений пробуем на одном сайте за запуск
ONLY_PRIVATE   = True
DRY_RUN        = os.environ.get("DRY_RUN") == "1"   # DRY_RUN=1 — только печатаем, не отправляем
LIMIT          = 1000     # лимит подписи (у Telegram 1024), с запасом

# телефоны самих сайтов (если вдруг попадут в объявление) — сюда можно дописать цифры без пробелов
SITE_PHONES = set()

START      = time.time()
RUN_LIMIT  = 9 * 60       # после этого новые объявления не начинаем
HARD_LIMIT = 11 * 60      # после этого прекращаем любые запросы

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

# «Նմանատիպ / Похожие / Similar» — дальше идут чужие объявления
SIMILAR_RE = re.compile(r"նմանատիպ|похожи[ех]|similar", re.I)

# ссылки ищем только в href="..." или в markdown ](...), чтобы не ловить адреса картинок
PFX = r"""(?:href=["']|\]\()\s*"""

SOURCES = {
    "ivi": {
        "base": "https://ivi.am",
        "list_url": lambda p: ("https://ivi.am/search/transport/avtomeqenaner/cars/?lt=2"
                               + (f"&page={p}" if p > 1 else "")),
        "link_re": re.compile(PFX + r"(https?://ivi\.am)?(/item/[a-z0-9\-_%]+?-(\d+)\.html)", re.I),
        "photo_re": re.compile(r"https://ivi\.am/files/images/items/\d+/\d+z[0-9a-f]+\.(?:jpg|jpeg|png|webp)", re.I),
    },
    "gortsarq": {
        "base": "https://gortsarq.am",
        "list_url": lambda p: ("https://gortsarq.am/ru/2378c-legkovye-avtomobili/"
                               + (f"page-{p}/" if p > 1 else "")),
        "link_re": re.compile(PFX + r"(https?://gortsarq\.am)?(/ru/(\d+)p-[a-z0-9\-_%]+/)", re.I),
        "photo_re": re.compile(r"https://gortsarq\.am/images/detailed/[^\s\"'<>)]+?\.(?:jpg|jpeg|png|webp)", re.I),
    },
    "igma": {
        "base": "https://igma.am",
        "list_url": lambda p: ("https://igma.am/hy/listings/207"
                               + (f"?page={p}" if p > 1 else "")),
        "link_re": re.compile(PFX + r"(https?://igma\.am)?(/(?:hy/|ru/|en/)?ads/(\d+))(?![\d])", re.I),
        "photo_re": re.compile(r"https://pub-[0-9a-f]+\.r2\.dev/ads/uploads/\d+/[0-9a-f\-]+\.(?:jpg|jpeg|png|webp)", re.I),
    },
}

# ---------------------------------------------------------------- загрузка страниц

def is_challenge(t):
    """Страница-заглушка защиты. Смотрим только начало и только явные фразы:
    слово «cloudflare» есть почти на любом сайте (скрипты), по нему блокировать нельзя."""
    low = (t or "")[:6000].lower()
    return any(m in low for m in ("just a moment", "attention required",
                                  "checking your browser", "enable javascript and cookies"))

def get_page(sess, url):
    if over(HARD_LIMIT):
        return ""
    try:
        r = sess.get(url, headers=BROWSER, timeout=40)
        if "charset" not in (r.headers.get("content-type") or "").lower():
            r.encoding = "utf-8"
        txt = r.text or ""
        if r.status_code == 200 and len(txt) > 1500 and not is_challenge(txt):
            return txt
        print(f"  напрямую {r.status_code}, {len(txt)} байт: {url[:90]}")
    except Exception as e:
        print("  напрямую ошибка:", type(e).__name__)
    if not JINA_KEY:
        return ""                      # без ключа Jina всё равно ответит 401
    h = {"User-Agent": "curl/8.5.0", "Authorization": "Bearer " + JINA_KEY}
    for attempt in range(2):
        if over(HARD_LIMIT):
            return ""
        try:
            r = sess.get(JINA + url, headers=h, timeout=40)
            if r.status_code == 200 and len(r.text or "") > 800 and not is_challenge(r.text):
                return r.text
            print(f"  jina {r.status_code}, попытка {attempt + 1}")
            if r.status_code in (401, 402):
                return ""
        except Exception as e:
            print(f"  jina ошибка: {type(e).__name__}")
        time.sleep(4 * (attempt + 1))
    return ""

def to_lines(page):
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|td|th|dt|dd|h\d|span|a|b|strong|label)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmllib.unescape(t)
    lines = []
    for ln in t.split("\n"):
        ln = " ".join(ln.replace("\xa0", " ").split())
        if ln:
            lines.append(ln)
    return lines

def main_html(page):
    """Часть страницы с самим объявлением: от заголовка <h1> до блока «похожие»."""
    m = re.search(r"<h1\b", page, re.I) or re.search(r"^# ", page, re.M)
    start = m.start() if m else 0
    sm = SIMILAR_RE.search(page, start + 500)
    end = sm.start() if sm else len(page)
    if end - start < 1000:
        end = len(page)
    return page[start:end]

# ---------------------------------------------------------------- перевод на армянский

_TR = {}

def translate(sess, text, tl="hy"):
    text = (text or "").strip()
    if not text:
        return text
    ck = (tl, text)
    if ck in _TR:
        return _TR[ck]
    res_text = text
    try:
        r = sess.get("https://translate.googleapis.com/translate_a/single",
                     params={"client": "gtx", "sl": "auto", "tl": tl,
                             "dt": "t", "q": text[:2000]}, timeout=30)
        res = "".join(p[0] for p in r.json()[0] if p and p[0]).strip()
        if res:
            res_text = res
    except Exception as e:
        print("  перевод недоступен:", type(e).__name__)
    _TR[ck] = res_text
    return res_text

def has_cyr(s):
    return bool(re.search(r"[А-Яа-яЁё]", s or ""))

def arm_share(s):
    arm = len(re.findall(r"[\u0531-\u058F]", s or ""))
    other = len(re.findall(r"[A-Za-zА-Яа-яЁё]", s or ""))
    tot = arm + other
    return (arm / tot) if tot else 1.0

def to_hy(sess, text, long_text=False):
    """Короткие значения переводим, если есть кириллица; длинный текст — если армянского <60%."""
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

# ---------------------------------------------------------------- дилеры

# слова в названии/описании, которые выдают организацию
DEALER_WORDS = ("организаци", "сотрудничаем", "наш автосалон", "наш салон",
                "наши менеджеры", "наш менеджер", "под ключ",
                "մեր ավտոսրահ", "մեր կազմակերպություն", "մեր ընկերություն",
                "մեր մենեջեր", "մեր սրահ", "our dealership")
# отдельная строка-метка на странице объявления (не меню и не фильтр)
DEALER_BADGES = {"կազմակերպություն", "ավտոսրահ", "դիլեր", "организация", "автосалон", "dealer"}
# слова в имени продавца
DEALER_NAME_WORDS = ("cars", "motors", "motor", "auto", "avto", "salon", "group", "llc",
                     "ավտո", "սպը", "ավտոսրահ", "ավտոսալոն", "ооо", "автосалон", "автодом")

def dealer_reason(name, lines, title, desc, seller, is_business):
    for ln in lines[:250]:
        if ln.lower() in DEALER_BADGES:
            return f"метка «{ln}»"
        if name == "gortsarq" and ln == "Мой магазин":
            return "метка «Мой магазин»"
    sl = (seller or "").lower()
    if sl and any(w in sl for w in DEALER_NAME_WORDS):
        return f"имя продавца «{seller}»"
    if is_business:
        return "бизнес-страница продавца"
    txt = ((title or "") + " " + (desc or "")).lower()
    for w in DEALER_WORDS:
        if w in txt:
            return f"слово «{w}» в тексте"
    return ""

# ---------------------------------------------------------------- список объявлений

def discover(sess, name):
    """[(ключ, ссылка)] одного сайта, от новых к старым (по номеру)."""
    src = SOURCES[name]
    found = {}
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
            if key in found:
                continue
            found[key] = src["base"] + path
            n += 1
        print(f"  {name} стр.{p}: {n} ссылок")
        if n == 0:
            break
        time.sleep(1)
    return sorted(found.items(), key=lambda kv: int(kv[0].split(":", 1)[1]), reverse=True)

# ---------------------------------------------------------------- разбор объявления

def spec(lines, names):
    low = [n.lower() for n in names]
    for i, ln in enumerate(lines):
        l = ln.lower().strip()
        for n in low:
            if l == n or l == n + ":":
                for j in range(i + 1, min(i + 3, len(lines))):
                    cand = lines[j].strip()
                    cl = cand.lower().rstrip(":")
                    if cl in ALL_LABELS:
                        break
                    if cand:
                        return cand[:80]
                break
            elif l.startswith(n + ":") or l.startswith(n + " :"):
                v = ln.split(":", 1)[1].strip()
                if v:
                    return v[:80]
    return ""

LABELS = {
    "mileage": ("Пробег", "Վազք", "Mileage"),
    "body":    ("Тип кузова", "Кузов", "Թափք", "Body type", "Body", "Տիպ"),
    "fuel":    ("Двигатель", "Тип двигателя", "Շարժիչ", "Շարժիչի տեսակ", "Engine type", "Engine"),
    "gear":    ("Коробка передач", "Коробка", "Փոխանցման տուփ", "Gearbox", "Transmission"),
    "wheel":   ("Руль", "Расположение руля", "Ղեկ", "Steering wheel", "Steering"),
    "color":   ("Цвет", "Գույն", "Colour", "Color", "Արտաքին գույն"),
    "drive":   ("Привод", "Ձգում", "Քարշակ", "Drive"),
    "year":    ("Год выпуска", "Տարեթիվ", "Թողարկման տարեթիվ", "Year", "Year of release"),
    "state":   ("Состояние", "Վիճակ", "Condition"),
    "modif":   ("Модификация", "Modification"),
    "salon":   ("Салон", "Սրահ", "Interior"),
    "options": ("Опции", "Օպցիաներ", "Options"),
    "place":   ("Местоположение", "Расположение", "Регион", "Տեղ", "Տեղադրություն",
                "Գտնվելու վայր", "Location", "Район"),
}
ALL_LABELS = {v.lower() for vs in LABELS.values() for v in vs}

def meta(page, prop):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']*)' % prop, page, re.I)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']%s["\']' % prop, page, re.I)
    return htmllib.unescape(m.group(1)).strip() if m else ""

def photo_key(u):
    key = u.rsplit("/", 1)[-1].lower()
    return re.sub(r"^(\d+x\d+_|m-|s-)", "", key)

def collect_photos(page, src):
    """Только фото этого объявления (без блока «Похожие»)."""
    rx = src["photo_re"]
    ms = list(rx.finditer(page))
    if not ms:
        return []
    cut_at = len(page)
    sm = SIMILAR_RE.search(page, ms[0].end())
    if sm:
        cut_at = sm.start()
    in_main = [m.group(0) for m in ms if m.start() < cut_at]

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

def fmt_num(s):
    s = re.sub(r"[.,]\d{1,2}$", "", s.strip())
    d = re.sub(r"\D", "", s)
    return f"{int(d):,}".replace(",", " ") if d else ""

NUM = r"(?<![\d.,])(\d{1,3}(?:[ ,]\d{3})+|\d+)(?:[.,]\d{1,2})?"

def find_money(lines):
    """Цена по строкам (не по всему тексту — иначе склеиваются соседние числа).
    Отсекаем курсы валют из шапки: слишком маленькие суммы не берём."""
    usd = amd = eur = ""
    for ln in lines[:150]:
        if not usd:
            m = re.search(NUM + r"\s*\$", ln)
            if m and int(re.sub(r"\D", "", m.group(1)) or 0) >= 300:
                usd = fmt_num(m.group(1)) + " $"
        if not amd:
            m = re.search(NUM + r"\s*(?:֏|դր|AMD)", ln)
            if m and int(re.sub(r"\D", "", m.group(1)) or 0) >= 50000:
                amd = fmt_num(m.group(1)) + " ֏"
        if not eur:
            m = re.search(NUM + r"\s*€", ln)
            if m and int(re.sub(r"\D", "", m.group(1)) or 0) >= 300:
                eur = fmt_num(m.group(1)) + " €"
        if usd and amd:
            break
    parts = [x for x in (usd, amd) if x]
    if not parts and eur:
        parts = [eur]
    return " · ".join(parts)

def find_phone(region_html, region_text):
    """Телефон только из блока самого объявления (не из шапки/подвала сайта)."""
    m = re.search(r"tel:(\+?[\d\-\s()]{7,})", region_html)
    raw = m.group(1) if m else ""
    if not raw:
        m = (re.search(r"\+374[\s\-()]*\d{2}[\s\-()]*\d{2,3}[\s\-]*\d{2,3}[\s\-]*\d{0,3}", region_text)
             or re.search(r"\b0\d{2}[\s\-]?\d{2}[\s\-]?\d{2}[\s\-]?\d{2}\b", region_text))
        raw = m.group(0) if m else ""
    digits = re.sub(r"\D", "", raw)
    if digits in SITE_PHONES:
        return ""
    if digits.startswith("374") and len(digits) == 11:
        return f"+374 {digits[3:5]} {digits[5:]}"
    if digits.startswith("0") and len(digits) == 9:
        return f"+374 {digits[1:3]} {digits[3:]}"
    if 9 <= len(digits) <= 12 and "x" not in raw.lower():
        return "+" + digits
    return ""

def parse_dates(text):
    out = []
    for s in re.findall(r"\b(\d{2}\.\d{2}\.\d{4})\b", text):
        try:
            out.append((time.mktime(time.strptime(s, "%d.%m.%Y")), s))
        except Exception:
            pass
    return out

def item_data(sess, key, url):
    name = key.split(":", 1)[0]
    src = SOURCES[name]
    page = get_page(sess, url)
    if not page or len(page) < 1500:
        time.sleep(3)
        page = get_page(sess, url)
    if not page:
        return {}

    region = main_html(page)
    lines = to_lines(region)
    text = "\n".join(lines)

    title = meta(page, "og:title")
    if not title:
        m = re.search(r"(?is)<title>(.*?)</title>", page) or re.search(r"^Title:\s*(.+)$", page, re.M)
        title = htmllib.unescape(m.group(1)).strip() if m else ""
    title = re.split(r"\s+[|\-–—]\s+(?:IVI|Gortsarq|Igma)", title, flags=re.I)[0]
    title = re.sub(r"\s*[|\-–—]?\s*(?:IVI|Gortsarq|Igma)(?:\.am)?\s*$", "", title, flags=re.I)
    title = strip_links(title).strip(" -–—|")

    price = find_money(lines)

    def get_specs(ls):
        return {k: spec(ls, v) for k, v in LABELS.items()}
    sp = get_specs(lines)
    if not any(sp[k] for k in ("year", "mileage", "fuel", "gear", "body")):
        sp = get_specs(to_lines(page))          # запасной вариант: вся страница

    dates = parse_dates(text)
    date_str = max(dates)[1] if dates else ""

    desc = ""
    for head in ("Описание", "Նկարագրություն", "Description", "Дополнительно"):
        for i, ln in enumerate(lines):
            if ln.lower() == head.lower() or ln.lower() == head.lower() + ":":
                chunk = []
                for nx in lines[i + 1:i + 12]:
                    if re.match(r"(?i)(продавец|похож|seller|վաճառող|նմանատիպ|телефон|show phone|զանգել|позвонить|call|поделиться|կիսվել|share|բողոքել|пожаловаться)", nx):
                        break
                    if nx.lower().rstrip(":") in ALL_LABELS:
                        continue
                    chunk.append(nx)
                desc = " ".join(chunk)[:900]
                break
        if desc:
            break
    if not desc:
        desc = meta(page, "og:description")[:900]

    if not sp["place"]:
        for ln in lines[:80]:
            if " — " in ln and len(ln) < 60 and not re.search(r"\d", ln):
                sp["place"] = ln.replace(" — ", ", ")
                break
    mil = sp["mileage"]
    if re.fullmatch(r"[\d\s.,]+", mil or ""):
        sp["mileage"] = fmt_num(mil) + " կմ"

    phone = find_phone(region, text)
    photos = collect_photos(page, src)

    seller, is_business = "", False
    if name == "gortsarq":
        m = re.search(r'company_id=\d+[^>]*>\s*([^<]{2,60})<', region)
        seller = htmllib.unescape(m.group(1)).strip() if m else ""
    elif name == "igma":
        biz = set(re.findall(r'/business/(\d+)', region))
        is_business = 0 < len(biz) <= 2
        m = re.search(r'/business/\d+[^>]*>\s*([^<]{2,60})<', region)
        seller = htmllib.unescape(m.group(1)).strip() if m else ""

    reason = dealer_reason(name, lines, title, desc, seller, is_business)

    print(f"  {key}: фото {len(photos)}, цена «{price}», тел {phone or '—'}, "
          f"дата {date_str or '—'}, продавец {('дилер: ' + reason) if reason else 'частный'}")

    return {"title": title, "title_raw": title, "price": price,
            "desc": strip_links(desc), "phone": phone,
            "photos": photos, "is_dealer": bool(reason), "mileage": sp["mileage"],
            "body": sp["body"], "body_raw": sp["body"], "fuel": sp["fuel"], "gear": sp["gear"],
            "wheel": sp["wheel"], "color": sp["color"], "drive": sp["drive"], "year": sp["year"],
            "state": sp["state"], "modif": sp["modif"], "salon": sp["salon"],
            "date_str": date_str, "place": sp["place"], "place_raw": sp["place"],
            "options": strip_links(sp["options"]), "url": url, "site": name}

def to_armenian(sess, d):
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

# ---------------------------------------------------------------- подпись

TWO_WORD_BRANDS = {"land rover", "range rover", "mercedes benz", "alfa romeo",
                   "great wall", "rolls royce", "aston martin", "lynk co"}

def hashtags(d):
    out = []
    title = d.get("title_raw") or d.get("title") or ""
    words = []
    for w in re.split(r"[\s,]+", title):
        if re.search(r"[A-Za-z]", w):                 # марка — первое слово латиницей
            w2 = re.sub(r"[^0-9A-Za-z]", "", w)
            if w2:
                words.append(w2)
    if words:
        brand = words[0]
        if len(words) > 1 and (words[0] + " " + words[1]).lower() in TWO_WORD_BRANDS:
            brand += words[1]
        if len(brand) > 1:
            out.append("#" + brand)
    body = (d.get("body_raw") or d.get("body") or "").lower()
    for key, tag in (("внедорожник", "#ջիպ"), ("suv", "#ջիպ"), ("ջիպ", "#ջիպ"),
                     ("кроссовер", "#քրոսովեր"), ("քրոսովեր", "#քրոսովեր"),
                     ("седан", "#սեդան"), ("sedan", "#սեդան"), ("սեդան", "#սեդան"),
                     ("хетчбэк", "#հետչբեք"), ("хэтчбек", "#հետչբեք"), ("hatchback", "#հետչբեք"), ("հետչբեք", "#հետչբեք"),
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
    else:
        tail.append("🔗 " + d["url"])          # номера нет — даём ссылку на объявление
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

# ---------------------------------------------------------------- фото и отправка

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
    print("  фото не скачалось:", url[:90])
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

# ---------------------------------------------------------------- состояние

def load():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception:
            pass
    return {}

def save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def main():
    st = load()
    good = lambda k: isinstance(k, str) and k.split(":", 1)[0] in SOURCES and ":" in k
    for f in ("seen", "failed", "published", "init", "queues"):
        if not isinstance(st.get(f), dict):
            st[f] = {}
    st["seen"] = {k: v for k, v in st["seen"].items() if good(k)}
    st["failed"] = {k: v for k, v in st["failed"].items() if good(k)}
    st["published"] = {k: v for k, v in st["published"].items() if good(k)}
    st.pop("queue", None)          # старая общая очередь
    st.pop("urls", None)
    st.setdefault("last_src", "")
    sess = requests.Session()
    names = list(SOURCES)

    # ---- 1. ищем новое на каждом сайте отдельно
    today = time.strftime("%Y-%m-%d")
    for name in names:
        if over(5 * 60):
            print("время на поиск вышло")
            break
        items = discover(sess, name)
        print(f"{name}: найдено {len(items)}")
        if not items:
            continue
        q = st["queues"].setdefault(name, [])
        queued = {e.split("|", 1)[0] for e in q}
        if not st["init"].get(name):
            for key, url in items:
                st["seen"][key] = today
            for key, url in reversed(items[:FIRST_RUN_TAKE]):     # самые новые, старые вперёд
                q.append(f"{key}|{url}")
            st["init"][name] = True
            print(f"{name}: первый запуск, в очередь {min(len(items), FIRST_RUN_TAKE)}")
        else:
            new = [(k, u) for k, u in items if k not in st["seen"]]
            for k, u in new:
                st["seen"][k] = today
            for k, u in sorted(new, key=lambda x: int(x[0].split(":", 1)[1])):
                if k not in queued:
                    q.append(f"{k}|{u}")
            print(f"{name}: новых {len(new)}")
        while len(q) > QUEUE_MAX:
            q.pop(0)

    if len(st["seen"]) > 30000:
        keep = list(st["seen"])[-30000:]
        st["seen"] = {k: st["seen"][k] for k in keep}
    print("очереди:", {n: len(st["queues"].get(n, [])) for n in names})

    # ---- 2. публикуем ОДНУ карточку: сайты по кругу, пустой сайт пропускаем
    last = st.get("last_src") or ""
    start = (names.index(last) + 1) % len(names) if last in names else 0
    order = names[start:] + names[:start]
    now = time.time()
    done = False
    for name in order:
        q = st["queues"].get(name, [])
        tries = 0
        while q and tries < TRIES_PER_SITE and not done:
            if over(RUN_LIMIT):
                print("  время вышло, останавливаемся")
                done = True
                break
            tries += 1
            entry = q.pop(0)
            key, url = entry.split("|", 1)
            ok = False
            try:
                d = item_data(sess, key, url)
                if not d or (not d.get("title") and not d.get("price")):
                    print("  пустые данные:", key)
                    st["failed"][key] = st["failed"].get(key, 0) + 1
                    if st["failed"][key] < 3:
                        q.append(entry)
                    continue
                if too_old(d.get("date_str")):
                    print("  пропуск: старое", key, d["date_str"])
                    st["published"][key] = now
                    continue
                if ONLY_PRIVATE and d.get("is_dealer"):
                    print("  пропуск: дилер", key)
                    st["published"][key] = now
                    continue
                to_armenian(sess, d)
                cap = make_caption(sess, d)
                if DRY_RUN:
                    print("---- DRY_RUN ----\n" + cap + "\n-----------------")
                    ok = True
                else:
                    ok = bool(cap) and send(sess, d, cap)
            except Exception as e:
                print("ошибка публикации:", type(e).__name__, e)
            if ok:
                st["published"][key] = now
                st["last_src"] = name
                print("опубликовано:", key)
                done = True
                break
            st["failed"][key] = st["failed"].get(key, 0) + 1
            if st["failed"][key] < 2:
                q.append(entry)
            else:
                print("  брошен", key)
        if done:
            break

    if len(st["published"]) > 50000:
        keys_ = list(st["published"])[-20000:]
        st["published"] = {k: st["published"][k] for k in keys_}

    save(st)

main()
