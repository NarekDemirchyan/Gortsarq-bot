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
QUEUE_MAX      = 4000     # потолок: всего объявлений в очередях всех сайтов
FRESH_DAYS     = 60       # берём объявления за последние 60 дней (по дате на странице)
LIST_PAGES     = 15       # до скольки страниц списка читаем на каждом сайте (остановка раньше, если страницы кончились)
TRIES_PER_SITE = 30       # сколько объявлений пробуем на одном сайте за запуск (старые/дилеры пропускаются)
REPOST_WHEN_EMPTY = True  # если новых объявлений нет — повторяем уже опубликованные (ещё живые на сайте)
REPOST_AFTER_DAYS = 1     # одно и то же объявление повторяем не чаще, чем раз в N дней
RESET_TOKEN    = "reset-2026-12-10"   # смена этой строки = один раз обнулить память (все ID) и собрать заново
ONLY_PRIVATE   = True
DRY_RUN        = os.environ.get("DRY_RUN") == "1"   # DRY_RUN=1 — только печатаем, не отправляем
LIMIT          = 1000     # лимит подписи (у Telegram 1024), с запасом

# телефоны самих сайтов (если вдруг попадут в объявление) — сюда можно дописать цифры без пробелов
SITE_PHONES = {"37477517575"}      # цифры: телефон из подвала gortsarq.am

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
        "list_url": lambda p: ("https://gortsarq.am/2378c-mardatar-avtomeqenaner/"
                               + (f"page-{p}/" if p > 1 else "")),
        "link_re": re.compile(PFX + r"(https?://gortsarq\.am)?(/(?:ru/)?(\d+)p-[a-z0-9\-_%]+/)", re.I),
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
    return any(m in low for m in ("just a moment", "just a second", "attention required",
                                  "checking your browser", "enable javascript and cookies",
                                  "ընդամենը մի վայրկյան", "один момент", "подождите"))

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
    t = re.sub(r"<[^>]+>", "\n", t)
    t = htmllib.unescape(t)
    lines = []
    for ln in t.split("\n"):
        ln = " ".join(ln.replace("\xa0", " ").split())
        if ln:
            lines.append(ln)
    return lines

def main_html(page, name=""):
    """Часть страницы с самим объявлением (без шапки, подвала и чужих объявлений)."""
    if name == "gortsarq":
        m = re.search(r"Особенности", page)
        h1 = re.search(r"<h1\b", page, re.I)
        start = m.start() if m else (h1.start() if h1 else 0)
        e = re.search(r"Գրանցման ամսաթիվ|Дата регистрации|Registration date", page[start:])
        end = start + e.end() + 80 if e else len(page)
        return page[start:end]
    m = re.search(r"<h1\b", page, re.I) or re.search(r"^# ", page, re.M)
    start = m.start() if m else 0
    sm = SIMILAR_RE.search(page, start + 500)
    end = sm.start() if sm else len(page)
    if end - start < 1000:
        end = len(page)
    return page[start:end]

# ---------------------------------------------------------------- перевод на армянский

_TR = {}

def src_lang(text):
    cyr = len(re.findall(r"[А-Яа-яЁё]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    arm = len(re.findall(r"[\u0531-\u058F]", text))
    if cyr and cyr >= lat and cyr >= arm * 0.3:
        return "ru"
    if lat > cyr and lat >= arm * 0.3 and lat > 3:
        return "en"
    return "auto"

def translate(sess, text, tl="hy"):
    text = (text or "").strip()
    if not text:
        return text
    ck = (tl, text)
    if ck in _TR:
        return _TR[ck]
    res_text = text
    for attempt in range(3):
        if over(HARD_LIMIT):
            break
        try:
            r = sess.get("https://translate.googleapis.com/translate_a/single",
                         params={"client": "gtx", "sl": src_lang(text), "tl": tl,
                                 "dt": "t", "q": text[:2000]}, timeout=30)
            res = "".join(p[0] for p in r.json()[0] if p and p[0]).strip()
            if res:
                res_text = res
                break
        except Exception as e:
            print("  перевод: сбой", type(e).__name__, "попытка", attempt + 1)
        time.sleep(1.5 * (attempt + 1))
    if res_text != text:
        _TR[ck] = res_text            # неудачи не запоминаем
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

SITE_WORDS = {"gortsarq", "igma", "ivi", "igma.am", "ivi.am", "gortsarq.am"}

def clean_title(t):
    t = htmllib.unescape(t or "")
    if "::" in t:                                   # «GORTSARQ :: Транспорт :: ... :: Название»
        t = t.split("::")[-1]
    if "›" in t or "»" in t:                        # «Название - Տրանսպորտ › Ավտոմեքենաներ › …»
        t = re.split(r"\s+[-–—]\s+(?=[^›»]*[›»])", t)[0]
    t = re.sub(r"^([A-Za-z]+),\s+", r"\1 ", t)         # «Nissan, Altima» -> «Nissan Altima»
    t = re.sub(r"\s*[|\-–—]\s*(?:IVI|Gortsarq|Igma)(?:\.am)?\s*$", "", t, flags=re.I)
    t = re.sub(r"^\s*(?:IVI|Gortsarq|Igma)(?:\.am)?\s*[|\-–—:]+\s*", "", t, flags=re.I)
    t = re.sub(r"^(Շատ շտապ վաճառվում է|Շտապ վաճառվում է|Վաճառվում է|Վաճառվւմ է|Продажа|Продаётся|Продается)[։:.\s]+",
               "", t, flags=re.I)
    t = re.sub(r"\s+(վաճառք|վաճառվում է)\s*$", "", t, flags=re.I)
    return strip_links(t).strip(" -–—|։:.")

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

DIAG_DONE = set()
SELLER_MAX_ADS = 4          # у частного продавца обычно мало объявлений
DEALER_BIO_WORDS = ("առք և վաճառք", "առք ու վաճառք", "ծառայությունը", "ծառայություններ",
                    "ավտոսրահ", "ավտովաճառք", "ընկերություն", "կազմակերպություն",
                    "դիլեր", "սրահ", "գովազդ", "услуги", "компания", "автосалон")

def dealer_reason(name, lines, title, desc, seller, is_business, seller_ads=None, seller_bio=""):
    for ln in lines[:250]:
        if ln.lower() in DEALER_BADGES:
            return f"метка «{ln}»"
        if name == "gortsarq" and ln == "Мой магазин":
            return "метка «Мой магазин»"
    if seller_ads is not None and seller_ads > SELLER_MAX_ADS:
        return f"у продавца {seller_ads} объявлений"
    sl = (seller or "").lower()
    if sl and any(w in sl for w in DEALER_NAME_WORDS):
        return f"имя продавца «{seller}»"
    bio = (seller_bio or "").lower()
    if bio and any(w in bio for w in DEALER_BIO_WORDS):
        return "описание продавца похоже на организацию"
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
            rest = l[len(n):] if l.startswith(n) else None
            fuzzy = (rest is not None and len(n) >= 4 and len(l) <= len(n) + 25
                     and re.match(r"^\s*[\(,]", rest) is not None)
            if l == n or l == n + ":" or fuzzy:
                if fuzzy and ":" in ln:                      # «Пробег (км): 120000» в одной строке
                    v = ln.split(":", 1)[1].strip()
                    if v:
                        return v[:80]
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
    "brand":   ("Ավտոմեքենայի մակնիշը", "Ապրանքանիշ (Բրենդ)", "Ապրանքանիշ", "Марка (Бренд)", "Марка", "Մակնիշ", "Brand"),
    "customs": ("Статус растаможки", "Растаможен", "Մաքսազերծման կարգավիճակ", "Մաքսազերծված է", "Մաքսազերծված", "Customs"),
    "owners":  ("Количество владельцев", "Սեփականատերերի քանակ", "Սեփականատերերի թիվը"),
    "extras":  ("Дополнительно", "Լրացուցիչ"),
    "mileage": ("Пробег (км или мили)", "Пробег (км)", "Пробег", "Վազք", "Mileage"),
    "body":    ("Тип кузова", "Кузов", "Թափք", "Body type", "Body", "Տիպ"),
    "fuel":    ("Двигатель", "Тип двигателя", "Վառելիքի տեսակ", "Շարժիչ", "Շարժիչի տեսակ", "Engine type", "Engine"),
    "gear":    ("Коробка передач", "Коробка", "Փոխանցման տուփ", "Gearbox", "Transmission"),
    "wheel":   ("Руль", "Расположение руля", "Ղեկի տեղակայում", "Ղեկ", "Steering wheel", "Steering"),
    "color":   ("Цвет", "Գույն", "Colour", "Color", "Արտաքին գույն"),
    "drive":   ("Привод", "Հաղորդակ (Պրիվոդ)", "Հաղորդակ", "Ձգում", "Քարշակ", "Drive"),
    "year":    ("Год выпуска", "Թողարկման տարեթիվ", "Տարի", "Տարեթիվ", "Թողարկման տարեթիվ", "Year", "Year of release"),
    "model":   ("Ավտոմեքենայի մոդելը", "Модель", "Մոդել", "Model"),
    "docs":    ("Փաստաթղթեր", "Документы"),
    "gas":     ("Գազի սարքավորումներ", "Газовое оборудование"),
    "volume":  ("Շարժիչի աշխատանքային ծավալ", "Շարժիչի ծավալը", "Շարժիչի ծավալ", "Рабочий объем двигателя",
                "Объем двигателя", "Объём двигателя", "Engine volume"),
    "state":   ("Состояние транспорта", "Состояние", "Ներկա վիճակը", "Վիճակ", "Condition"),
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

def meta_price(page):
    amt = meta(page, "product:price:amount") or meta(page, "og:price:amount")
    cur = (meta(page, "product:price:currency") or meta(page, "og:price:currency")).upper()
    digits = re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}$", "", amt or ""))
    sym = {"USD": "$", "AMD": "֏", "EUR": "€"}.get(cur, "")
    if digits and sym and int(digits) > 0:
        return f"{int(digits):,}".replace(",", " ") + " " + sym
    return ""

def find_money(lines):
    """Первая цена в тексте объявления (одна валюта — как на сайте).
    Число и знак валюты бывают в соседних строках, знак бывает и перед числом («$14,000.00»)."""
    TOK = r"\d{1,3}(?:[ ,]\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?"
    CURS = r"\$|֏|€|դր\.?|AMD|USD|EUR"
    merged, i, n = [], 0, len(lines[:200])
    while i < n:
        a = lines[i].strip()
        b = lines[i + 1].strip() if i + 1 < n else ""
        if re.fullmatch(TOK, a) and re.fullmatch(CURS, b, re.I):
            merged.append(a + " " + b); i += 2; continue
        if re.fullmatch(CURS, a, re.I) and re.fullmatch(TOK, b):
            merged.append(a + " " + b); i += 2; continue
        merged.append(a); i += 1

    def norm(c):
        c = c.lower().rstrip(".")
        return {"$": "$", "usd": "$", "֏": "֏", "դր": "֏", "amd": "֏", "€": "€", "eur": "€"}.get(c, "")

    MIN = {"$": 300, "֏": 50000, "€": 300}

    def ok(cur, num):
        digits = re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}$", "", num.strip()))
        if cur and digits and int(digits) >= MIN.get(cur, 0):
            return f"{int(digits):,}".replace(",", " ") + " " + cur
        return ""

    for ln in merged:
        for m in re.finditer(r"(?<![\d.,])(" + TOK + r")\s*(" + CURS + r")", ln, re.I):
            r = ok(norm(m.group(2)), m.group(1))
            if r:
                return r
        for m in re.finditer(r"(" + CURS + r")\s*(" + TOK + r")(?![\d])", ln, re.I):
            r = ok(norm(m.group(1)), m.group(2))
            if r:
                return r
    return ""

def fmt_phone(raw):
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("0") and len(digits) == 9:
        digits = "374" + digits[1:]
    if digits.startswith("374") and len(digits) == 11:
        return digits, f"+374 {digits[3:5]} {digits[5:]}"
    if 9 <= len(digits) <= 12:
        return digits, "+" + digits
    return "", ""

def find_phone(page_html, region_text):
    """Номер продавца: tel:-ссылки по всей странице + номера в тексте объявления.
    Номер самого сайта (SITE_PHONES) пропускаем."""
    cands = [m.group(1) for m in re.finditer(r"tel:(\+?[\d\-\s()]{7,})", page_html)]
    cands += re.findall(r"\+374[\s\-()]*\d{2}[\s\-()]*\d{2,3}[\s\-]*\d{2,3}[\s\-]*\d{0,3}", region_text)
    cands += re.findall(r"\b0\d{2}[\s\-]?\d{2}[\s\-]?\d{2}[\s\-]?\d{2}\b", region_text)
    for raw in cands:
        digits, shown = fmt_phone(raw)
        if shown and digits not in SITE_PHONES:
            return shown
    return ""

def parse_dates(text):
    out = []
    for s in re.findall(r"\b(\d{2}\.\d{2}\.\d{4})\b", text):
        try:
            out.append((time.mktime(time.strptime(s, "%d.%m.%Y")), s))
        except Exception:
            pass
    return out

STOP_STARTS = ("продавец", "похож", "seller", "վաճառող", "նմանատիպ", "телефон", "show phone",
               "զանգել", "позвонить", "call", "поделиться", "կիսվել", "share", "բողոքել",
               "пожаловаться", "տեղադրված է", "թարմացվել", "рекламный блок", "դեռ կարծիք",
               "օգտատիրոջ մասին", "дата регистрации", "գրանցման ամսաթիվ", "другие объявления",
               "объявления продавца")

def is_stop(ln):
    low = ln.lower().strip()
    return (low.startswith(STOP_STARTS) or bool(re.match(r"^\d+\s+(հայտարարություն|объявлен)", low))
            or bool(re.match(r"^\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}", low)))

def seller_block_start(lines):
    """Индекс, с которого начинается блок продавца (инициал, имя, «Дата регистрации»)."""
    for j, ln in enumerate(lines):
        if re.match(r"(?i)^(дата регистрации|գրանցման ամսաթիվ)", ln):
            k = j - 1
            if k >= 1 and len(lines[k - 1].strip()) == 1:      # буква-аватар перед именем
                k -= 1
            return max(k, 0)
    return len(lines)

DESC_TAIL_RE = re.compile(
    r"\s*(?:Տեղադրված է\s*)?\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}.*$|\s*\bID:\s*\d+.*$|"
    r"\s*\d[\d,]*\.\d{2}\s*[$֏€].*$|\s*Рекламный блок.*$|"
    r"\s*(Գրեք ձեր հարցը|Ցույց տալ հեռախոսահամարը|Ավելացնել ցանկալի|Համեմատել|"
    r"Показать телефон|Написать продавцу|Добавить в избранное|Сравнить)\b.*$", re.S)

def trim_desc(txt):
    return DESC_TAIL_RE.sub("", txt or "").strip()

def find_desc(lines):
    lines = lines[:seller_block_start(lines)]
    for head in ("описание", "նկարագրություն", "description"):
        for i, ln in enumerate(lines):
            if ln.lower().strip().rstrip(":") == head:
                chunk = []
                for nx in lines[i + 1:i + 25]:
                    if is_stop(nx):
                        break
                    if nx.lower().rstrip(":") in ALL_LABELS:
                        continue
                    chunk.append(nx)
                txt = " ".join(chunk).strip()
                txt = trim_desc(re.split(r"Տեղադրված է\s*\d", txt)[0])
                if len(txt) > 10:
                    return txt[:900]
    return ""

def desc_after_specs(lines):
    """На ivi описание идёт без заголовка — сразу после списка характеристик."""
    last = -1
    for i, ln in enumerate(lines[:150]):
        if ln.lower().strip().rstrip(":") in ALL_LABELS:
            last = i
    if last < 0:
        return ""
    chunk = []
    for nx in lines[last + 2:last + 30]:            # last+1 — значение последней характеристики
        if is_stop(nx) or re.search(r"[\d\s]\s*[$֏€]|^[$֏€]\s*\d", nx):
            break                                    # дальше уже цена/продавец/«похожие»
        if nx.lower().rstrip(":") in ALL_LABELS or len(nx) < 2:
            continue
        chunk.append(nx)
    txt = " ".join(chunk).strip()
    return txt[:900] if len(txt) > 10 else ""

def block_after(lines, heads, maxn=8):
    """Список значений под заголовком (например «Дополнительно» на gortsarq)."""
    hs = {h.lower() for h in heads}
    for i, ln in enumerate(lines):
        if ln.lower().strip().rstrip(":") in hs:
            out = []
            for nx in lines[i + 1:i + 1 + maxn]:
                if is_stop(nx) or nx.lower().rstrip(":") in ALL_LABELS:
                    break
                if re.fullmatch(r"[\d\s.,$֏€]+", nx):
                    break
                out.append(nx)
            return ", ".join(out)
    return ""

def find_seller(name, lines):
    """(имя продавца, число его объявлений, описание продавца)."""
    for j, ln in enumerate(lines):
        m = re.match(r"^(\d+)\s+(?:հայտարարություն|объявлен)", ln, re.I)
        if m and j > 0:
            prev = lines[j - 1]
            if prev.lower().startswith("рекламный"):
                prev = ""
            bio = []
            for nx in lines[j + 1:j + 6]:
                low = nx.lower()
                if low.startswith(("դեռ կարծիք", "օգտատիրոջ մասին")):
                    continue
                if low.startswith(("նմանատիպ", "похож", "similar")):
                    break
                bio.append(nx)
            return prev, int(m.group(1)), " ".join(bio)[:300]
    for j, ln in enumerate(lines):
        if re.match(r"(?i)^(дата регистрации|գրանցման ամսաթիվ)", ln) and j > 0:
            return lines[j - 1], None, ""
    return "", None, ""

GENERIC_TITLE_WORDS = {"մեքենա", "մեքենան", "մաշին", "meqena", "mekena", "mekenan", "mashin", "mashina",
                       "машина", "авто", "автомобиль", "վաճառվում", "է", "վաճառք", "վաճառվումա",
                       "sale", "for", "car", "cars", "продаю", "продается", "продам", "ավտո", "avto",
                       "auto", "ավտոմեքենա", "շտապ", "շատ", "срочно", "vachar", "vacharvum"}

def is_generic_title(t):
    words = re.findall(r"[^\W\d_]+", (t or "").lower())
    return not words or all(w in GENERIC_TITLE_WORDS for w in words)

def place_near_date(lines):
    """Место стоит рядом с датой: «Երևան , Շենգավիթ | 18.11.2026 | N 60538 | 100 / այսօր 6»."""
    for i, ln in enumerate(lines[:120]):
        if "|" in ln and re.search(r"\d{2}\.\d{2}\.\d{4}", ln):
            first = ln.split("|")[0].strip()
            if first and not re.search(r"\d", first):          # не «Տեղադրված է 08.12.2026 …»
                return first
        if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", ln):
            j = i - 1
            while j >= 0 and lines[j].strip() in ("|", "·", "-", "—", "•"):
                j -= 1
            if j >= 0:
                c = lines[j].strip()
                if 2 < len(c) < 60 and not re.search(r"\d{3,}", c):
                    return c
    return ""

def tidy_place(p):
    """Только регион/город/район: без улицы и номера дома."""
    p = re.sub(r"\s+,", ",", p or "")
    parts = [x.strip() for x in p.split(",") if x.strip()]
    parts = [x for x in parts if not re.search(r"\d", x)]
    return ", ".join(parts[:2])

def item_data(sess, key, url):
    name = key.split(":", 1)[0]
    src = SOURCES[name]
    page = get_page(sess, url)
    if not page or len(page) < 1500:
        time.sleep(3)
        page = get_page(sess, url)
    if not page:
        return {}

    region = main_html(page, name)
    lines = to_lines(region)
    text = "\n".join(lines)

    title = meta(page, "og:title")
    if not title:
        m = re.search(r"(?is)<title>(.*?)</title>", page) or re.search(r"^Title:\s*(.+)$", page, re.M)
        title = htmllib.unescape(m.group(1)).strip() if m else ""
    title = clean_title(title)
    if not title or title.lower() in SITE_WORDS:
        m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", page)
        title = clean_title(re.sub(r"<[^>]+>", " ", m.group(1))) if m else ""

    price = meta_price(page) or find_money(lines)

    def get_specs(ls):
        return {k: spec(ls, v) for k, v in LABELS.items()}
    sp = get_specs(lines)

    if is_generic_title(title) and sp["brand"]:
        title = " ".join(x for x in (short_brand(sp["brand"]), sp["model"], re.sub(r"\D", "", sp["year"])[:4]) if x)

    dates = parse_dates("\n".join(l for l in lines
                                   if not re.match(r"(?i)^(дата регистрации|գրանցման ամսաթիվ)", l)))
    date_str = max(dates)[1] if dates else ""

    desc = find_desc(lines)
    if not desc and name == "ivi":
        desc = desc_after_specs(lines)
    if not desc:
        og = meta(page, "og:description")
        if og and "::" not in og and len(og) >= 30 and og.strip() != title.strip():
            desc = og[:900]
    opts = sp["options"] or block_after(lines, ("Дополнительно", "Լրացուցիչ"))

    if not sp["place"]:
        for ln in lines[:12]:
            if " — " in ln and len(ln) < 70 and not re.search(r"\d", ln.split("|")[0]):
                sp["place"] = ln.split("|")[0].replace(" — ", ", ").strip()
                break
    if not sp["place"]:
        sp["place"] = place_near_date(lines)
    sp["place"] = tidy_place(sp["place"])
    m_own = re.match(r"\s*(\d+)", sp["owners"] or "")
    if m_own:
        sp["owners"] = m_own.group(1)                 # «1 սեփականատեր» -> «1»
    if not sp["mileage"] and name not in DIAG_DONE:
        DIAG_DONE.add(name)
        print(f"  ДИАГНОСТИКА {name}: пробег не найден, строки страницы:",
              json.dumps([l[:80] for l in lines[:90]], ensure_ascii=False))
    mil = sp["mileage"]
    if re.fullmatch(r"[\d\s.,]+", mil or ""):
        sp["mileage"] = fmt_num(mil) + " կմ"

    phone = find_phone(page, text)
    photos = collect_photos(page, src)

    seller, seller_ads, seller_bio = find_seller(name, lines)
    is_business = False
    if name == "gortsarq":
        m = re.search(r'company_id=\d+[^>]*>\s*([^<]{2,60})<', region)
        if m:
            seller = htmllib.unescape(m.group(1)).strip()
    elif name == "igma":
        biz = set(re.findall(r'/business/(\d+)', region))
        is_business = 0 < len(biz) <= 2

    reason = dealer_reason(name, lines, title, desc, seller, is_business, seller_ads, seller_bio)

    if os.environ.get("DEBUG") == "1":
        print("  DEBUG строки страницы:", json.dumps(lines[:140], ensure_ascii=False))

    print(f"  {key}: фото {len(photos)}, цена «{price}», тел {phone or '—'}, "
          f"дата {date_str or '—'}, продавец {('дилер: ' + reason) if reason else 'частный'}")

    return {"title": title, "title_raw": title, "price": price,
            "desc": strip_links(trim_desc(desc)), "phone": phone,
            "photos": photos, "is_dealer": bool(reason), "mileage": sp["mileage"],
            "body": sp["body"], "body_raw": sp["body"], "fuel": sp["fuel"], "gear": sp["gear"],
            "wheel": sp["wheel"], "color": sp["color"], "drive": sp["drive"], "year": sp["year"],
            "state": sp["state"], "modif": sp["modif"], "salon": sp["salon"],
            "date_str": date_str, "place": sp["place"], "place_raw": sp["place"],
            "options": strip_links(opts), "url": url, "site": name,
            "brand": sp["brand"], "customs": sp["customs"], "owners": sp["owners"],
            "model": sp["model"], "volume": sp["volume"], "gas": sp["gas"], "docs": sp["docs"],
            "brand_show": "" if (sp["brand"] and short_brand(sp["brand"]).lower() in title.lower()) else short_brand(sp["brand"]),
            "model_show": "" if (sp["model"] and sp["model"].lower() in title.lower()) else sp["model"],
            "seller": seller, "seller_ads": seller_ads}

def to_armenian(sess, d):
    for k in ("title", "mileage", "body", "fuel", "gear", "wheel", "color",
              "drive", "year", "state", "modif", "salon", "place", "customs", "owners",
              "volume", "brand_show", "model_show", "gas", "docs"):
        if d.get(k):
            d[k] = to_hy(sess, d[k])
    for k in ("options", "desc"):
        if d.get(k):
            d[k] = to_hy(sess, d[k], long_text=True)

def is_complete(d):
    """Публикуем только нормальную карточку: есть название, фото и (цена или хотя бы 2 характеристики)."""
    if not d or not d.get("title") or not d.get("photos"):
        return False
    n = sum(1 for k in ("year", "mileage", "body", "fuel", "gear", "drive", "wheel", "color", "state")
            if d.get(k))
    return bool(d.get("price")) or n >= 2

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

BODY_TAGS = (("внедорожник", "#ջիպ"), ("suv", "#ջիպ"), ("ջիպ", "#ջիպ"),
             ("кроссовер", "#քրոսովեր"), ("քրոսովեր", "#քրոսովեր"),
             ("седан", "#սեդան"), ("sedan", "#սեդան"), ("սեդան", "#սեդան"),
             ("хетчбэк", "#հետչբեք"), ("хэтчбек", "#հետչբեք"), ("hatchback", "#հետչբեք"),
             ("հետչբեք", "#հետչբեք"), ("հեչբեք", "#հետչբեք"),
             ("универсал", "#ունիվերսալ"), ("ունիվերսալ", "#ունիվերսալ"),
             ("купе", "#կուպե"), ("կուպե", "#կուպե"),
             ("кабриолет", "#կաբրիոլետ"), ("կաբրիոլետ", "#կաբրիոլետ"),
             ("пикап", "#պիկապ"), ("պիկապ", "#պիկապ"), ("փիքափ", "#պիկապ"),
             ("минивэн", "#մինիվեն"), ("մինիվեն", "#մինիվեն"),
             ("фургон", "#ֆուրգոն"), ("ֆուրգոն", "#ֆուրգոն"))
FUEL_TAGS = (("бензин", "#բենզին"), ("բենզին", "#բենզին"), ("дизел", "#դիզել"), ("դիզել", "#դիզել"),
             ("гибрид", "#հիբրիդ"), ("հիբրիդ", "#հիբրիդ"), ("электро", "#էլեկտրո"), ("էլեկտր", "#էլեկտրո"),
             ("газ", "#գազ"), ("գազ", "#գազ"))
NOT_A_BRAND = SITE_WORDS | {"meqena", "mekena", "mashin", "car", "cars", "auto", "avto", "sale"}

def short_brand(b):
    m = re.search(r"\(([^)]+)\)", b or "")
    return m.group(1).strip() if m else (b or "").strip()

def clean_tag(x):
    return re.sub(r"[^0-9A-Za-z\u0531-\u058FА-Яа-яЁё]", "", x or "")

def hashtags(d):
    """2–3 тега про саму машину: марка, модель, кузов, топливо. Без общих («машина») и без города."""
    out = []

    def add(t):
        if len(t) > 3 and t.lower() not in {x.lower() for x in out}:
            out.append(t)

    title = d.get("title_raw") or d.get("title") or ""
    brand = short_brand(d.get("brand") or "")
    model = (d.get("model") or "").strip()
    if not brand:                                    # марка из названия: слова латиницей
        toks = [re.sub(r"[^0-9A-Za-z]", "", w) for w in re.split(r"[\s,]+", title) if re.search(r"[A-Za-z]", w)]
        toks = [t for t in toks if t and t.lower() not in NOT_A_BRAND]
        if toks:
            brand, rest = toks[0], toks[1:2]
            if len(toks) > 1 and (toks[0] + " " + toks[1]).lower() in TWO_WORD_BRANDS:
                brand, rest = toks[0] + " " + toks[1], toks[2:3]
            if not model and rest and not rest[0].isdigit():
                model = rest[0]
    if brand and brand.lower() not in NOT_A_BRAND:
        add("#" + clean_tag(brand))
    model = re.sub(r"^\d+\s+(?=\S)", "", model)          # «2121 Niva» -> «Niva»
    if model:
        add("#" + clean_tag(model))
    body = (d.get("body_raw") or d.get("body") or "").lower()
    for key, tag in BODY_TAGS:
        if key in body:
            add(tag)
            break
    fuel = (d.get("fuel") or "").lower()
    for key, tag in FUEL_TAGS:
        if key in fuel:
            add(tag)
            break
    year = re.sub(r"\D", "", d.get("year") or "")[:4]
    if len(year) == 4:
        add("#" + year)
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
    for label, key in (("Մակնիշ", "brand_show"), ("Մոդել", "model_show"),
                       ("Տարեթիվ", "year"), ("Վազք", "mileage"), ("Թափք", "body"),
                       ("Շարժիչ", "fuel"), ("Շարժիչի ծավալ", "volume"),
                       ("Փոխանցման տուփ", "gear"), ("Քարշակ", "drive"), ("Ղեկ", "wheel"),
                       ("Գույն", "color"), ("Վիճակ", "state"), ("Մոդիֆիկացիա", "modif"),
                       ("Սրահ", "salon"), ("Գազի սարքավորում", "gas"),
                       ("Մաքսազերծում", "customs"), ("Փաստաթղթեր", "docs")):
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

    options = ""            # «Օպցիաներ» не показываем: это галочки сайта, а не текст продавца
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

BOOST_URL = "https://t.me/boost/avtorynok_arm"

def send_buttons(sess, d):
    """Если у объявления нет телефона: отдельное сообщение с двумя кнопками
    (на объявление и «поддержать группу»). Ошибка здесь не отменяет уже опубликованную карточку."""
    kb = {"inline_keyboard": [
        [{"text": "Կապվել", "url": d["url"]}],
        [{"text": "☺️ Աջակցել խմբին", "url": BOOST_URL}],
    ]}
    try:
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHAT_ID, "text": "Կապ վաճառողի հետ",
                            "reply_markup": json.dumps(kb, ensure_ascii=False),
                            "disable_web_page_preview": True}, timeout=40)
        print("telegram кнопки:", r.status_code, r.text[:150])
        return r.ok
    except Exception as e:
        print("telegram кнопки: ошибка", type(e).__name__)
        return False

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

def try_post(sess, st, name, key, url, now):
    """Берёт страницу объявления, проверяет и публикует. -> 'ok' | 'skip' | 'retry'"""
    try:
        d = item_data(sess, key, url)
        if not is_complete(d):
            print("  мало данных (нет фото/цены/характеристик):", key)
            return "retry"
        if too_old(d.get("date_str")):
            print("  пропуск: старое", key, d["date_str"])
            st["published"][key] = now
            st["skipped"][key] = now
            return "skip"
        if ONLY_PRIVATE and d.get("is_dealer"):
            print("  пропуск: дилер", key)
            st["published"][key] = now
            st["skipped"][key] = now
            return "skip"
        to_armenian(sess, d)
        cap = make_caption(sess, d)
        if DRY_RUN:
            print("---- DRY_RUN ----\n" + cap + "\n-----------------")
            if not d.get("phone"):
                print("(без телефона: после карточки будут кнопки «Կապվել» и «Աջակցել խմբին»)")
            ok = True
        else:
            ok = bool(cap) and send(sess, d, cap)
            if ok and not d.get("phone"):
                send_buttons(sess, d)
        if ok:
            st["published"][key] = now
            st["last_src"] = name
            print("опубликовано:", key)
            return "ok"
    except Exception as e:
        print("ошибка публикации:", type(e).__name__, e)
    return "retry"

def main():
    st = load()
    if st.get("reset_token") != RESET_TOKEN:
        print("СБРОС: ID, очереди и история обнулены, собираем заново за", FRESH_DAYS, "дней")
        st = {"reset_token": RESET_TOKEN}
    good = lambda k: isinstance(k, str) and k.split(":", 1)[0] in SOURCES and ":" in k
    for f in ("seen", "failed", "published", "init", "queues", "skipped"):
        if not isinstance(st.get(f), dict):
            st[f] = {}
    st["seen"] = {k: v for k, v in st["seen"].items() if good(k)}
    st["failed"] = {k: v for k, v in st["failed"].items() if good(k)}
    st["published"] = {k: v for k, v in st["published"].items() if good(k)}
    now_ts = time.time()
    st["skipped"] = {k: (v if isinstance(v, (int, float)) else now_ts)
                     for k, v in st["skipped"].items() if good(k)}
    st["skipped"] = {k: v for k, v in st["skipped"].items() if now_ts - v < 5 * 86400}
    if st.get("failed_day") != time.strftime("%Y-%m-%d"):
        st["failed"] = {}                      # ошибки «забываем» раз в сутки
        st["failed_day"] = time.strftime("%Y-%m-%d")
    st.pop("queue", None)          # старая общая очередь
    st.pop("urls", None)
    st.setdefault("last_src", "")
    sess = requests.Session()
    names = list(SOURCES)

    # ---- 1. ищем новое на каждом сайте отдельно
    live = {}
    today = time.strftime("%Y-%m-%d")
    for name in names:
        if over(5 * 60):
            print("время на поиск вышло")
            break
        items = discover(sess, name)
        live[name] = items
        print(f"{name}: найдено {len(items)}")
        if not items:
            continue
        q = st["queues"].setdefault(name, [])
        queued = {e.split("|", 1)[0] for e in q}
        if not st["init"].get(name):
            # items уже от новых к старым: сначала публикуются самые свежие
            for key, url in items:
                st["seen"][key] = today
            q[:] = [f"{key}|{url}" for key, url in items] + q
            st["init"][name] = True
            print(f"{name}: сбор с нуля, в очереди {len(q)} (даты проверим при публикации)")
        else:
            new = [(k, u) for k, u in items if k not in st["seen"]]
            for k, u in new:
                st["seen"][k] = today
            fresh = [f"{k}|{u}" for k, u in sorted(new, key=lambda x: int(x[0].split(":", 1)[1]), reverse=True)
                     if k not in queued]
            q[0:0] = fresh                      # новые объявления идут в начало очереди
            print(f"{name}: новых {len(new)}")

    # потолок очередей: лишнее (самые старые, в конце) обрезаем у самой длинной очереди
    while sum(len(v) for v in st["queues"].values()) > QUEUE_MAX:
        longest = max(st["queues"], key=lambda n: len(st["queues"][n]))
        st["queues"][longest].pop()

    if len(st["seen"]) > 30000:
        keep = list(st["seen"])[-30000:]
        st["seen"] = {k: st["seen"][k] for k in keep}
    print("пул на сайтах:", {n: len(live.get(n, [])) for n in names})
    if sum(len(v) for v in st["queues"].values()) == 0:
        t0 = time.time()
        for name in names:
            pool = sorted((st["published"].get(k, 0), k, u) for k, u in live.get(name, [])
                          if k not in st["skipped"] and st["failed"].get(k, 0) < 3
                          and t0 - st["published"].get(k, 0) >= REPOST_AFTER_DAYS * 86400)
            st["queues"][name] = [f"{k}|{u}" for _, k, u in pool]     # самые давние по публикации — первыми
        print("очереди пополнены из пула за", FRESH_DAYS, "дней")
    for name in names:
        keys = [k for k, _ in live.get(name, [])]
        n_skip = sum(1 for k in keys if k in st["skipped"])
        n_pub = sum(1 for k in keys if k in st["published"] and k not in st["skipped"])
        print(f"  итого {name}: на сайте {len(keys)}, уже публиковалось {n_pub}, "
              f"пропущено (дилер/старое) {n_skip}, в очереди {len(st['queues'].get(name, []))}")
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
            res = try_post(sess, st, name, key, url, now)
            if res == "ok":
                done = True
                break
            if res == "skip":
                continue
            st["failed"][key] = st["failed"].get(key, 0) + 1
            if st["failed"][key] < 3:
                q.append(entry)
            else:
                print("  брошен", key)
        if done:
            break

    # ---- 3. нового нет — повторяем самое давнее из уже опубликованных (если оно ещё есть на сайте)
    if not done and REPOST_WHEN_EMPTY:
        print("новых нет, ищем что повторить (не чаще раза в", REPOST_AFTER_DAYS, "дн.)")
        for name in order:
            cands = sorted((st["published"][k], k, u) for k, u in live.get(name, [])
                           if k in st["published"] and k not in st["skipped"]
                           and st["failed"].get(k, 0) < 3
                           and now - st["published"][k] >= REPOST_AFTER_DAYS * 86400)
            print(f"  {name}: можно повторить {len(cands)}")
            tries = 0
            for ts, key, url in cands:
                if over(RUN_LIMIT) or tries >= 10:
                    break
                tries += 1
                res = try_post(sess, st, name, key, url, now)
                if res == "ok":
                    done = True
                    break
                if res == "retry":
                    st["failed"][key] = st["failed"].get(key, 0) + 1
                    st["published"][key] = now          # отодвигаем, чтобы не застревать на нём
            if done:
                break

    if len(st["published"]) > 50000:
        keys_ = list(st["published"])[-20000:]
        st["published"] = {k: st["published"][k] for k in keys_}

    save(st)

main()
