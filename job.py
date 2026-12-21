# -*- coding: utf-8 -*-
"""
ԱԼԻՔ   ՝ jobs  («Աշխատանք Հայաստանում | Գործ կա»)
ԿԱՅՔԵՐ ՝ job.am + jobfinder.am + staff.am
ՖԱՅԼ   ՝ job.py | state՝ state-job.json | secrets՝ TELEGRAM_TOKEN, JOB_CHANNEL

Հերթի կանոնները՝
  * հերթում առավելագույնը QUEUE_MAX (400) հայտարարություն
  * հերթը լրացվում է հերթով՝ job.am → jobfinder → staff.am → job.am ...
  * հերթում հայտարարությունը վերջում պարտադիր հրապարակվում է (ոչ մի ստուգումով դուրս չի գալիս)
  * եթե հերթը լիքն է, հանվում է ամենահինը (հերթի սկզբինը), նորը գնում է պոչ
  * եթե Telegram-ը չընդունեց հենց այդ գրառումը (HTML սխալ), նոր փորձ չկա, հայտարարությունը հեռացվում է
  * եթե Telegram-ի ընդհանուր սխալ է (token, իրավունք, չաթ, սահմանափակում, ցանց), հայտարարությունը մնում է հերթում
  * եթե մի կայքում նոր հայտարարություն չկա, հրապարակվում է մյուսից
  * նմանատիպ հայտարարությունները իրար հետևից չեն գալիս (HOLD_MINUTES րոպե սպասում է)
"""
import os, re, sys, json, html, time
import requests
from urllib.parse import unquote

TOKEN   = os.environ.get("TELEGRAM_TOKEN", "")
CHANNEL = os.environ.get("JOB_CHANNEL", "")
STATE   = "state-job.json"

BASE    = "https://job.am"
SITEMAP = "https://job.am/sitemap/jobs.xml"
BASE2   = "https://jobfinder.am"
BASE3   = "https://staff.am"

TZ_OFFSET  = 4          # Երևան (UTC+4)
HOUR_FROM  = 8          # հրապարակումը սկսվում է 08:00
HOUR_TO    = 23         # մինչև 23:59

DAYS            = 30    # job.am-ից վերցվում է վերջին 30 օրվա sitemap-ը
QUEUE_MAX       = 400   # հերթի առաստաղ
COLLECT_SECONDS = 240   # մեկ գործարկման ընթացքում հավաքելու ժամանակի սահման
MAX_FAILS       = 3     # մեկ գործարկման ընթացքում առավելագույնը այսքան ձախողված հայտարարություն կհեռացվի
JF_PAGES        = 12
STAFF_PAGES     = 8     # staff.am-ի ցանկի էջերի քանակը (մոտ 50 հայտարարություն էջում)
STAFF_LANG      = ""    # "" = անգլերեն էջ (կառուցվածքը ստուգված է), "/am" = հայերեն էջ
JF_MIN_PAGES    = 2     # ցանկի առնվազն այսքան էջ է ստուգվում, եթե նույնիսկ առաջինում նոր հայտարարություն չկա
STAFF_MIN_PAGES = 3     # (staff.am-ի ցանկը միշտ չէ, որ ըստ ամսաթվի է)

SITES = ("am", "jf", "st")                       # հրապարակման հերթականությունը
SITE_HOST = {"am": "job.am", "jf": "jobfinder.am", "st": "staff.am"}
SITE_NAME = {"am": "job.am", "jf": "jobfinder", "st": "staff.am"}

# ԶՐՈՅԱՑՈՒՄ՝ այս թիվը փոխելիս state-ը (հերթը, բոլոր ID-ները) ամբողջությամբ մաքրվում է
STATE_VER = 20
# True՝ զրոյացման ժամանակ արդեն հրապարակվածների ID-ները և մատնահետքերը պահվում են,
# որ նույն հայտարարությունները նորից չհրապարակվեն
KEEP_PUBLISHED_ON_RESET = True

SEEN_DAYS = 35          # մերժված/հեռացված ID-ները չեն ստուգվում այսքան օր (> 30 օրվա sitemap)
KEEP_DAYS = 60          # հրապարակվածների ID-ները և մատնահետքերը պահվում են այսքան օր

PAUSE     = 2.5

# Նմանատիպ հայտարարությունները իրար հետևից չհրապարակելու կանոններ
AVOID_COMPANY = 6       # նույն ընկերությունը չի կրկնվում վերջին 6 հրապարակվածների մեջ
AVOID_TITLE   = 3       # նույն վերնագրի առաջին բառը («Ոսկերիչ ...») չի կրկնվում վերջին 3-ի մեջ
MAX_SAME_IND  = 2       # նույն ոլորտից իրար հետևից առավելագույնը 2
RECENT_KEEP   = 10
HOLD_MINUTES  = 90      # եթե մնացած բոլոր հայտարարությունները նման են վերջերս հրապարակվածներին,
                        # վերջին հրապարակումից այսքան րոպե սպասում է (հետո հրապարակվում է)
WAIT_429  = 20
TRIES_429 = 2

LIMIT  = 4000           # Telegram-ի սահմանը 4096 է
BULLET = "🔺"

# Telegram-ի այն սխալները, որոնք հենց այս գրառման մեջ են (հայտարարությունը հեռացվում է)։
# Մնացած բոլոր սխալների դեպքում (token, իրավունք, չաթ, սահմանափակում, ցանց) հայտարարությունը մնում է հերթում
ITEM_ERRORS = ("parse entities", "too long", "text is empty", "entity", "unsupported start tag", "can't find end")

DRY  = False            # test ռեժիմում state-ը չի պահպանվում
BLOCKED = set()         # կայքեր, որոնք այս գործարկման ընթացքում արգելափակեցին (429/403/խափանում)
FAILS = {}              # անընդմեջ ձախողումների հաշվիչ ըստ կայքի
MAX_HOST_FAILS = 5
STATS = {}

HDRS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "hy,ru;q=0.9,en;q=0.8",
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
}

ARM = re.compile(r"[\u0531-\u0587]")
LAT = re.compile(r"[A-Za-z]")
SITE_RE = re.compile(r"<loc>\s*(https?://job\.am/hy/job/[^<\s]+?)\s*</loc>"
                     r"\s*<lastmod>\s*(\d{4}-\d{2}-\d{2})", re.I)
DATE_ANY = re.compile(r"(\d{1,2})[./\-](\d{1,2})[./\-](\d{4})")
DAYNUM_RE = re.compile(r"^\d{1,2}[\.\-/]")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?374|0)(?:[ \t\-\(\)]*\d){8}(?!\d)")
TEL_RE = re.compile(r"""href=["']\s*tel:([^"']{6,40})["']""", re.I)
JF_LINK = re.compile(r"/jobs/[a-z0-9\-]+/(\d+)", re.I)

FIELDS = ["Աշխատավայր", "Աշխատավարձ", "Դրույք", "Աշխատանքային գրաֆիկ",
          "Աշխատանքային փորձ", "Ոլորտ", "Վերջնաժամկետ"]
HEADS = ["Նկարագրություն", "Պարտականություններ", "Պահանջներ",
         "Առավելություններ", "Նպաստավորություններ", "Հավելյալ նշումներ",
         "Աշխատավայրեր"]
HEAD_ALIASES = {
    "Հիմնական պարտականություններ": "Պարտականություններ",
    "Աշխատանքային պարտականություններ": "Պարտականություններ",
    "Աշխատանքի պարտականություններ": "Պարտականություններ",
    "Գործառույթներ": "Պարտականություններ",
    "Հիմնական պահանջներ": "Պահանջներ",
    "Աշխատանքային պահանջներ": "Պահանջներ",
    "Աշխատանքի պահանջներ": "Պահանջներ",
    "Պարտադիր պահանջներ": "Պահանջներ",
}
JF_HEADS = {"Աշխատանքի նկարագրությունը": "Նկարագրություն",
            "Աշխատանքի նկարագրություն": "Նկարագրություն",
            "Ինչ ենք առաջարկում": "Առավելություններ",
            "Մեր առաջարկը": "Առավելություններ",
            "Առավելություններ": "Առավելություններ",
            "Աշխատանքային պարտականությունները": "Պարտականություններ",
            "Աշխատանքային պարտականություններ": "Պարտականություններ",
            "Պարտականությունները": "Պարտականություններ",
            "Պարտականություններ": "Պարտականություններ",
            "Պահանջվող որակավորումները": "Պահանջներ",
            "Պահանջվող որակավորումներ": "Պահանջներ",
            "Պահանջները": "Պահանջներ",
            "Պահանջներ": "Պահանջներ",
            "Վարձատրություն և պայմաններ": "Հավելյալ նշումներ",
            "Լրացուցիչ տեղեկություններ": "Հավելյալ նշումներ",
            "Հավելյալ նշումներ": "Հավելյալ նշումներ",
            "Հավելյալ տեղեկություններ": "Հավելյալ նշումներ",
            "Աշխատանքային պայմաններ": "Հավելյալ նշումներ",
            "Մենք առաջարկում ենք": "Առավելություններ",
            "Առաջարկում ենք": "Առավելություններ",
            "Նպաստներ": "Առավելություններ",
            "Պահանջվող հմտություններ": "Պահանջներ",
            "Հիմնական պարտականություններ": "Պարտականություններ",
            "Հիմնական պահանջներ": "Պահանջներ"}
# Վերնագրի նման կարճ տողերի ճանաչում (եթե ճշգրիտ անունը ցանկում չկա)
JF_STEMS = (("պարտականություն", "Պարտականություններ"),
            ("գործառույթ", "Պարտականություններ"),
            ("որակավորում", "Պահանջներ"),
            ("պահանջ", "Պահանջներ"),
            ("առավելություն", "Առավելություններ"),
            ("առաջարկ", "Առավելություններ"),
            ("նշումներ", "Հավելյալ նշումներ"),
            ("նկարագր", "Նկարագրություն"))
# Կայքի մենյուի տողեր, որոնք երբեք հայտարարության մաս չեն
NAV_LINES = ("մուտք", "գրանցվել", "մուտք / գրանցվել", "հայ", "eng", "en", "ru", "рус",
             "աշխատանքներ", "գործընկերներ", "գնացուցակ", "մեր մասին", "կապ",
             "գլխավոր", "ռեզյումեներ", "գործատուներ")
# jobfinder-ի վերևի տվյալների պիտակները
JF_LABELS = sorted(("Աշխատանքի տեսակը", "Աշխատանքային գրաֆիկ", "Աշխատանքային փորձ",
                    "Նախընտրելի տարիք", "Հեռ. համար", "Վերջնաժամկետը", "Վերջնաժամկետ",
                    "Աշխատավայր", "Աշխատավարձ", "Կրթություն", "Գրաֆիկ", "Վայրը",
                    "Ոլորտ", "Փորձ", "Սեռ", "Հեռ", "Դրույք"), key=len, reverse=True)
LABEL_SPLIT = re.compile("(" + "|".join(re.escape(x) for x in JF_LABELS) + r")(?=\s*[`\u055d:\u0589]|\s*$)")
STOP_LINES = ("Ամբողջությամբ կարդալ", "Տեսնել ավելին", "Դիմել", "Կարդալ ավելին")
STOP_WORDS = ("Ընկերության մասին", "Տարածեք հայտարարությունը",
              "Ներբեռնեք", "ներբեռնեք", "անվճար հավելված",
              "Օգտագործման պայմաններ", "օգտագործման պայմաններ",
              "Ծառայությունների մատուցման", "կայքի պայմաններ",
              "Գաղտնիության քաղաքականություն", "Բոլոր իրավունքները",
              "Կայքը պատրաստված է", "Օգտվելով մեր կայքից",
              "Դուք ընդունում եք", "դուք համաձայնում եք",
              "Եթե արդեն գրանցված եք")
FORM = ("Անուն Ազգանուն", "Էլ. հասցե", "Նշեք գործող", "Լրացրեք դաշտերը",
        "Ուղարկել", "Կցել", "Ընտրեք ֆայլ", "Գրանցվել", "Ձեր անունը",
        "Հեռախոս *", "Ծածկագիր", "Դիմել այս")
SENT_END = (".", ":", "!", "?", "։", "»", ";", "…")
# Միայն ծրագրային կոդի նշաններ։ Փակագծերը և $ նշանը այլևս չեն մերժվում
JUNK = ("{", "}", "->", "=>", "$(", "function(", "</", "/>")
BAD_TITLES = ("Նմանատիպ աշխատանքներ", "Ակտիվ աշխատանքներ",
              "Այլ աշխատանքներ", "Վերջին աշխատանքներ", "Աշխատանքներ")
JF_META = ("Աշխատանքի տեսակը", "Վայրը", "Սեռ", "Կրթություն", "Ոլորտ",
           "Նախընտրելի տարիք", "Աշխատավարձ", "Վերջնաժամկետ", "Հեռ",
           "Վերջնաժամկետը", "Հեռ.")
INTRO_BAD = ("նախընտրությամբ", "պահանջվում է", "պահանջվում են",
             "աշխատավարձ՝", "հասցե՝", "աշխատանքային օրեր՝")
TAG_STOP = ("որ", "և", "կամ", "մեջ", "համար", "մասին", "հետ", "առանց",
            "աշխատանք", "աշխատող", "մասնագետ", "աշխատակից", "ընկերություն",
            "հայաստան", "երևան", "մարզ", "քաղաք", "թաղամաս", "պաշտոն",
            "պահանջվում", "հրավիրվում")
PLACE_LINE = re.compile(r"^[\u0531-\u0587\s\-]+,\s*[\u0531-\u0587\s\-]+$")


# ---------------------------------------------------------------- ընդհանուր

def local_now():
    return time.gmtime(time.time() + TZ_OFFSET * 3600)

def publish_window():
    h = local_now().tm_hour
    return HOUR_FROM <= h <= HOUR_TO

def bump(key):
    STATS[key] = STATS.get(key, 0) + 1

def host_of(url):
    return url.split("/")[2] if "//" in url else url

def get(sess, url):
    host = host_of(url)
    if host in BLOCKED:
        return ""
    soft = False                            # 404/410՝ հայտարարությունը ջնջվել է, կայքի խնդիր չէ
    for attempt in range(TRIES_429):
        try:
            r = sess.get(url, headers=HDRS, timeout=45)
            if r.status_code == 200 and len(r.text) > 2000:
                FAILS[host] = 0
                return r.text
            if r.status_code == 429:
                if attempt < TRIES_429 - 1:
                    print("  պատասխան 429, սպասում", WAIT_429 * (attempt + 1), "վրկ |", url)
                    time.sleep(WAIT_429 * (attempt + 1))
                    continue
                BLOCKED.add(host)
                print("  պատասխան 429, %s-ը այս գործարկման ընթացքում կանգնեցվեց" % host)
                break
            if r.status_code in (404, 410):
                soft = True
            else:
                print("  պատասխան", r.status_code, url)
            break
        except Exception as e:
            print("  ցանցի սխալ", type(e).__name__, url)
            time.sleep(3)
    if not soft and host not in BLOCKED:
        FAILS[host] = FAILS.get(host, 0) + 1
        if FAILS[host] >= MAX_HOST_FAILS:
            BLOCKED.add(host)
            print("  %s-ը անընդմեջ %d անգամ չբացվեց, այս գործարկման ընթացքում կանգնեցվեց" % (host, FAILS[host]))
    print("  չկարդացվեց |", url)
    return ""

def text_of(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = html.unescape(h)
    h = re.sub(r"(?i)<br\s*/?>", "\n", h)
    h = re.sub(r"(?i)</(div|p|li|h1|h2|h3|h4|h5|h6|tr|section|ul|ol)>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    h = html.unescape(h).replace("\r", "")
    out = []
    for line in h.split("\n"):
        line = " ".join(line.split()).strip(" `:")
        if line:
            out.append(line)
    return "\n".join(out)

def main_text(t):
    """Կտրում է «Նմանատիպ աշխատանքներ» բաժնից սկսած, որ ուրիշ հայտարարության տվյալներ չմտնեն"""
    k = t.find("Նմանատիպ աշխատանքներ")
    return t[:k] if k > 500 else t

def clean(s):
    s = re.sub(r"\s+", " ", s or "").strip(" `:,;»\"'")
    return re.sub(r"[,;։]+$", "", s).strip()

def esc(s):
    return html.escape(s or "", quote=False)

def junk(s):
    return any(ch in s for ch in JUNK)

def boiler(s):
    low = (s or "").lower()
    return any(w.lower() in low for w in STOP_WORDS)

def money(s):
    s = clean(s or "")
    if not re.search(r"\d", s):
        return ""
    return re.sub(r"\.0{3,}$", ".000", s)

def fp_of(text):
    t = " ".join((text or "").lower().split())[:300]
    h = 0
    for ch in t:
        h = (h * 131 + ord(ch)) % 1000000007
    return "fp%d" % h

def expired(dl):
    if not dl:
        return False
    try:
        d, m, y = [int(x) for x in re.split(r"[./\-]", dl)]
        return (y, m, d) < local_now()[:3]
    except Exception:
        return False

def deadline_of(t):
    m = re.search(r"Վերջնաժամկետ", t)
    if not m:
        return ""
    d = DATE_ANY.search(t[m.end():m.end() + 150])
    if not d:
        return ""
    return "%02d.%02d.%s" % (int(d.group(1)), int(d.group(2)), d.group(3))

def title_of(html_text, tags=("h1",)):
    for tag in tags:
        m = re.search(r"(?is)<%s[^>]*>(.*?)</%s>" % (tag, tag), html_text)
        if m:
            cand = clean(text_of(m.group(1)))
            if cand and cand not in BAD_TITLES:
                return cand
    m = re.search(r'(?is)<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html_text)
    if m:
        cand = clean(html.unescape(m.group(1)))
        if cand and cand not in BAD_TITLES:
            return cand
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html_text)
    if m:
        return clean(text_of(m.group(1)).split("|")[0])
    return ""

# Կայքերի սեփական համարները (footer-ում են), որոնք երբեք հայտարարության համար չեն
SITE_PHONES = ("+374 94 211 012", "+374 11 900 901", "+374 43 901 900")

def core_html(h):
    """Հայտարարության HTML-ը մինչև footer-ը և «Նմանատիպ աշխատանքներ» բաժինը,
    որ կայքի սեփական հեռախոսը (footer-ի tel: հղումը) չընկնի հայտարարության մեջ"""
    cut = len(h)
    for mark in ("<footer", "Նմանատիպ աշխատանքներ"):
        k = h.find(mark)
        if 500 < k < cut:
            cut = k
    return h[:cut]

def norm_phone(raw):
    """Վերադարձնում է միայն ճիշտ հայկական համար (+374 XX XXX XXX), այլապես դատարկ տող"""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("374") and len(digits) == 11:
        d = digits[3:]
    elif digits.startswith("0") and len(digits) == 9:
        d = digits[1:]
    else:
        return ""
    return "+374 %s %s %s" % (d[:2], d[2:5], d[5:])

def phones_of(html_text, t):
    raw = [unquote(m.group(1)) for m in TEL_RE.finditer(html_text)]
    raw += [m.group(0) for m in PHONE_RE.finditer(t)]
    res = []
    for p in raw:
        p = norm_phone(p)
        if p and p not in res and p not in SITE_PHONES:
            res.append(p)
    return res[:2]

def field(block, label):
    m = re.search(re.escape(label), block)
    if not m:
        return ""
    tail = block[m.end():m.end() + 300]
    vals = []
    for raw in tail.split("\n")[:4]:
        line = clean(raw)
        if not line:
            continue
        if any(line.startswith(x) for x in FIELDS) or line.startswith("Հեռ"):
            break
        if DATE_ANY.search(line) or DAYNUM_RE.match(line):
            break
        vals.append(line)
        # արժեքը շարունակվում է հաջորդ տողում միայն եթե այս տողը վերջանում է ստորակետով
        if not raw.rstrip().endswith((",", "/")) or len(vals) >= 2:
            break
    val = clean(", ".join(vals))[:120]
    if junk(val):
        return ""
    return val

def tags_of(title, ind=""):
    tags = []
    src = re.split(r"[|/(–—-]", clean(title or ""))[0]
    for w in re.split(r"[\s,]+", src):
        w = clean(w)
        if len(w) < 4 or len(w) > 22:
            continue
        if not ARM.search(w):
            continue
        if w.lower() in TAG_STOP:
            continue
        t = "#" + w.replace(" ", "_")
        if t not in tags:
            tags.append(t)
        if len(tags) >= 2:
            break
    for part in re.split(r"[,;/]", clean(ind or "")):
        w = clean(part)
        if len(w) < 5 or len(w) > 22 or not ARM.search(w):
            continue
        if w.lower() in TAG_STOP:
            continue
        t = "#" + w.replace(" ", "_")
        if t not in tags:
            tags.append(t)
        if len(tags) >= 3:
            break
    return tags[:3]

def is_armenian(title, body):
    armenian = len(ARM.findall(title)) * 3 + len(ARM.findall(body))
    latin = len(LAT.findall(body))
    if armenian < 30:
        return False
    return armenian >= latin * 0.6

def join_ok(prev):
    return bool(prev) and not prev.rstrip().endswith(SENT_END)

def add_item(cur, item):
    if junk(item):
        return
    if item[0].islower() and cur[1] and join_ok(cur[1][-1]):
        cur[1][-1] = (cur[1][-1] + " " + item)[:400]
    elif len(item) > 3:
        cur[1].append(item[:400])


# ---------------------------------------------------------------- գրառման տեսքը

def make_caption(d):
    """Տեսքը նույնն է, ինչ նախկինում։ Եթե երկար է, ավելորդ կետերը դուրս են մնում
    (HTML-ը երբեք չի կտրվում), իսկ վերջին մասը (ժամկետ, համար, հեշթեգեր) միշտ մնում է։"""
    head = ["<b>%s</b>" % esc(d["title"])]
    if d["company"]:
        head.append(esc(d["company"]))
    meta = []
    for k, v in (("Աշխատավայր", d["place"]), ("Աշխատավարձ", d["salary"]),
                 ("Դրույք", d["type"]), ("Գրաֆիկ", d["sched"]),
                 ("Փորձ", d["exp"]), ("Ոլորտ", d["ind"])):
        if v:
            meta.append("• %s՝ %s" % (k, esc(v)))
    if meta:
        head.append("")
        head.extend(meta)

    foot = [""]
    if d["deadline"]:
        foot.append("⏳ Վերջնաժամկետ՝ %s" % d["deadline"])
    if d["phones"]:
        foot.append("📞 Հեռ.՝ %s" % esc(", ".join(d["phones"])))
    if d["tags"]:
        foot.append("")
        foot.append(" ".join(d["tags"]))

    room = LIMIT - len("\n".join(head)) - len("\n".join(foot)) - 10
    body, used, cut = [], 0, False
    for name, items in d["sections"]:
        if not items:
            continue
        hdr = "🔹 <b>%s</b>" % esc(name)
        lines, cost = [], len(hdr) + 2
        for it in items:
            line = "%s %s" % (BULLET, esc(it))
            if used + cost + len(line) + 1 > room:
                cut = True
                break
            lines.append(line)
            cost += len(line) + 1
        if lines:
            body.append("")
            body.append(hdr)
            body.extend(lines)
            used += cost
        if cut:
            break

    out = "\n".join(head + body + foot).strip()
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    if len(out) > 4090:
        out = "\n".join(head + foot).strip()
    return out


# ---------------------------------------------------------------- job.am

def parse_am(html_text, path):
    t = main_text(text_of(html_text))
    title = title_of(html_text, ("h1", "h2"))

    company = ""
    for m in re.finditer(r'(?is)<a[^>]+href="[^"]*?/hy/company/[^"]*"[^>]*>(.*?)</a>', html_text):
        cand = clean(text_of(m.group(1)))
        if cand:
            company = cand
            break

    start = t.find(title) if title else -1
    stop = t.find("Նկարագրություն")
    if stop < 0:
        stop = (start + len(title)) if start >= 0 else 0
    block = t[:stop] if start < 0 else t[start:stop]

    body_end = len(t)
    for w in STOP_WORDS:
        k = t.find(w, stop + 5)
        if k > stop and k < body_end:
            body_end = k
    body = t[stop:body_end]

    sections, cur = [], None
    for line in body.split("\n"):
        low = clean(line)
        if not low or low in STOP_LINES:
            continue
        if boiler(low):
            break
        if any(f in low for f in FORM):
            break
        bare = low.lstrip("—–-•·🔺 ")
        key = next((h for h in HEADS if bare.startswith(h)), None) \
              or next((k for k in HEAD_ALIASES if bare.startswith(k)), None)
        hit = HEAD_ALIASES.get(key, key) if key else None
        if hit:
            same = next((s for s in sections if s[0] == hit), None)
            if same is not None:
                cur = same
            else:
                cur = [hit, []]
                sections.append(cur)
            rest = clean(bare[len(key):])
            if rest and rest not in ("՝", ":"):
                cur[1].append(rest)
        elif cur is not None:
            item = clean(low.lstrip("—-•·–🔺"))
            if not item or item in STOP_LINES:
                continue
            add_item(cur, item)

    limits = {"Նկարագրություն": 4, "Պարտականություններ": 12, "Պահանջներ": 12,
              "Առավելություններ": 10, "Նպաստավորություններ": 10,
              "Հավելյալ նշումներ": 8, "Աշխատավայրեր": 4}
    clean_sections = []
    for head, items in sections:
        uniq = []
        for it in items:
            if it not in uniq and ARM.search(it) and not boiler(it):
                uniq.append(it)
        uniq = uniq[:limits.get(head, 8)]
        if uniq:
            clean_sections.append((head, uniq))

    if not clean_sections:
        plain = []
        for line in body.split("\n"):
            low = clean(line.lstrip("—-•·–🔺"))
            if not low or low in STOP_LINES or low == title or boiler(low):
                continue
            if any(f in low for f in FORM):
                break
            if len(low) > 25 and ARM.search(low) and low not in plain:
                plain.append(low[:400])
            if len(plain) >= 4:
                break
        if plain:
            clean_sections = [("Նկարագրություն", plain)]

    ind = field(block, "Ոլորտ")

    return {
        "id": path.rstrip("/").split("-")[-1],
        "title": title[:90],
        "company": company[:70],
        "place": field(block, "Աշխատավայր")[:70],
        "salary": money(re.sub(r"^Ամսական\s*", "", field(block, "Աշխատավարձ")))[:60],
        "type": field(block, "Դրույք")[:50],
        "sched": field(block, "Աշխատանքային գրաֆիկ")[:70],
        "exp": field(block, "Աշխատանքային փորձ")[:50],
        "ind": ind[:90],
        "deadline": deadline_of(t),
        "phones": phones_of(core_html(html_text), t),
        "sections": clean_sections,
        "tags": tags_of(title, ind),
        "hy": is_armenian(title, body),
    }


# ---------------------------------------------------------------- jobfinder

def jf_head(line):
    """Եթե տողը բաժնի վերնագիր է՝ վերադարձնում է (բաժնի անուն, նույն տողի մնացած տեքստ), այլապես (None, "")"""
    head = JF_HEADS.get(line)
    if head:
        return head, ""
    for k, v in JF_HEADS.items():
        if line.startswith(k) and len(line) - len(k) < 60:
            if len(line) == len(k) or not line[len(k)].isalpha():
                rest = clean(line[len(k):].lstrip(" `\u055d:\u0589-–"))
                return v, rest
    low = line.lower()
    words = line.split()
    if (1 <= len(words) <= 3 and len(line) <= 40 and line[0].isupper()
            and not re.search(r"[.\u0589:;,!?()\d]", line)
            and not low.startswith("պահանջվում")):
        for stem, v in JF_STEMS:
            if stem in low:
                return v, ""
    return None, ""

def jf_header(t, title):
    """Վերնագրից հետո մինչև առաջին բաժինը եղած տողերը (Վայրը, Աշխատավարձ, Ոլորտ ...)"""
    lines = [clean(x) for x in t.split("\n")]
    lines = [x for x in lines if x]
    tc = clean(title).lower()
    start = -1
    for i, x in enumerate(lines):
        c = re.sub(r"\s+", " ", x.lower()).strip(" «»\"'")
        if tc and (c == tc or (len(c) > 6 and c.startswith(tc))):
            start = i + 1
            break
    if start < 0:
        return []
    out = []
    for x in lines[start:start + 40]:
        if jf_head(x)[0]:
            break
        for part in LABEL_SPLIT.sub(lambda m: "\n" + m.group(1), x).split("\n"):
            part = clean(part)
            if part:
                out.append(part)
    return out

def jf_lab(lines, names):
    """Փնտրում է պիտակը (Վայրը, Ոլորտ ...)։ Արժեքը կարող է լինել նույն տողում (` ՝ : նշաններից հետո)
    կամ հաջորդ տողում"""
    for name in names:
        for i, line in enumerate(lines):
            if not line.startswith(name):
                continue
            rest = line[len(name):]
            if rest and rest[0].isalpha():
                continue
            rest = clean(rest.lstrip(" \t`\u055d:\u0589-–"))
            if rest:
                val = rest
            else:
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                if (not nxt or nxt.startswith(STOP_LINES)
                        or any(nxt.startswith(x) for x in JF_LABELS)):
                    continue
                val = clean(nxt)
            if val and not junk(val):
                return val
    return ""

def jf_sections(t, title="", company=""):
    lines = [clean(x) for x in t.split("\n")]
    lines = [x for x in lines if x]

    t_core = clean(title).lower()
    meta = [t_core, clean(company).lower()]

    def is_title(x):
        c = re.sub(r"\s+", " ", x.lower()).strip(" «»\"'")
        return bool(t_core) and (c == t_core or (len(c) > 6 and c.startswith(t_core)))

    # Վերնագրից առաջ եղած ամեն ինչ (մենյու, մուտք, լեզու) բաց է թողնվում
    after = not any(is_title(x) for x in lines)
    sections, cur, started, intro = [], None, False, []

    for line in lines:
        low = line.lower()
        core = re.sub(r"\s+", " ", low).strip(" «»\"'")
        if not after:
            if is_title(line):
                after = True
            continue
        if "jobfinder" in low:
            continue
        if core in NAV_LINES:
            continue
        if core in meta:
            continue
        if any(m and (core.startswith(m) or m.startswith(core)) and len(core) > 6
               for m in meta if m):
            continue
        if PLACE_LINE.match(line):
            continue
        if low in [x.lower() for x in JF_META]:
            continue
        if line in STOP_LINES or any(f in line for f in FORM):
            continue
        if "ստեղծել" in low or "ռեզյումե" in low or "տեղադրել հայտարարություն" in low:
            continue

        head, rest0 = jf_head(line)

        if head:
            if not started and intro:
                first = [x for x in intro if ARM.search(x) and not boiler(x)]
                if first:
                    sections.append(["Նկարագրություն", first[:5]])
            started = True
            cur = [head, []]
            sections.append(cur)
            if rest0:
                add_item(cur, rest0)
            continue

        if started and (line.startswith("Դիմել") or line.startswith("Ընկերության մասին")):
            break
        if started and boiler(line):
            break

        if not started:
            if any(line.startswith(x) for x in JF_META):
                continue
            if any(line.startswith(x) for x in JF_LABELS) or LABEL_SPLIT.search(line):
                continue
            if re.search(r"\d{2}[./]\d{2}[./]\d{4}", line):
                continue
            if any(low.startswith(b) for b in INTRO_BAD):
                continue
            # նախաբանում վերցվում են միայն իսկական նախադասությունները (ոչ կարճ մենյուի բառերը)
            if len(line) >= 30 and len(intro) < 14 and line not in intro:
                intro.append(line)
            continue

        if cur is None:
            continue
        it = clean(line.lstrip("-–•—🔺 "))
        if not it or not ARM.search(it) or len(it) < 3:
            continue
        add_item(cur, it)

    if not started and intro:
        first = [x for x in intro if ARM.search(x) and not boiler(x)]
        if first:
            sections.append(["Նկարագրություն", first[:5]])

    # Նույն անունով բաժինները միացվում են (չի լինում երկու «Նկարագրություն»)
    merged = []
    for head, items in sections:
        same = next((m for m in merged if m[0] == head), None)
        if same is None:
            merged.append([head, list(items)])
        else:
            same[1].extend(items)

    limits = {"Նկարագրություն": 6, "Առավելություններ": 10,
              "Պարտականություններ": 12, "Պահանջներ": 12,
              "Հավելյալ նշումներ": 8}
    out = []
    for head, items in merged:
        uniq = []
        for it in items:
            if it not in uniq and not boiler(it):
                uniq.append(it)
        uniq = uniq[:limits.get(head, 8)]
        if uniq:
            out.append((head, uniq))
    return out

def parse_jf(html_text, pid):
    t = main_text(text_of(html_text))
    title = title_of(html_text, ("h1", "h2", "h3", "h4", "h5"))

    company = ""
    for m in re.finditer(r'(?is)<a[^>]+href="[^"]*?/company/[^"]*"[^>]*>(.*?)</a>', html_text):
        cand = clean(text_of(m.group(1)))
        if cand:
            company = cand
            break

    hdr = jf_header(t, title)

    def lab(*names):
        return jf_lab(hdr, names)

    ind = lab("Ոլորտ")
    place = re.sub(r"\s*,\s*", ", ", lab("Վայրը", "Աշխատավայր")).replace("Հայաստան, ", "")

    return {
        "id": str(pid),
        "title": title[:90],
        "company": company[:70],
        "place": place[:70],
        "salary": money(re.sub(r"^Ամսական\s*", "", lab("Աշխատավարձ")))[:60],
        "type": lab("Աշխատանքի տեսակը", "Դրույք")[:50],
        "sched": lab("Աշխատանքային գրաֆիկ", "Գրաֆիկ")[:70],
        "exp": lab("Աշխատանքային փորձ", "Փորձ")[:50],
        "ind": ind[:90],
        "deadline": deadline_of(t),
        "phones": phones_of(core_html(html_text), t),
        "sections": jf_sections(t, title, company),
        "tags": tags_of(title, ind),
        "hy": is_armenian(title, t),
    }


# ---------------------------------------------------------------- staff.am

STAFF_LINK = re.compile(r"""href=["'](?:https?://(?:www\.)?staff\.am)?/(?:en/|am/|ru/)?jobs/([a-z0-9\-]+/[a-z0-9\-]+)["']""", re.I)

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "հունվար": 1, "փետրվար": 2, "մարտ": 3, "ապրիլ": 4, "մայիս": 5, "հունիս": 6, "հուլիս": 7,
    "օգոստոս": 8, "սեպտեմբեր": 9, "հոկտեմբեր": 10, "նոյեմբեր": 11, "դեկտեմբեր": 12,
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7,
    "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
CITIES = {
    "yerevan": "Երևան", "երևան": "Երևան", "ереван": "Երևան", "gyumri": "Գյումրի",
    "vanadzor": "Վանաձոր", "abovyan": "Աբովյան", "kapan": "Կապան", "arinj": "Առինջ",
    "yeghegnadzor": "Եղեգնաձոր", "dilijan": "Դիլիջան", "vagharshapat": "Վաղարշապատ",
    "hrazdan": "Հրազդան", "sevan": "Սևան", "ijevan": "Իջևան", "armavir": "Արմավիր",
    "artashat": "Արտաշատ", "masis": "Մասիս", "charentsavan": "Չարենցավան", "gavar": "Գավառ",
    "goris": "Գորիս", "alaverdi": "Ալավերդի", "stepanavan": "Ստեփանավան", "tashir": "Տաշիր",
    "ashtarak": "Աշտարակ", "yeghvard": "Եղվարդ", "eghvard": "Եղվարդ", "gyumri ": "Գյումրի",
}
STAFF_TYPES = (("full time", "Լրիվ դրույք"), ("part time", "Ոչ լրիվ դրույք"),
               ("internship", "Պրակտիկա"), ("remote", "Հեռավար"))
STAFF_LEVELS = (("c level", "Ղեկավար մակարդակ"), ("mid level", "Միջին"), ("senior", "Ավագ"),
                ("junior", "Կրտսեր"), ("student", "Ուսանող"))
STAFF_CATS = {
    "sales-management": "Վաճառք", "banking": "Բանկային գործ", "procurement": "Գնումներ, Լոգիստիկա",
    "bookkeeping": "Հաշվապահություն", "legal": "Իրավաբանություն", "office-work": "Գրասենյակային աշխատանք",
    "tourism": "Զբոսաշրջություն", "education-training": "Կրթություն", "healthcare": "Առողջապահություն",
    "software-development": "ՏՏ", "other-it": "ՏՏ", "network": "ՏՏ", "network-admin": "ՏՏ",
    "it-support": "ՏՏ", "quality-assurance": "ՏՏ", "ai": "ՏՏ", "audit": "Աուդիտ",
    "finance-management": "Ֆինանսներ", "gaming-betting": "Խաղային ոլորտ",
    "project-management": "Նախագծերի կառավարում", "other-services": "Այլ ոլորտներ",
    "business": "Բիզնես վերլուծություն",
}
# Բաժինների վերնագրեր (անգլերեն և հայերեն)։ SKIP՝ բաց է թողնվում, STOP՝ ավարտ
STAFF_HEADS = {
    "job description": "Նկարագրություն", "description": "Նկարագրություն",
    "աշխատանքի նկարագրություն": "Նկարագրություն", "աշխատանքի նկարագրությունը": "Նկարագրություն",
    "job responsibilities": "Պարտականություններ", "responsibilities": "Պարտականություններ",
    "աշխատանքային պարտականություններ": "Պարտականություններ", "պարտականություններ": "Պարտականություններ",
    "required qualifications": "Պահանջներ", "requirements": "Պահանջներ", "qualifications": "Պահանջներ",
    "պահանջվող որակավորումներ": "Պահանջներ", "պահանջներ": "Պահանջներ", "պահանջվող հմտություններ": "Պահանջներ",
    "additional information": "Հավելյալ նշումներ", "additional notes": "Հավելյալ նշումներ",
    "լրացուցիչ տեղեկություններ": "Հավելյալ նշումներ", "լրացուցիչ տեղեկատվություն": "Հավելյալ նշումներ",
    "հավելյալ նշումներ": "Հավելյալ նշումներ",
    "benefits": "Առավելություններ", "what we offer": "Առավելություններ",
    "առավելություններ": "Առավելություններ", "ինչ ենք առաջարկում": "Առավելություններ",
    "required candidate level": "SKIP", "professional skills": "SKIP", "personal skills": "SKIP",
    "salary": "SKIP", "premium tools": "SKIP", "few more jobs you will love": "SKIP",
    "you might also want to check": "SKIP", "photo gallery": "SKIP",
    "մասնագիտական հմտություններ": "SKIP", "անձնական հմտություններ": "SKIP", "աշխատավարձ": "SKIP",
    "apply now": "STOP", "contacts": "STOP", "contact details": "STOP", "similar jobs": "STOP",
    "դիմել": "STOP", "կոնտակտներ": "STOP", "կոնտակտային տվյալներ": "STOP", "նմանատիպ աշխատանքներ": "STOP",
}
STAFF_SKIP_PREFIX = ("required candidate level", "professional skills", "personal skills", "premium tools")

def staff_deadline(t):
    for m in re.finditer(r"(\d{1,2})\s+([^\W\d_]{3,12})\s+(\d{4})", t):
        mon = MONTHS.get(m.group(2).lower())
        if mon:
            return "%02d.%02d.%s" % (int(m.group(1)), mon, m.group(3))
    return ""

def staff_head(line):
    key = " ".join(line.lower().split()).strip(" :")
    act = STAFF_HEADS.get(key)
    if act:
        return act
    if any(key.startswith(p) for p in STAFF_SKIP_PREFIX):
        return "SKIP"
    return None

def staff_salary(lines):
    for i, x in enumerate(lines):
        if staff_head(x) == "SKIP" and x.lower().strip(" :") in ("salary", "աշխատավարձ") and i + 1 < len(lines):
            nums = []
            for g in re.findall(r"\d[\d\s,.]*", lines[i + 1]):
                digits = re.sub(r"\D", "", g)
                if digits:
                    nums.append(int(digits))
            nums = [n for n in nums if n > 0]
            if nums:
                return "-".join("{:,}".format(n) for n in nums[:2])
    return ""

def parse_staff(html_text, sid):
    t = text_of(html_text)
    title = title_of(html_text, ("h1",))

    company = ""
    for m in re.finditer(r'(?is)<a[^>]+href="[^"]*?/company/[^"]*"[^>]*>(.*?)</a>', html_text):
        cand = clean(text_of(m.group(1)))
        if cand:
            company = cand
            break

    lines = [clean(x) for x in t.split("\n")]
    lines = [x for x in lines if x]
    start = next((i for i, x in enumerate(lines) if title and x == title), -1)
    head_lines = lines[start + 1:start + 30] if start >= 0 else []
    head_text = " ".join(head_lines).lower()

    place = ""
    for x in head_lines[:12]:
        low = re.sub(r"\s*\(.*?\)\s*$", "", x).strip().lower()
        if low in CITIES:
            place = CITIES[low] + (" (հեռավար)" if "remote" in x.lower() else "")
            break
    typ = next((v for k, v in STAFF_TYPES if k in head_text), "")
    exp = next((v for k, v in STAFF_LEVELS if k in head_text), "")
    ind = STAFF_CATS.get(sid.split("/")[0], "")

    sections, cur, started, all_items = [], None, False, []
    for i, line in enumerate(lines):
        if i <= start:
            continue
        act = staff_head(line)
        if act == "STOP":
            if started:
                break
            cur = None
            continue
        if act == "SKIP":
            cur = None
            continue
        if act:
            cur = next((sec for sec in sections if sec[0] == act), None)
            if cur is None:
                cur = [act, []]
                sections.append(cur)
            continue
        if cur is None:
            continue
        it = clean(line.lstrip("-–•—🔺 "))
        if not it or len(it) < 3:
            continue
        all_items.append(it)
        if ARM.search(it):
            add_item(cur, it)
            started = True

    limits = {"Նկարագրություն": 4, "Պարտականություններ": 12, "Պահանջներ": 12,
              "Առավելություններ": 10, "Հավելյալ նշումներ": 8}
    clean_sections = []
    for name, items in sections:
        uniq = []
        for it in items:
            if it not in uniq and not boiler(it):
                uniq.append(it)
        uniq = uniq[:limits.get(name, 8)]
        if uniq:
            clean_sections.append((name, uniq))

    return {
        "id": sid,
        "title": title[:90],
        "company": company[:70],
        "place": place[:70],
        "salary": staff_salary(lines)[:60],
        "type": typ[:50],
        "sched": "",
        "exp": exp[:50],
        "ind": ind[:90],
        "deadline": staff_deadline(" ".join(lines[:60])),
        "phones": phones_of(core_html(html_text), t),
        "sections": clean_sections,
        "tags": tags_of(title, ind),
        "hy": is_armenian(title, " ".join(all_items)),
    }

def staff_listing(sess, st, have):
    """staff.am. ցանկը էջ առ էջ (նորերը առաջինը), վերադարձնում է ամենահինից դեպի նորը"""
    ids = []
    for page in range(1, STAFF_PAGES + 1):
        url = BASE3 + "/jobs" if page == 1 else BASE3 + "/jobs?page=%d" % page
        h = get(sess, url)
        if not h:
            print("  staff.am էջ", page, "չբացվեց")
            break
        page_ids = []
        for x in STAFF_LINK.findall(h):
            x = x.lower()
            if x not in page_ids and x not in ids:
                page_ids.append(x)
        fresh = [x for x in page_ids
                 if x not in st["seen"] and x not in st["published"] and x not in have]
        print("  staff էջ", page, "->", len(page_ids), "| նոր՝", len(fresh))
        if not page_ids:
            print("  staff՝ էջը դատարկ է կամ կրկնում է նախորդը, կանգ")
            break
        ids.extend(fresh)
        if not fresh and page >= STAFF_MIN_PAGES:
            break
        time.sleep(PAUSE)
    ids.reverse()
    print("staff՝ ստուգելու նոր", len(ids))
    return ids


# ---------------------------------------------------------------- state

def fresh_state():
    return {"ver": STATE_VER, "queue": [], "seen": {}, "seen_at": {},
            "published": {}, "fps": {}, "jam_list": [], "jf_list": [], "st_list": [],
            "turn": "am", "last_site": "", "recent": [],
            "daily": {}, "last_pub": {}}

def load():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        st = None
    if not isinstance(st, dict):
        print("state-ը չկա, սկսում եմ զրոյից")
        return fresh_state()
    if st.get("ver") != STATE_VER:
        new = fresh_state()
        if KEEP_PUBLISHED_ON_RESET:
            new["published"] = st.get("published", {})
            new["fps"] = st.get("fps", {})
            new["last_site"] = st.get("last_site", "")
        print("state-ը զրոյացվեց (նոր տարբերակ՝", STATE_VER, "), հերթը մաքրվեց")
        return new
    for k, v in fresh_state().items():
        st.setdefault(k, v)
    return st

def save(st):
    if DRY:
        return
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATE)

def mark_seen(st, jid):
    st["seen"][jid] = 1
    st["seen_at"][jid] = time.time()

def prune(st):
    now = time.time()
    old = [k for k, ts in st["seen_at"].items() if now - ts > SEEN_DAYS * 86400]
    for k in old:
        st["seen"].pop(k, None)
        st["seen_at"].pop(k, None)
    for name in ("published", "fps"):
        dead = [k for k, ts in st[name].items()
                if isinstance(ts, (int, float)) and now - ts > KEEP_DAYS * 86400]
        for k in dead:
            st[name].pop(k, None)
    if old:
        print("seen մաքրված՝", len(old))


# ---------------------------------------------------------------- ցանկեր

def listing(sess, st, have):
    """job.am. վերջին 30 օրվա հայտարարությունները, ամենահինից դեպի նորը"""
    h = get(sess, SITEMAP)
    if not h:
        return []
    edge = time.strftime("%Y-%m-%d",
                         time.gmtime(time.time() + TZ_OFFSET * 3600 - DAYS * 86400))
    rows, dup = [], set()
    for m in SITE_RE.finditer(h):
        url, mod = m.group(1), m.group(2)
        if mod < edge:
            continue
        path = url.replace(BASE, "")
        if path in dup:
            continue
        dup.add(path)
        jid = path.rstrip("/").split("-")[-1]
        if jid in st["seen"] or jid in st["published"] or jid in have:
            continue
        rows.append((mod, int(jid) if jid.isdigit() else 0, path))
    rows.sort()
    print("sitemap՝ ստուգելու նոր", len(rows), "(ընդհանուր 30 օրվա մեջ՝", len(dup), ")")
    return [r[2] for r in rows]

def jf_listing(sess, st, have):
    """jobfinder. ցանկը էջ առ էջ, վերադարձնում է ամենահինից դեպի նորը"""
    ids = []
    for page in range(1, JF_PAGES + 1):
        url = BASE2 + "/hy/jobs" if page == 1 else BASE2 + "/jobs?page=%d" % page
        h = get(sess, url)
        if not h:
            print("  jobfinder էջ", page, "չբացվեց")
            break
        page_ids = []
        for x in JF_LINK.findall(h):
            if x not in page_ids and x not in ids:
                page_ids.append(x)
        fresh = [x for x in page_ids
                 if x not in st["seen"] and x not in st["published"] and x not in have]
        print("  jf էջ", page, "->", len(page_ids), "| նոր՝", len(fresh))
        if not page_ids:
            print("  jf՝ էջը դատարկ է կամ կրկնում է նախորդը, կանգ")
            break
        ids.extend(fresh)
        if not fresh and page >= JF_MIN_PAGES:
            break
        time.sleep(PAUSE)
    ids.reverse()
    print("jf՝ ստուգելու նոր", len(ids))
    return ids

def ensure_list(sess, st, site, have):
    key = {"am": "jam_list", "jf": "jf_list", "st": "st_list"}[site]
    if not st[key]:
        fn = {"am": listing, "jf": jf_listing, "st": staff_listing}[site]
        st[key] = fn(sess, st, have)
    return st[key]


# ---------------------------------------------------------------- հավաքում

def norm_key(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()

def title_key(title):
    words = re.findall(r"[^\W\d_]+", (title or "").lower())
    return words[0] if words and len(words[0]) >= 4 else ""

def ind_key(ind):
    first = re.split(r"[,;/]", ind or "")[0].strip().lower()
    return "բանկ" if "բանկ" in first else first

def item_info(it):
    """(ընկերություն, ոլորտ, վերնագրի առաջին բառ)։ Նոր հայտարարություններում պահված է,
    հներում վերցվում է տեքստից"""
    if "co" in it:
        return it["co"], it["ind"], it["tk"]
    lines = [re.sub(r"<[^>]+>", "", x) for x in it.get("text", "").split("\n")]
    title = lines[0] if lines else ""
    co = lines[1] if len(lines) > 1 and lines[1] and not lines[1].startswith("•") else ""
    ind = ""
    for x in lines:
        if x.startswith("• Ոլորտ՝"):
            ind = x.split("՝", 1)[1].strip()
    return norm_key(co), ind_key(ind), title_key(title)

def accept(st, d, jid, site, qfp, need_body=False):
    bad = ""
    if not d["title"]:
        bad = "վերնագիր չկա"
    elif not d["hy"]:
        bad = "ոչ հայերեն"
    elif not d["phones"]:
        bad = "համար չկա"
    elif expired(d["deadline"]):
        bad = "ժամկետը լրացել է"
    elif need_body and not d["sections"]:
        bad = "բովանդակություն չկա"
    if bad:
        mark_seen(st, jid)
        bump("%s՝ %s" % (site, bad))
        return None
    text = make_caption(d)
    fp = fp_of(text)
    co = norm_key(d["company"])
    # Նույն աշխատանքը տարբեր կայքերում՝ նույն վերնագիր + ընկերություն + վայր
    # (տարբեր վայրերի մասնաճյուղերը տարբեր հայտարարություններ են և չեն մերժվում)
    tc = ("tc:%s|%s|%s" % (norm_key(d["title"]), co, norm_key(d["place"]))) if (co and d["place"]) else ""
    if st["fps"].get(fp) or fp in qfp or (tc and (st["fps"].get(tc) or tc in qfp)):
        mark_seen(st, jid)
        bump("%s՝ կրկնություն" % site)
        return None
    bump("%s՝ ընդունվեց" % site)
    return {"id": jid, "site": site, "text": text, "fp": fp, "tc": tc,
            "co": co, "ind": ind_key(d["ind"]), "tk": title_key(d["title"])}

def check_am(sess, st, path, qfp):
    jid = path.rstrip("/").split("-")[-1]
    if jid in st["seen"] or jid in st["published"]:
        return None
    h = get(sess, BASE + path)
    if not h:
        bump("am՝ չբացվեց")
        return None
    try:
        d = parse_am(h, path)
    except Exception as e:
        print("  am parse սխալ", jid, type(e).__name__)
        mark_seen(st, jid)
        bump("am՝ parse սխալ")
        return None
    item = accept(st, d, jid, "am", qfp)
    time.sleep(PAUSE)
    return item

def check_jf(sess, st, pid, qfp):
    if pid in st["seen"] or pid in st["published"]:
        return None
    h = get(sess, BASE2 + "/jobs/x/" + pid)
    if not h:
        bump("jf՝ չբացվեց")
        return None
    try:
        d = parse_jf(h, pid)
    except Exception as e:
        print("  jf parse սխալ", pid, type(e).__name__)
        mark_seen(st, pid)
        bump("jf՝ parse սխալ")
        return None
    item = accept(st, d, pid, "jf", qfp)
    time.sleep(PAUSE)
    return item

def check_st(sess, st, sid, qfp):
    if sid in st["seen"] or sid in st["published"]:
        return None
    h = get(sess, BASE3 + STAFF_LANG + "/jobs/" + sid)
    if not h:
        bump("st՝ չբացվեց")
        return None
    try:
        d = parse_staff(h, sid)
    except Exception as e:
        print("  staff parse սխալ", sid, type(e).__name__)
        mark_seen(st, sid)
        bump("st՝ parse սխալ")
        return None
    item = accept(st, d, sid, "st", qfp, need_body=True)
    time.sleep(PAUSE)
    return item

def next_item(sess, st, site, have, qfp, t0, budget):
    """Վերադարձնում է (հայտարարություն կամ None, այս կայքը սպառվել է՞)"""
    check = {"am": check_am, "jf": check_jf, "st": check_st}[site]
    while True:
        if time.time() - t0 >= budget:
            return None, False
        if SITE_HOST[site] in BLOCKED:
            return None, True               # այս գործարկման ընթացքում կայքը արգելափակված է
        lst = ensure_list(sess, st, site, have)
        if not lst:
            return None, True
        ident = lst.pop(0)
        item = check(sess, st, ident, qfp)
        if item:
            return item, False

def add_to_queue(st, item, have, qfp):
    q = st["queue"]
    while len(q) >= QUEUE_MAX:
        old = q.pop(0)                      # ամենահինը՝ հերթի սկզբինը
        have.discard(old["id"])
        qfp.discard(old.get("fp"))
        qfp.discard(old.get("tc"))
        mark_seen(st, old["id"])
        bump("հերթը լիքն է՝ հեռացվեց ամենահինը")
        print("  հերթը լիքն է, հեռացվեց ամենահինը՝", old["id"], old["site"])
    q.append(item)                          # նորը՝ պոչ
    have.add(item["id"])
    qfp.add(item["fp"])
    if item.get("tc"):
        qfp.add(item["tc"])

def collect(sess, st, budget, max_new=None):
    t0 = time.time()
    have = {it["id"] for it in st["queue"]}
    qfp = {it.get("fp") for it in st["queue"]} | {it.get("tc") for it in st["queue"] if it.get("tc")}
    exhausted, added = set(), 0
    turn = st.get("turn", SITES[0])
    if turn not in SITES:
        turn = SITES[0]
    while time.time() - t0 < budget:
        if len(exhausted) == len(SITES):
            break
        if max_new and added >= max_new:
            break
        site = turn
        turn = SITES[(SITES.index(site) + 1) % len(SITES)]
        if site in exhausted:
            continue
        item, done = next_item(sess, st, site, have, qfp, t0, budget)
        if done:
            exhausted.add(site)
        if item:
            add_to_queue(st, item, have, qfp)
            added += 1
            st["turn"] = turn               # հաջորդը՝ հաջորդ կայքից
            save(st)
    save(st)
    counts = " | ".join("%s՝ %d" % (SITE_NAME[x], sum(1 for it in st["queue"] if it["site"] == x))
                        for x in SITES)
    left = " ".join("%s %d" % (x, len(st[{"am": "jam_list", "jf": "jf_list", "st": "st_list"}[x]]))
                    for x in SITES)
    print("հերթագրված՝", added, "| հերթ:", len(st["queue"]), "|", counts,
          "| մնացել է ստուգելու՝", left)


# ---------------------------------------------------------------- հրապարակում

def send(sess, text):
    """Վերադարձնում է (ok, status, description)"""
    try:
        r = sess.post("https://api.telegram.org/bot%s/sendMessage" % TOKEN,
                      data={"chat_id": CHANNEL, "text": text, "parse_mode": "HTML",
                            "disable_web_page_preview": "true"}, timeout=40)
        if r.ok:
            print("telegram՝ ok")
            return True, 200, ""
        try:
            desc = r.json().get("description", "")
        except Exception:
            desc = r.text[:200]
        print("telegram սխալ՝", r.status_code, desc[:300])
        return False, r.status_code, desc
    except Exception as e:
        print("telegram սխալ (ցանց)", type(e).__name__)
        return False, None, type(e).__name__

def conflict(info, recent):
    """Նման է արդյո՞ք հայտարարությունը վերջերս հրապարակվածներին"""
    co, ind, tk = info
    if co and any(r.get("co") == co for r in recent[-AVOID_COMPANY:]):
        return True
    last = recent[-MAX_SAME_IND:]
    if ind and len(last) == MAX_SAME_IND and all(r.get("ind") == ind for r in last):
        return True
    if tk and any(r.get("tk") == tk for r in recent[-AVOID_TITLE:]):
        return True
    return False

def pick(st):
    """Կայքերը հերթով՝ job.am → jobfinder → staff.am → job.am ... Կայքի ներսում վերցվում է հերթի
    առաջին այն հայտարարությունը, որը նման չէ վերջերս հրապարակվածներին (նույն ընկերություն,
    նույն ոլորտից երեք իրար հետևից, նույն վերնագիր)։ Եթե բոլորը նման են, վերջին հրապարակումից
    HOLD_MINUTES րոպե սպասում է (None), հետո վերցվում է սովորականը։"""
    q = st["queue"]
    last = st.get("last_site")
    recent = st.get("recent", [])
    start = (SITES.index(last) + 1) if last in SITES else 0
    order = [SITES[(start + k) % len(SITES)] for k in range(len(SITES))]
    for site in order:
        for i, it in enumerate(q):
            if it.get("site") == site and not conflict(item_info(it), recent):
                return i
    # Բոլորը նման են վերջերս հրապարակվածներին
    lp = (st.get("last_pub") or {}).get("t", 0)
    if q and time.time() - lp < HOLD_MINUTES * 60:
        return None                         # սպասում է, որ նմանատիպերը իրար հետևից չգան
    for site in order:
        for i, it in enumerate(q):
            if it.get("site") == site:
                return i
    return 0

def publish(sess, st):
    fails = 0
    while st["queue"] and fails < MAX_FAILS:
        idx = pick(st)
        if idx is None:
            bump("սպասում՝ նման է վերջերս հրապարակվածին")
            print("  հերթի բոլոր հայտարարությունները նման են վերջերս հրապարակվածներին, սպասում է (%d րոպե)" % HOLD_MINUTES)
            return False
        item = st["queue"].pop(idx)
        ok, status, desc = send(sess, item["text"])
        if ok:
            now = time.time()
            st["published"][item["id"]] = now
            st["fps"][item.get("fp") or fp_of(item["text"])] = now
            if item.get("tc"):
                st["fps"][item["tc"]] = now
            co, ind, tk = item_info(item)
            st["recent"] = (st.get("recent", []) + [{"co": co, "ind": ind, "tk": tk}])[-RECENT_KEEP:]
            st["last_site"] = item["site"]
            st["last_pub"] = {"t": now, "id": item["id"], "site": item["site"]}
            bump("հրապարակված")
            save(st)
            print("հրապարակված՝", item["id"], item["site"])
            return True
        if status == 400 and any(k in desc.lower() for k in ITEM_ERRORS):
            # խնդիրը հենց այս գրառման մեջ է. հայտարարությունը հեռացվում է, նոր փորձ չկա
            mark_seen(st, item["id"])
            bump("telegram սխալ՝ գրառման մեջ (հեռացվեց)")
            fails += 1
            save(st)
            print("  գրառման մեջ սխալ, հեռացվեց հերթից՝", item["id"], item["site"])
            continue
        # ընդհանուր սխալ (token, իրավունք, չաթ, սահմանափակում, ցանց). հայտարարությունը մնում է հերթում
        st["queue"].insert(idx, item)
        bump("telegram սխալ՝ %s" % (status or "ցանց"))
        save(st)
        print("  ՈՒՇԱԴՐՈՒԹՅՈՒՆ՝ Telegram-ը չընդունեց (%s), հայտարարությունները մնում են հերթում" % (status or "ցանց"))
        return False
    if not st["queue"]:
        print("ուշադրություն՝ հերթը դատարկ է, ոչինչ չհրապարակվեց")
    return False

def print_stats():
    if STATS:
        print("հաշվարկ.")
        for k in sorted(STATS):
            print("   ", k, "=", STATS[k])

def flush_stats(st):
    """Այս վազքի թվերը ավելացվում են օրվա ընդհանուր թվերին (պահվում է 5 օր)"""
    daily = st.setdefault("daily", {})
    cur = daily.setdefault(time.strftime("%Y-%m-%d", local_now()), {})
    for k, v in STATS.items():
        cur[k] = cur.get(k, 0) + v
    for old in sorted(daily)[:-5]:
        daily.pop(old, None)

def print_daily(st):
    daily = st.get("daily", {})
    print("ամփոփում (օրը՝ ըստ Երևանի ժամի).")
    for day in sorted(daily, reverse=True)[:2]:
        items = sorted(daily[day].items())
        print("   ", day, "|", ", ".join("%s=%d" % (k, v) for k, v in items) if items else "դատարկ")
    lp = st.get("last_pub") or {}
    if lp.get("t"):
        when = time.strftime("%d.%m %H:%M", time.gmtime(lp["t"] + TZ_OFFSET * 3600))
        print("վերջին հրապարակումը՝", when, "(%.1f ժամ առաջ)" % ((time.time() - lp["t"]) / 3600.0),
              lp.get("site", ""), lp.get("id", ""))
    else:
        print("վերջին հրապարակումը՝ դեռ չկա")


# ---------------------------------------------------------------- main

def main():
    global DRY
    mode = sys.argv[1].strip().lower() if len(sys.argv) > 1 else ""
    st = load()
    prune(st)
    sess = requests.Session()

    if mode == "test":
        DRY = True                          # ոչինչ չի պահպանվում և չի հրապարակվում
        st["queue"] = []
        collect(sess, st, 120, max_new=4)
        for it in st["queue"]:
            print("-" * 40)
            print("աղբյուր՝", it["site"], "| id՝", it["id"])
            print(it["text"])
        print_stats()
        return

    had_queue = bool(st["queue"])
    if publish_window():
        publish(sess, st)
    else:
        print("գիշերային ժամ, չի հրապարակվում, միայն հավաքում է")

    collect(sess, st, COLLECT_SECONDS)

    # Եթե հերթը դատարկ էր, իսկ հավաքելիս նոր հայտարարություն եկավ, հրապարակվում է անմիջապես
    if publish_window() and not had_queue and st["queue"]:
        publish(sess, st)
    print_stats()
    flush_stats(st)
    save(st)
    print_daily(st)
    print("վերջ. հերթում՝", len(st["queue"]))

if __name__ == "__main__":
    main()
