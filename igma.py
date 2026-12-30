# -*- coding: utf-8 -*-
"""
igma.am -> Telegram («Բարախոլկա Երևան»).

 - միայն վաճառքի բաժիններ
 - էջը կարդացվում է UTF-8-ով, ուստի հայերենը չի վերածվում աղբի
 - «նմանատիպ հայտարարություններ» բլոկը կտրվում է
 - կետերով միայն կայքի աղյուսակն է
 - վաճառողի թարմացրած հայտարարությունը նորից մտնում է հերթի պոչը
 - առանց նկարի հայտարարությունը չի հրապարակվում
 - հերթը հինից նորն է (գլխին՝ հինը, պոչում՝ նորը)
 - վերջին 60 օրից հին հայտարարությունները չեն հրապարակվում
 - հեռախոս կա՝ առանց «Связаться» կոճակի, չկա՝ կոճակով
 - կրկնօրինակները զտվում են (վերնագիր + գին + ամսաթիվ)
"""
import os
import re
import json
import time

import requests

from fetcher import translate, script, has_cyr, is_translit_hy, led_add

try:
    from fetcher import to_md
except ImportError:
    def to_md(html, url=""):
        return html

TOKEN    = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID  = os.environ.get("TELEGRAM_CHAT_ID", "")
JINA_KEY = os.environ.get("JINA_KEY", "")

SITE        = "igma"
STATE       = "state-igma.json"
QUEUE_MAX   = 8000
FRESH_DAYS  = 60
MAX_SECONDS = 300
MAX_OPEN    = 40
MAX_POSTS   = 1
SEND_TRIES  = 2
WATCH_K     = 20
PAGES       = 60
TOP_PAGES   = 2
MAXP        = 9 * 1024 * 1024
EXCLUDE_V   = 6
RESET_V     = "reset_v6"

BASE        = "https://igma.am"
GROUP_BOOST = "https://t.me/boost/erevan03_baraxolka"

HOLD = [False]

HDRS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,hy;q=0.8,en;q=0.7",
}

BLOCKED = ("just a moment", "performing security verification", "checking your browser",
           "enable javascript", "cf-browser-verification", "attention required",
           "access denied", "ddos-guard", "security check")

PROXIES = (
    "https://api.allorigins.win/raw",
    "https://api.codetabs.com/v1/proxy",
)

CANDIDATES = ("cat-200", "cat-400", "cat-500", "cat-600", "cat-700", "cat-800",
              "cat-900", "cat-1000", "cat-2000", "cat-3000", "cat-4000",
              "cat-5000", "cat-6000", "cat-7000", "cat-8000", "cat-9000")

EXCLUDE = ("անշարժ", "աշխատանք", "ծառայ", "տրանսպորտ", "ավտոմեք", "վարձ",
           "недвижим", "транспорт", "автомобил", "работа", "услуг",
           "аренд", "прокат")

NOT_FOUND = ("не смогли найти то, что вы искали", "страница не найдена",
             "page not found", "էջը չի գտնվել")

SIM = ("Նմանատիպ", "Похожие", "Similar", "Այլ հայտարարություն", "Igma.am app")

DESC_HEAD = ("## Նկարագրություն", "## Описание")

CARD_RE  = re.compile(r"\[!\[[^\]]*\]\(([^)]+)\)\]\((https://igma\.am/(?:[a-z]{2}/)?ads/(\d+))\)")
PRICE_RE = re.compile(r"([\d][^\d\s]{0,3}|\d[\d\s,]*)\s*(֏|֏|€|₽|\$|USD|AMD|доллар)")
IMG_RE   = re.compile(r"!\[[^\]]*\]\((https?://[^)]+)\)")

BAD = ("http", "www.", "igma.am", "размещено", "обновлено", "информация",
       "image", "аватар", "ավատար", "logo", "url", "статус", "категория",
       "տեղադրված", "թարմացվ", "цена")

def decode(r):
    try:
        return r.content.decode("utf-8")
    except UnicodeDecodeError:
        return r.content.decode(r.apparent_encoding or "cp1251", errors="replace")

def scrub(text):
    t = " ".join((text or "").split())
    t = re.sub(r"\s*([,.;:!?])\s*", r"\1 ", t)
    t = re.sub(r"^[\s,.;:!?\-]+", "", t)
    return t.strip(" ,.;:!?-\"")

def clean(text):
    t = (text or "").replace("`", " ").replace("**", " ")
    t = t.replace("[", " ").replace("]", " ")
    for sep in ("](", "] ("):
        guard = 0
        while sep in t and guard < 50:
            guard += 1
            i = t.index(sep)
            j = t.find(")", i)
            if j == -1:
                t = t[:i]
                break
            t = t[:i] + " " + t[j + 1:]
    t = " ".join(w for w in t.split() if not w.lower().startswith(("http", "www.")))
    t = t.replace("igma.am", " ").replace("— Igma", " ").replace("- Igma", " ")
    return scrub(t)

def junk(text):
    low = (text or "").lower()
    return any(b in low for b in BAD)

def cut_similar(md):
    for s in SIM:
        cut = md.find(s)
        if cut > 0:
            md = md[:cut]
    return md

def stamp_of(s):
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})(?:\D{0,3}(\d{2}):(\d{2}))?", s or "")
    if not m:
        return (0, 0, 0, 0, 0)
    return (int(m.group(3)), int(m.group(2)), int(m.group(1)),
            int(m.group(4) or 0), int(m.group(5) or 0))

def cutoff():
    t = time.gmtime(time.time() + 4 * 3600 - FRESH_DAYS * 24 * 3600)
    return (t.tm_year, t.tm_mon, t.tm_mday)

def too_old(stamp):
    s = stamp_of(stamp)
    return s[0] != 0 and s[:3] < cutoff()

def money(price):
    m = re.match(r"([\d\s.,]+)\s*(֏|\$|€)?", scrub(price))
    if not m:
        return ""
    digits = "".join(ch for ch in m.group(1) if ch.isdigit())
    if not digits:
        return ""
    return ("{:,}".format(int(digits)).replace(",", " ") + " " + (m.group(2) or "")).strip()

def today_str():
    return time.strftime("%d.%m.%Y", time.gmtime(time.time() + 4 * 3600))

def good(text):
    if not text or len(text) < 1500:
        return False
    low = text.lower()
    return not any(b in low for b in BLOCKED)

def via_proxy(url):
    for p in PROXIES:
        try:
            r = requests.get(p, params={"url": url}, headers=HDRS, timeout=20)
            if r.status_code == 200:
                t = to_md(decode(r), url)
                if t and len(t) > 1500:
                    return t
        except Exception:
            pass
    return ""

def fetch(sess, url):
    try:
        r = sess.get(url, headers=HDRS, timeout=15)
        if r.status_code == 200:
            html = decode(r)
            if good(html):
                return to_md(html, url)
    except Exception:
        pass
    h = dict(HDRS)
    h["x-engine"] = "browser"
    if JINA_KEY:
        h["Authorization"] = "Bearer " + JINA_KEY
    try:
        r = sess.get("https://r.jina.ai/" + url, headers=h, timeout=25)
        if r.status_code == 200:
            t = decode(r)
            if good(t):
                return t
    except Exception:
        pass
    t = via_proxy(url)
    if t:
        return t
    print("  չկարդացվեց:", url)
    return ""

def site_up(sess):
    return bool(fetch(sess, BASE + "/listings"))

def img_ok(r):
    b = r.content or b""
    if r.status_code != 200 or len(b) < 800:
        return False
    return b.lstrip()[:1] != b"<"

def photo_bytes(sess, url, ref):
    h = dict(HDRS)
    h["Referer"] = ref or BASE + "/"
    h["Accept"] = "image/avif,image/webp,image/jpeg,image/*,*/*;q=0.8"
    try:
        r = sess.get(url, headers=h, timeout=25)
        if img_ok(r) and len(r.content) <= MAXP:
            return r.content
    except Exception:
        pass
    bare = url.split("://", 1)[-1]
    for p in ("https://images.weserv.nl/?url=" + bare,
              "https://wsrv.nl/?url=" + bare):
        try:
            r = sess.get(p, headers=h, timeout=25)
            if img_ok(r) and len(r.content) <= MAXP:
                return r.content
        except Exception:
            pass
    print("  նկարը չներբեռնվեց:", url)
    return None

def cats(sess, st):
    if st.get("cats") and st.get("exclude_v") == EXCLUDE_V:
        return st["cats"]
    found = []
    for cat in CANDIDATES:
        md = fetch(sess, "%s/listings?category=%s" % (BASE, cat))
        if not md:
            continue
        m = re.search(r"^#\s*Igma\.am\s*[—–-]\s*(.+)$", md, re.M)
        name = scrub(m.group(1)) if m else ""
        if not name or any(x in name.lower() for x in EXCLUDE):
            print("  %s՝ «%s» — բաց թողնված" % (cat, name))
            continue
        found.append(cat)
        print("  %s՝ «%s»" % (cat, name))
        time.sleep(0.5)
    if not found:
        found = ["cat-400", "cat-500", "cat-600"]
    st["cats"] = found
    st["exclude_v"] = EXCLUDE_V
    save(st)
    return found

def list_url(cat, page):
    url = "%s/listings?category=%s" % (BASE, cat)
    if page > 1:
        url += "&page=%d" % page
    return url

def scan_cat(sess, cat, page, last, deadline, found, edge):
    """Անցնում է բաժնի էջերով (նորից դեպի հին)։
    Վերադարձնում է (հաջորդ էջը, վիճակ)՝ 'done' | 'time' | 'fail'.
    edge=True՝ ամեն էջի վերջին հայտարարությունը բացում է և եթե 60 օրից հին է՝ կանգ է առնում։"""
    while page <= last:
        if time.time() > deadline:
            return page, "time"
        md = fetch(sess, list_url(cat, page))
        if not md:
            return page, "fail"
        md = cut_similar(md)
        batch = []
        for m in CARD_RE.finditer(md):
            path = "/ads/" + m.group(3)
            if path in found:
                continue
            tail = md[m.end():m.end() + 400]
            pm = PRICE_RE.search(tail)
            price = (" ".join(pm.group(1).split()) + " " + pm.group(2)) if pm else ""
            found[path] = {"id": m.group(3), "path": path,
                           "price": price, "photo": m.group(1) or "",
                           "cat": cat, "date": ""}
            batch.append(path)
        print("[%s] էջ %d: նոր %d" % (cat, page, len(batch)))
        if not batch:
            return page, "done"
        if edge:
            d = None
            try:
                d = item_data(sess, batch[-1])
            except Exception:
                d = None
            if d and too_old(d.get("stamp") or ""):
                print("  [%s] 60 օրվա սահմանը հասավ" % cat)
                return page + 1, "done"
        page += 1
        time.sleep(0.4)
    return page, "done"

def get_items(sess, st, deadline):
    """-> ({բաժին: [հայտարարություններ նորից հին]}, 'crawl' | 'top')"""
    crawl = st.setdefault("crawl", {"done": False, "pos": {}, "fail": {}})
    crawl.setdefault("pos", {})
    crawl.setdefault("fail", {})
    cl = cats(sess, st)
    by_cat = {}

    if not crawl.get("done"):
        for cat in cl:
            pos = crawl["pos"].get(cat, 1)
            if pos == 0:
                continue
            found = {}
            nxt, state = scan_cat(sess, cat, pos, PAGES, deadline, found, True)
            if state == "done":
                crawl["pos"][cat] = 0
                crawl["fail"][cat] = 0
            elif state == "fail":
                if not site_up(sess):
                    print("  կայքը չի բացվում, հավաքումը կշարունակվի հաջորդ անգամ")
                    by_cat[cat] = list(found.values())
                    break
                crawl["fail"][cat] = crawl["fail"].get(cat, 0) + 1
                crawl["pos"][cat] = 0 if crawl["fail"][cat] >= 3 else nxt
            else:
                crawl["pos"][cat] = nxt
                crawl["fail"][cat] = 0
            by_cat[cat] = list(found.values())
            if state == "time":
                break
        if all(crawl["pos"].get(c, 1) == 0 for c in cl):
            crawl["done"] = True
            print("60 օրվա հավաքումը ավարտվեց")
        return by_cat, "crawl"

    for cat in cl:
        if time.time() > deadline:
            break
        found = {}
        scan_cat(sess, cat, 1, TOP_PAGES, deadline, found, False)
        by_cat[cat] = list(found.values())
    return by_cat, "top"

def norm_phone(digits):
    """Վերադարձնում է միայն ամբողջական հայկական համար, թերին՝ դատարկ։"""
    if len(digits) == 11 and digits.startswith("374") and digits[3] != "0":
        return "+" + digits
    if len(digits) == 9 and digits.startswith("0"):
        return "+374" + digits[1:]
    if len(digits) == 8 and digits[0] != "0":
        return "+374" + digits
    return ""

def find_phone(md):
    for line in md.split("\n"):
        if "եռախոս" in line or "телефон" in line.lower():
            tail = re.split(r"եռախոս\S*|телефон\S*", line, maxsplit=1, flags=re.I)[-1]
            if re.search(r"[xх*\u2022#_]", tail, re.I):
                continue
            ph = norm_phone(re.sub(r"\D", "", tail))
            if ph:
                return ph
    return ""

def get_specs(md):
    cut = len(md)
    for h in DESC_HEAD:
        i = md.find(h)
        if i > 0:
            cut = min(cut, i)
    head = md[:cut]

    blocks, cur = [], None
    for raw in head.split("\n"):
        if raw.startswith("###"):
            cur = []
            blocks.append(cur)
            continue
        if raw.startswith("##"):
            cur = None
            continue
        if cur is None:
            continue
        s = clean(raw)
        if s:
            cur.append(s)

    specs = []
    for block in blocks:
        i = 0
        while i + 1 < len(block):
            k, v = block[i], block[i + 1]
            i += 2
            if not k or not v:
                continue
            if len(k) > 40 or len(v) > 90:
                continue
            if junk(k) or junk(v):
                continue
            if (k, v) in specs:
                continue
            specs.append((k, v))
            if len(specs) >= 5:
                return specs
    return specs

def desc_lines(md):
    m = re.search(r"##\s*(?:Նկարագրություն|Описание)\s*\n+(.+?)"
                  r"(?:\n\s*Տեղադրված|\n\s*Տեղադրվել|\n\s*Թարմացվել|\n\s*##|\Z)",
                  md, re.S)
    if not m:
        return []
    raw = [clean(x) for x in m.group(1).split("\n")]
    raw = [x for x in raw if x and not junk(x)]

    out = []
    for x in raw:
        if out and (out[-1].endswith((":", "՝")) or
                    (len(out[-1]) <= 22 and x[:1].islower())):
            out[-1] = out[-1] + " " + x
        else:
            out.append(x)
    return out

def item_data(sess, path):
    md = fetch(sess, BASE + path)
    if not md:
        return None

    if any(x in md.lower() for x in NOT_FOUND):
        print("  ջնջված է (էջը չի գտնվել):", path)
        return {"gone": True}

    md = cut_similar(md)

    title = ""
    m = re.search(r"^#\s+(.+)$", md, re.M)
    if m:
        title = clean(m.group(1))[:90]
    if not title or junk(title):
        m = re.search(r"Title\W{0,3}\s*(.+)", md)
        if m:
            title = clean(m.group(1).split("—")[0])[:90]

    price = ""
    mp = PRICE_RE.search(md)
    if mp:
        num = " ".join(mp.group(1).split())
        if re.search(r"[1-9]", num):
            price = num + " " + mp.group(2)

    place = ""
    m = re.search(r"^#\s.+?\n+\s*([^\n#|]{2,30})\n\s*—\s*([^\n#|]{2,30})\s*$", md, re.M)
    if m:
        place = (clean(m.group(1)) + " — " + clean(m.group(2)))[:60]
    if not place:
        m = re.search(r"^#\s.+?\n+\s*([^\n#|]{2,20})\s*$", md, re.M)
        if m:
            cand = clean(m.group(1))
            if cand and not junk(cand) and cand.lower() != title.lower()[:20]:
                place = cand[:30]
    if place and (len(place) < 3 or re.fullmatch(r"[\W\d_]+", place)):
        place = ""

    posted = ""
    mpo = re.search(r"Տեղադրվ(?:ած|ել) է\D{0,3}(\d{2}\.\d{2}\.\d{4})(?:\D{0,3}(\d{2}:\d{2}))?", md)
    if mpo:
        posted = mpo.group(1) + (" " + mpo.group(2) if mpo.group(2) else "")
    if not posted:
        mpo = re.search(r"Размещено\D{0,3}(\d{2}\.\d{2}\.\d{4})(?:\D{0,3}(\d{2}:\d{2}))?", md)
        if mpo:
            posted = mpo.group(1) + (" " + mpo.group(2) if mpo.group(2) else "")

    updated = ""
    mu = re.search(r"Թարմացվել է\D{0,3}(\d{2}\.\d{2}\.\d{4})(?:\D{0,3}(\d{2}:\d{2}))?", md)
    if mu:
        updated = mu.group(1) + (" " + mu.group(2) if mu.group(2) else "")
    if not updated:
        mu = re.search(r"Обновлено\D{0,3}(\d{2}\.\d{2}\.\d{4})(?:\D{0,3}(\d{2}:\d{2}))?", md)
        if mu:
            updated = mu.group(1) + (" " + mu.group(2) if mu.group(2) else "")

    stamp = updated or posted

    lines = desc_lines(md)
    if not lines:
        best = ""
        for line in md.split("\n"):
            s = clean(line)
            if len(s) > len(best) and not junk(s) and s != title and not line.startswith("#"):
                best = s
        if len(best) > 20:
            lines = [best]

    specs = get_specs(md)

    photos = []
    names = set()
    for mi in IMG_RE.finditer(md):
        u = mi.group(1)
        low = u.lower()
        if "logo" in low or "promo" in low or "avatar" in low:
            continue
        name = u.rsplit("/", 1)[-1].split("?")[0]
        if name in names:
            continue
        if "r2.dev" in u or "/storage/" in u:
            names.add(name)
            photos.append(u)

    print("  %s: фото %d, «%s», «%s», տեղ «%s», բնութ. %d, տող %d"
          % (path, len(photos), title[:35], price, place[:25], len(specs), len(lines)))

    return {"title": title, "price": price, "desc": "\n".join(lines),
            "place": place, "phone": find_phone(md), "photos": photos[:10],
            "specs": specs, "posted": posted, "updated": updated,
            "stamp": stamp, "date": updated[:10] or posted[:10],
            "url": BASE + path}

def headline(sess, d):
    src = clean(d.get("title") or "")
    t = clean(translate(sess, src)) if src else ""
    if src and (is_translit_hy(src) or is_translit_hy(t)):
        return ""
    if t and not re.search(r"(?:ться|тись)$", t.lower()) and (has_cyr(t) or script(t) == "lat"):
        return " ".join(t.split())[:90]
    alt = clean(translate(sess, (d.get("desc") or "")[:300]))
    if has_cyr(alt) and len(alt.split()) >= 3:
        return " ".join(re.split(r"[.!?]\s", alt)[0].split())[:90]
    if t and (has_cyr(t) or script(t) == "lat"):
        return " ".join(t.split())[:90]
    return " ".join((t or alt).split())[:90]

def pairify(lines):
    """Կարճ տողերի շարքը (բանալի / արժեք) դարձնում է կետեր։ -> (տեքստ, կետեր)"""
    def short(x):
        return len(x) <= 45 and not x.endswith((".", "!", "?"))

    def has_digit(x):
        return bool(re.search(r"\d", x))

    text, bullets = [], []
    i, n = 0, len(lines)
    while i < n:
        j = i
        while j < n and short(lines[j]):
            j += 1
        run = lines[i:j]
        if len(run) >= 4:
            best = None
            for off in (0, 1):
                pairs = [(run[k], run[k + 1]) for k in range(off, len(run) - 1, 2)]
                lead = list(run[:off])
                while pairs and not has_digit(pairs[0][1]):
                    lead.extend(pairs.pop(0))
                score = sum(1 for _, v in pairs if has_digit(v))
                if best is None or score > best[0]:
                    best = (score, pairs, lead)
            score, pairs, lead = best
            if pairs and score * 2 >= len(pairs):
                keys = set(k.lower() for k, _ in pairs)
                text.extend(lead)
                for k, v in pairs:
                    if v.lower() in keys:
                        continue
                    bullets.append("\u2022 %s: %s" % (k.rstrip(" :-"), v))
                i = j
                continue
        text.append(lines[i])
        i += 1
    return text, bullets

def make_caption(sess, d):
    head = clean(headline(sess, d))[:90]
    if junk(head):
        head = ""

    meta = []
    if d.get("price"):
        p = money(d["price"])
        if p:
            meta.append("Цена: " + p)
    if d.get("place"):
        pl = clean(translate(sess, d["place"]))
        if pl and pl.lower() != head.lower():
            meta.append("Место: " + pl[:60])

    spec_lines = []
    for k, v in (d.get("specs") or [])[:5]:
        kk = clean(translate(sess, k))
        vv = clean(translate(sess, v))
        if kk and vv and not junk(kk) and not junk(vv):
            spec_lines.append("\u2022 " + (kk + ": " + vv)[:80])

    raw_lines = []
    for raw in (d.get("desc") or "").split("\n")[:30]:
        s = clean(raw)
        if not s or junk(s) or (head and s == head):
            continue
        if not has_cyr(s):
            s = clean(translate(sess, s))
        if not s or junk(s):
            continue
        raw_lines.append(s)

    text, bullets = pairify(raw_lines)
    spec_lines = (spec_lines + [b for b in bullets if not junk(b)])[:10]

    desc_out, total = [], 0
    for s in text:
        if len(desc_out) >= 8 or total + len(s) > 700:
            break
        desc_out.append(s)
        total += len(s)

    if not head and not desc_out and not spec_lines:
        return ""

    phone = ["Телефон: " + d["phone"]] if d.get("phone") else []
    blocks = [[head] if head else [], meta, spec_lines, desc_out, phone]

    def join():
        return "\n\n".join("\n".join(b) for b in blocks if b)

    out = join()
    while len(out) > 1024 and (desc_out or spec_lines):
        if desc_out:
            desc_out.pop()
        else:
            spec_lines.pop()
        out = join()
    return out[:1024]

def fp_key(d):
    t = " ".join([d.get("title") or "", d.get("price") or "",
                  d.get("date") or ""]).lower()
    h = 0
    for ch in " ".join(t.split()):
        h = (h * 131 + ord(ch)) % 1000000007
    return "fp%d" % h

def tg_post(sess, method, data, files=None, timeout=60):
    for attempt in range(SEND_TRIES):
        try:
            r = sess.post("https://api.telegram.org/bot%s/%s" % (TOKEN, method),
                          data=data, files=files, timeout=timeout)
            print("telegram %s: %s %s" % (method, r.status_code, r.text[:120]))
            if r.ok:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(3 * (attempt + 1))
                continue
            return None
        except Exception as e:
            print("telegram %s սխալ %s" % (method, type(e).__name__))
            time.sleep(3 * (attempt + 1))
    return None

def make_markup(d):
    rows = []
    if not d.get("phone"):
        rows.append([{"text": "Связаться", "url": d["url"]}])
    rows.append([{"text": "☺️Поддержать группу", "url": GROUP_BOOST}])
    return {"inline_keyboard": rows}

def send(sess, d, caption):
    if not (d.get("photos") or []):
        print("  նկար չկա, չհրապարակված՝", d.get("url"))
        return False

    blobs = []
    for u in (d.get("photos") or [])[:10]:
        b = photo_bytes(sess, u, d["url"])
        if b and len(b) <= MAXP:
            blobs.append(b)

    if not blobs:
        print("  նկարները չներբեռնվեցին, չհրապարակված՝", d.get("url"))
        return False

    markup = make_markup(d)

    if len(blobs) >= 2:
        files = {"p%d" % i: ("p%d.jpg" % i, b) for i, b in enumerate(blobs)}
        media = [{"type": "photo", "media": "attach://p0", "caption": caption}]
        for i in range(1, len(blobs)):
            media.append({"type": "photo", "media": "attach://p%d" % i})
        r = tg_post(sess, "sendMediaGroup",
                    {"chat_id": CHAT_ID, "media": json.dumps(media, ensure_ascii=False)},
                    files=files, timeout=120)
        if r is not None:
            mid = None
            try:
                res = r.json().get("result") or []
                if res:
                    mid = res[0]["message_id"]
            except Exception:
                pass
            text = "☺️ Поддержать группу" if d.get("phone") else "Связаться с продавцом"
            payload = {"chat_id": CHAT_ID, "text": text,
                       "reply_markup": json.dumps(markup)}
            if mid:
                payload["reply_parameters"] = json.dumps({"message_id": mid})
            tg_post(sess, "sendMessage", payload, timeout=30)
            return True
        print("  ալբոմը չանցավ, մեկ նկարով")

    r = tg_post(sess, "sendPhoto",
                {"chat_id": CHAT_ID, "caption": caption,
                 "reply_markup": json.dumps(markup)},
                files={"photo": ("p.jpg", blobs[0])}, timeout=120)
    return r is not None

def load():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception as e:
            print("state-igma.json չի կարդացվում:", e)
    return {"queue": [], "published": {}, "seen": {}, "fps": {},
            "watch": [], "watch_pos": 0}

def save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def norm_queue(st):
    q = []
    for e in st.get("queue", []):
        p = e.get("path") if isinstance(e, dict) else e
        p = str(p).split("]")[0].split(")")[0]
        mm = re.search(r"/ads/(\d+)", p)
        q.append({"id": mm.group(1) if mm else p, "path": p,
                  "price": e.get("price", "") if isinstance(e, dict) else "",
                  "photo": e.get("photo", "") if isinstance(e, dict) else "",
                  "cat": e.get("cat", "") if isinstance(e, dict) else "",
                  "date": e.get("date", "") if isinstance(e, dict) else ""})
    st["queue"] = q

def trim(st):
    while len(st["queue"]) > QUEUE_MAX:
        gone = st["queue"].pop(0)
        st["seen"][gone["path"]] = True
    if len(st["published"]) > 50000:
        st["published"] = {k: st["published"][k] for k in list(st["published"])[-20000:]}
    if len(st["seen"]) > 50000:
        for k in list(st["seen"])[:20000]:
            st["seen"].pop(k, None)
    if len(st["fps"]) > 20000:
        for k in list(st["fps"])[:12000]:
            st["fps"].pop(k, None)
    if len(st.get("watch") or []) > 5000:
        st["watch"] = st["watch"][-3000:]

def publish_one(sess, st, e, now):
    path = e["path"]
    iid = e.get("id") or ""

    d = None
    try:
        d = item_data(sess, path)
    except Exception as ex:
        print("ошибка разбора:", ex)

    if not d:
        if not site_up(sess):
            print("  կայքը չի բացվում, հայտարարությունը մնում է գլխին:", iid)
            return "hold"
        st["seen"][path] = True
        return "dropcard"

    if d.get("gone"):
        st["seen"][path] = True
        return "dropcard"

    prev = st["published"].get(path)
    stamp = d.get("stamp") or ""
    if prev and stamp_of(stamp) <= stamp_of(prev):
        return "skip"

    if too_old(stamp):
        st["seen"][path] = True
        print("  60 օրից հին է, բաց թողնված՝", path, stamp)
        return "drop"

    if not d.get("price") and e.get("price"):
        d["price"] = e["price"]
    if not d.get("photos") and e.get("photo"):
        d["photos"] = [e["photo"]]

    if not (d.get("photos") or []):
        st["seen"][path] = True
        print("  առանց նկարի, բաց թողնված՝", path)
        return "drop"

    cap = make_caption(sess, d)
    if not cap.strip():
        st["seen"][path] = True
        return "drop"

    k = fp_key(d)
    if st["fps"].get(k):
        st["seen"][path] = True
        print("  կրկնօրինակ է, բաց թողնված՝", path)
        return "skip"

    if send(sess, d, cap):
        st["published"][path] = stamp or today_str()
        st["fps"][k] = d.get("date") or today_str()
        if path not in st["watch"]:
            st["watch"].append(path)
        led_add(SITE, iid, now)
        print("опубликовано: %s (%s) фото %d" % (iid, path, len(d.get("photos") or [])))
        return "ok"
    return "fail"

def publish_phase(sess, st, now, limit=1):
    done, opened = 0, 0
    while st["queue"] and done < limit and opened < MAX_OPEN:
        e = st["queue"].pop(0)
        opened += 1
        res = publish_one(sess, st, e, now)
        if res == "ok":
            done += 1
            save(st)
        elif res in ("drop", "dropcard", "skip"):
            continue
        elif res == "fail":
            st["seen"][e["path"]] = True
            print("  ուղարկումը չստացվեց, հայտարարությունը հանվեց հերթից:", e["path"])
            break
        else:
            HOLD[0] = True
            st["queue"].insert(0, e)
            break
    save(st)
    return done

def recheck(sess, st, deadline):
    watch = st.get("watch") or []
    if not watch:
        return 0
    pos = int(st.get("watch_pos", 0)) % len(watch)
    picked = [watch[(pos + k) % len(watch)] for k in range(min(WATCH_K, len(watch)))]
    st["watch_pos"] = (pos + len(picked)) % len(watch)

    queued = set(x["path"] for x in st["queue"])
    added = 0
    for path in picked:
        if time.time() > deadline:
            break
        if path in queued:
            continue
        d = None
        try:
            d = item_data(sess, path)
        except Exception:
            d = None
        if not d or d.get("gone"):
            continue
        stamp = d.get("stamp") or ""
        prev = st["published"].get(path) or ""
        if stamp_of(stamp) > stamp_of(prev):
            st["queue"].append({"id": path.rsplit("/", 1)[-1], "path": path,
                                "date": (d.get("date") or ""),
                                "price": d.get("price", ""),
                                "photo": (d.get("photos") or [""])[0],
                                "cat": ""})
            queued.add(path)
            added += 1
            print("  թարմացվածը հերթում է:", path, stamp)
        time.sleep(0.3)
    print("թարմացումների ստուգում. նորերը՝ %d | հերթ: %d" % (added, len(st["queue"])))
    save(st)
    return added

def interleave(groups):
    out = []
    lists = [g for g in groups if g]
    while lists:
        nxt = []
        for g in lists:
            out.append(g.pop(0))
            if g:
                nxt.append(g)
        lists = nxt
    return out

def main():
    st = load()
    st.setdefault("queue", [])
    st.setdefault("published", {})
    st.setdefault("seen", {})
    st.setdefault("fps", {})
    st.setdefault("watch", [])
    st.setdefault("watch_pos", 0)
    norm_queue(st)

    if not st.get(RESET_V):
        st["queue"] = []
        st["seen"] = {}
        st["crawl"] = {"done": False, "pos": {}, "fail": {}}
        st[RESET_V] = True
        save(st)
        print("հերթը մաքրվեց, 60 օրվա հավաքումը սկսվում է")

    sess = requests.Session()
    now = time.time()
    deadline = now + MAX_SECONDS

    done = publish_phase(sess, st, now, MAX_POSTS)
    save(st)

    if HOLD[0]:
        print("կայքը չի բացվում, սկանավորումը բաց թողնվեց")
        return done

    by_cat, mode = get_items(sess, st, deadline)
    print("ռեժիմ:", mode, "| բաժիններ:", len(by_cat))

    in_queue = set(x["path"] for x in st["queue"])
    taken = set()
    groups = []
    for cat, lst in by_cat.items():
        g = []
        for it in reversed(lst):
            p = it["path"]
            if p in st["seen"] or p in st["published"] or p in in_queue or p in taken:
                continue
            taken.add(p)
            g.append(it)
        groups.append(g)
    fresh = interleave(groups)

    if fresh:
        if mode == "crawl":
            st["queue"] = fresh + st["queue"]
        else:
            st["queue"].extend(fresh)
        print("новых в очередь:", len(fresh))

    trim(st)
    save(st)

    if time.time() < deadline:
        recheck(sess, st, deadline)

    if done < MAX_POSTS and st["queue"]:
        done += publish_phase(sess, st, time.time(), MAX_POSTS - done)

    trim(st)
    save(st)
    print("готово, публикаций за запуск: %d | очередь: %d" % (done, len(st["queue"])))
    return done

if __name__ == "__main__":
    main()
