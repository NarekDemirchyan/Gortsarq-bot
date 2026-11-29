# -*- coding: utf-8 -*-
"""
arenda.py — Անշարժ գույք (gortsarq.am + estate.am → Telegram).
Վարձույթ + Վաճառք նույն խմբում, մեկ հերթով։

Մեկ գործարկում.
 1. Հերթից մեկ գրառում։ Հրապարակում ենք 45 րոպեն մեկ։
 2. Հավաքում՝ gortsarq.am-ի ամբողջ բաժինը (թարմության պատուհանը՝ 3650 օր)։
 3. Հավաքում՝ estate.am-ի ցանկերը (բնակարաններ և տներ, վարձույթ և վաճառք)։
 4. Երկու աղբյուրի հայտարարությունները հերթում հերթագայվում են։

Հրապարակման ժամերը՝ 08:00-ից մինչև 00:15 (Հայաստանի ժամանակով). գիշերը միայն
հավաքում ենք, ոչինչ չենք հրապարակում։
«Связываться» կոճակը կցվում է միայն այն դեպքում, երբ հայտարարության մեջ
հեռախոսը չի երևում (gortsarq.am)։ Եթե հեռախոսը կա, կոճակ չկա։

Սեփականատեր / գործակալ.
 - gortsarq.am. գործակալության հայտարարությունը դեն է նետվում, եթե էջում
   «Тип собственности» դաշտը նշում է գործակալություն։
 - estate.am. կայքը սեփականատիրոջը չի նշում, դրա համար աշխատում է
   մոտավոր կանոն. եթե նույն հեռախոսը երևում է EST_MAX_PER_PHONE-ից ավել
   հայտարարության մեջ, այն համարվում է գործակալ ու դեն է նետվում։

Չհրապարակվող հայտարարությունը (առանց նկարի, գնի, հեռախոսի և այլն) միանգամից
դեն է նետվում ու հիշվում, որ նորից հերթ չմտնի. բոտը շարունակում է հաջորդով։

Նկարները ներբեռնում ենք ինքներս ու ուղարկում ֆայլով. ուղիղ հղումով Telegram-ը
դրանք չի քաշում։ Նկար չստացվեց՝ գրառումը չի հրապարակվում։
"""
import os
import re
import json
import time
import random
from html import unescape
from urllib.parse import quote

import requests

from fetcher import translate, has_cyr, led_add

try:
    from fetcher import to_md
except ImportError:
    def to_md(html, url=""):
        return html

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = (os.environ.get("TELEGRAM_CHAT_ID_ARENDA", "")
           or os.environ.get("TELEGRAM_CHAT_ID", ""))

SITE = "arenda"
STATE = "state-arenda.json"

INTERVAL = 45 * 60        # մեկ գրառում 45 րոպեն մեկ
WIN_START = 8 * 60        # հրապարակում ենք 08:00-ից (Հայաստանի ժամանակով, UTC+4)
WIN_END = 15              # ... մինչև 00:15
QUEUE_MAX = 2000
FRESH_DAYS = 3650         # ամբողջ բաժինը, որ հերթը դատարկ չմնա
MAX_PAGES = 20
PER_CAT = 2000
MAX_SECONDS = 15 * 60
RESET_ONCE = True         # հին (list.am-ի) հերթը մեկ անգամ մաքրվում է
TEST = False

OWNERS_ONLY = True        # գործակալություն՝ դեն (տես վերևի բացատրությունը)

# ---- estate.am ----
EST_PUBLISH = True        # False՝ estate.am-ի հայտարարությունները հերթ չեն մտնում
EST_SCOUT = False         # True՝ լոգում տպում ենք մեկ նմուշ ամեն ցանկից
EST_BASE = "https://www.estate.am"
EST_LISTS = [("rent", "/ru/listing/link?contract=rent&type=1"),
             ("sale", "/ru/listing/link?contract=sale&type=1"),
             ("rent", "/ru/listing/link?contract=rent&type=2"),
             ("sale", "/ru/listing/link?contract=sale&type=2")]
EST_MAX_PAGES = 3
EST_MAX_PER_PHONE = 2

BASE = "https://gortsarq.am"

# բաժին → տեսակ (rent / sale)
CATS = [("485c-dolgosrochnaya-arenda", "rent"),
        ("487c-prodazha", "sale")]

TYPES = {"490": "Квартира", "501": "Квартира",
         "491": "Дом", "504": "Дом", "492": "Комната",
         "493": "Коммерческое помещение", "502": "Коммерческое помещение",
         "494": "Земельный участок", "505": "Земельный участок",
         "495": "Гараж", "506": "Гараж",
         "496": "Вагон-домик", "503": "Вагон-домик"}

LABELS = {"Количество комнат": "комнат", "Площадь помещения": "площадь",
          "Этаж": "этаж", "Этажей в доме": "этажей",
          "Отделка помещения": "состояние", "Отопление": "отопление",
          "Комфорт": "комфорт", "Бытовая техника": "техника",
          "Можно с питомцами?": "животные",
          "Сдаете семьям с детьми?": "дети",
          "Тип собственности": "кто", "Вариант застройки": "застройка",
          "Площадь участка": "участок",
          "Тип коммерческой недвижимости": "коммерция",
          "Тип земельного участка": "земля"}

# «Тип собственности»-ի արժեքները, որոնք նշանակում են գործակալություն
AGENCY_PREFIXES = ("аген", "компан", "организ", "застройщ", "риел", "риэл",
                   "посред")

HDRS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "ru,hy;q=0.9,en;q=0.8",
}

BLOCKED = ("just a moment", "performing security verification",
           "checking your browser", "enable javascript", "captcha",
           "are you a human")

# estate.am-ի համար՝ միայն ուժեղ նշանները համարում ենք պատ
WALL_MARKS = ("just a moment", "performing security verification",
              "checking your browser", "are you a human")

ITEM_RE = re.compile(r"https://gortsarq\.am/ru/(\d+)p-[^)\]\s\"'>]+")
PHOTO_RE = re.compile(r"https://gortsarq\.am/images/detailed/\d+/[^)\]\s\"'>]+")
DATE_RE = re.compile(r"\d{2}\.\d{2}\.\d{4}")
PRICE_RE = re.compile(r"([\d][\d ,.]*)\s*(֏|\$|€)")
AREA_RE = re.compile(r"(\d{2,4}(?:[.,]\d+)?)\s*"
                     r"(?:քմ|ք\.մ|ք\. մ|кв\.?\s*մ|кв\.?\s*м\.?|м²|m2)", re.I)
FLOOR_RE = re.compile(r"(\d{1,3})\s*/\s*(\d{1,3})\s*(?:հարկ|этаж)", re.I)
ZALOG_RE = re.compile(r"(?:залог|предоплат\w*)[^\n.;]{0,45}", re.I)
KOM_RE = re.compile(r"коммунал\w*[^\n.;]{0,45}", re.I)
MASK_RE = re.compile(r"\(?\s*0?\s*x{2,}[\s\-x]*x{2,}\s*\)?", re.I)
ARM_RE = re.compile(r"[\u0531-\u058F]")

# estate.am
EST_AD_RE = re.compile(
    r"""href=["']((?:https?://(?:www\.)?estate\.am)?/(?:ru|en)/[^"'\s<>]*?-d(\d+))"""
    r"""(?:\?[^"'\s<>]*)?["']""")
EST_IMG_RE = re.compile(
    r"https://pic\.estate\.am/image/[0-9a-f]{2}/[0-9a-f]{2}/([0-9a-f]{32})"
    r"(?:_d\d+w\d+h\d+)?\.jpg")
EST_PRICE_RE = re.compile(
    r"(Аренда|Продажа|Rent|Sale)\s*[-–:]?\s*([\d][\d ,.]*)\s*(Դ|֏|\$|€)")
EST_ASK_RE = re.compile(
    r"(Аренда|Продажа|Rent|Sale)\s*[-–:]?\s*(Договорная|по договор\w*|on request)", re.I)
EST_AREA_RE = re.compile(
    r"(\d{2,4}(?:[.,]\d+)?)\s*(?:м\^2|м²|m2|m\^2|кв\.?\s*м|sq\.?\s*m)", re.I)
EST_FLOOR_RE = re.compile(r"(?:Этаж|floor)\s*(\d{1,3})\s*/\s*(\d{1,3})", re.I)
EST_ROOMS_RE = re.compile(r"(\d+)\s*(?:комнат|room)", re.I)

# ---------- ընդհանուր ----------

def today_str():
    return time.strftime("%d.%m.%Y", time.gmtime(time.time() + 4 * 3600))

def last_days(n):
    out = set()
    base = time.time() + 4 * 3600
    for k in range(n + 1):
        out.add(time.strftime("%d.%m.%Y", time.gmtime(base - k * 24 * 3600)))
    return out

def in_window(ts):
    """Հրապարակման ժամն է՞ (08:00-ից մինչև 00:15, Հայաստանի ժամանակով)։"""
    t = time.gmtime(ts + 4 * 3600)
    m = t.tm_hour * 60 + t.tm_min
    return m >= WIN_START or m <= WIN_END

def scrub(text):
    return " ".join(MASK_RE.sub(" ", text or "").split())

def no_label(s):
    """«Залог один месяц» → «один месяц» (պիտակը արդեն կա գրառման մեջ)։"""
    return re.sub(r"^(?:залог|предоплат\w*|коммунал\w*)\s*[:\-–]?\s*", "",
                  (s or "").strip(), flags=re.I).strip()

def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def low1(s):
    s = (s or "").strip()
    return s[:1].lower() + s[1:] if s else s

def list_url(cat, page):
    return f"{BASE}/ru/{cat}/" if page == 1 else f"{BASE}/ru/{cat}/?page={page}"

def ascii_url(u):
    """Կիրիլիցայով հղումը՝ ASCII տեսքով. HTTP վերնագրերում (Referer) ու
    Telegram-ի կոճակում կիրիլիցա չի կարելի (UnicodeEncodeError)։"""
    return quote(u or "", safe=":/?&=%#~@!$'()*+,;-._")

def ru_val(sess, s):
    """Հայերեն արժեքը թարգմանում ենք, որ ռուսերեն գրառման մեջ հայերեն չմնա։"""
    if s and ARM_RE.search(s):
        try:
            t = scrub(translate(sess, s))
            if t:
                return t
        except Exception:
            pass
    return s

def tidy_desc(s):
    s = " ".join((s or "").split())
    s = re.sub(r"\s*\*\s+", " • ", s)
    return s.strip(" •")

def drop_tail(s):
    """Վերջում մնացած կիսատ «Պիտակ:» հատվածը հանում ենք։"""
    m = re.search(r"(?:^|[.!?]\s+)([^.!?]{1,60}:)\s*$", s)
    if m:
        s = s[:m.start(1)].rstrip()
    return s

def cut_text(s, n):
    """Կտրում ենք նախադասության վերջում, ոչ թե կիսատ։"""
    s = (s or "").strip()
    if len(s) <= n:
        return drop_tail(s)
    part = s[:n]
    best = max(part.rfind(". "), part.rfind("! "), part.rfind("? "),
               part.rfind("; "))
    if best >= n * 0.5:
        part = part[:best + 1]
    else:
        sp = part.rfind(" ")
        if sp > 0:
            part = part[:sp]
        part = part.rstrip(" ,;:-—•") + "…"
    return drop_tail(part)

# ---------- ցանց ----------

def good(text):
    if not text or len(text) < 1500:
        return False
    low = text.lower()
    return not any(b in low for b in BLOCKED)

def fetch(sess, url):
    try:
        r = sess.get(url, headers=HDRS, timeout=25)
        if r.status_code == 200 and good(r.text):
            return to_md(r.text, url)
        print(f" ուղիղ {r.status_code}, {len(r.text)} նշան")
    except Exception as e:
        print(f" ուղիղ սխալ {type(e).__name__}")

    key = os.environ.get("JINA_KEY", "")
    if key:
        try:
            h = dict(HDRS)
            h["x-engine"] = "browser"
            h["Authorization"] = "Bearer " + key
            r = sess.get("https://r.jina.ai/" + url, headers=h, timeout=40)
            if r.status_code == 200 and good(r.text):
                print(" jina")
                return r.text
            print(f" jina {r.status_code}")
        except Exception as e:
            print(f" jina սխալ {type(e).__name__}")

    for p in ("https://api.allorigins.win/raw", "https://api.codetabs.com/v1/proxy"):
        try:
            r = sess.get(p, params={"url": url}, headers=HDRS, timeout=40)
            if r.status_code == 200 and good(r.text):
                print(" proxy")
                return to_md(r.text, url)
        except Exception:
            pass
    print(" չբացվեց:", url)
    return ""

def thumb_urls(u):
    """gortsarq նկարի տարբերակները՝ սկզբում բնօրինակը (մանրերը 404 են տալիս)։"""
    out = [u]
    if "/images/detailed/" in u:
        tail = u.split("/images/detailed/", 1)[1]
        for size in ("1024/1024", "800/800", "480/480"):
            out.append(f"{BASE}/images/thumbnails/{size}/detailed/{tail}")
    return out

def relay_urls(u):
    """Շրջանցիկ հասցե. նկարը վերցնում է ուրիշ սերվեր ու տալիս մեզ։"""
    bare = u.split("://", 1)[-1]
    return [f"https://images.weserv.nl/?url={bare}"]

def img_ok(r):
    """Նման է նկարի՝ ոչ սխալ, ոչ դատարկ ու ոչ HTML։"""
    b = r.content or b""
    if r.status_code != 200 or len(b) < 1200:
        return False
    return not b.lstrip()[:1] == b"<"

def bytes_from(sess, url, ref):
    """Նկարի բայթերը՝ ուղիղ Referer-ով, հետո proxy-ներով, հետո փոխանցիչով։
    404-ի դեպքում նկարը պարզապես չկա, proxy-ներով չենք փորձում (ժամանակ է կորչում)։"""
    h = dict(HDRS)
    h["Referer"] = ascii_url(ref) if ref else BASE + "/"
    h["Accept"] = "image/avif,image/webp,image/jpeg,image/*,*/*;q=0.8"

    try:
        r = sess.get(url, headers=h, timeout=30)
        if img_ok(r):
            return r.content
        print(f" նկար ուղիղ {r.status_code}, {len(r.content or b'')} բայթ")
        if r.status_code in (404, 410):
            return None
    except Exception as e:
        print(f" նկար ուղիղ սխալ {type(e).__name__}")

    for p in ("https://api.allorigins.win/raw", "https://api.codetabs.com/v1/proxy"):
        try:
            r = sess.get(p, params={"url": url}, headers=h, timeout=60)
            if img_ok(r):
                print(" նկար proxy")
                return r.content
            print(f" նկար proxy {r.status_code}")
        except Exception as e:
            print(f" նկար proxy սխալ {type(e).__name__}")

    for p in relay_urls(url):
        try:
            r = sess.get(p, headers=h, timeout=60)
            if img_ok(r):
                print(" նկար փոխանցիչ")
                return r.content
            print(f" նկար փոխանցիչ {r.status_code}")
        except Exception as e:
            print(f" նկար փոխանցիչ սխալ {type(e).__name__}")
    return None

def photo_bytes(sess, url, ref, variants=None):
    """Նկարը ներբեռնում ենք ինքներս։ Ուղիղ հղումով Telegram-ը դա չի անում։"""
    for u in (variants or thumb_urls)(url):
        b = bytes_from(sess, u, ref)
        if b:
            return b
    print(" նկարը չներբեռնվեց:", url)
    return None

# ---------- gortsarq.am. էջի ընթերցում ----------

def fix_place(p):
    parts = []
    for x in (p or "").split(","):
        x = x.strip()
        if x and x.isupper() and len(x) > 3:
            x = x.title()
        parts.append(x)
    return ", ".join([x for x in parts if x])

def specs(md):
    lines = []
    for l in md.split("\n"):
        l = re.sub(r"^[|*#>\s\-–—]+", "", l.strip())
        l = re.sub(r"[|\s]+$", "", l).strip()
        lines.append(l)
    out = {}
    for i, line in enumerate(lines):
        if not line or len(line) > 45:
            continue
        for lab, key in LABELS.items():
            if key in out:
                continue
            if line == lab or line.startswith(lab + ":"):
                val = line[len(lab):].strip(" :|–—-*")
                if not val:
                    val = next((x for x in lines[i + 1:i + 4] if x), "")
                val = val.strip(" :|–—-*")
                if val and len(val) <= 45 and val not in LABELS:
                    out[key] = val
                break
    # պահուստ՝ եթե էջում պիտակն ու արժեքը մի տողում են
    for lab, key in LABELS.items():
        if key in out:
            continue
        m = re.search(re.escape(lab) + r"\s*:?\s*\n?\s*([^\n|]{1,45})", md)
        if m:
            val = m.group(1).strip(" :|–—-*")
            if val and not any(val.startswith(x) for x in LABELS if x != lab):
                out[key] = val
    return out

def item_data(sess, path, kind):
    md = fetch(sess, BASE + path)
    if not md:
        return None

    cut = md.find("Похожие")
    if cut > 0:
        md = md[:cut]

    v = specs(md)
    for k in ("животные", "дети", "состояние", "отопление", "застройка",
              "коммерция", "участок"):
        if v.get(k):
            v[k] = ru_val(sess, v[k])

    photos = []
    for m in PHOTO_RE.finditer(md):
        u = m.group(0).split("]")[0].split(")")[0]
        if u not in photos:
            photos.append(u)

    price = ""
    m = PRICE_RE.search(md)
    if m:
        num = " ".join(re.sub(r"[.,]00$", "", m.group(1).strip()).split())
        if re.search(r"[1-9]", num):
            price = num + " " + m.group(2)
    if not price and "Договорная" in md:
        price = "Договорная"

    desc = ""
    m = re.search(r"Описание\s*\n+(.+?)\n+\d{2}\.\d{2}\.\d{4}", md, re.S)
    if m:
        desc = scrub(" ".join(m.group(1).split()))
    if desc and not has_cyr(desc):
        desc = scrub(translate(sess, desc))

    place = ""
    m = re.search(r"Расположение\s*\n+(.+)", md)
    if m:
        place = fix_place(scrub(" ".join(m.group(1).split()))[:70])
        if place and not has_cyr(place):
            place = fix_place(scrub(translate(sess, place)))

    otype = ""
    for m in re.finditer(r"/(\d{3,4})c-", md):
        if m.group(1) in TYPES:
            otype = TYPES[m.group(1)]
            break

    area = ""
    if v.get("площадь"):
        area = v["площадь"] if "м" in v["площадь"] else v["площадь"] + " м²"
    else:
        m = AREA_RE.search(md)
        if m:
            area = m.group(1).replace(",", ".") + " м²"

    area_land = ""
    if v.get("участок"):
        area_land = v["участок"]

    floor = ""
    m = FLOOR_RE.search(md)
    if m:
        floor = m.group(1) + "/" + m.group(2)
    elif v.get("этаж"):
        floor = re.sub(r"\D", "", v["этаж"]) or ""
        if floor and v.get("этажей"):
            tot = re.sub(r"\D", "", v["этажей"])
            if tot and "/" not in floor:
                floor = floor + "/" + tot

    parents = [p.strip() for p in place.split(",") if p.strip()]
    district = parents[1] if len(parents) >= 2 else ""

    state = ""
    bits = [low1(v.get("состояние", ""))]
    if "мебел" in (v.get("техника", "") + " " + v.get("комфорт", "")).lower():
        bits.append("с мебелью")
    state = ", ".join([x for x in bits if x])

    zalog = kom = ""
    if kind == "rent" and desc:
        m = ZALOG_RE.search(desc)
        if m:
            zalog = no_label(scrub(m.group(0))[:45])
        m = KOM_RE.search(desc)
        if m:
            kom = no_label(scrub(m.group(0))[:45])

    who = (v.get("кто") or "").strip().lower()
    agency = who.startswith(AGENCY_PREFIXES)

    d = {"title": "", "price": price, "desc": desc, "place": place,
         "district": district, "area": area, "area_land": area_land,
         "floor": floor, "state": state, "zalog": zalog, "kom": kom,
         "specs": v, "otype": otype, "photos": photos[:10],
         "url": BASE + path, "kind": kind, "who": who, "agency": agency,
         "phone": "", "src": "gortsarq"}

    print(f" {path}: նկար {len(photos)}, տիպ {otype or '—'}, գին «{price}», "
          f"նկարագրություն {len(desc)}, տեսակ {kind}, սեփականություն «{who or '—'}»")
    return d

def headline(d):
    v = d["specs"]
    t = d["otype"] or ""
    m = re.search(r"\d+", v.get("комнат", ""))
    rooms = m.group(0) if m else ""
    if t == "Квартира" and rooms:
        head = rooms + "-комнатная квартира"
    elif t == "Дом" and rooms:
        head = "Дом, " + rooms + " комнат"
    elif t:
        head = t
    else:
        head = "Объявление о недвижимости"
    bits = [head]
    if d["district"]:
        bits.append(d["district"])
    if d["area"]:
        bits.append(d["area"])
    return ", ".join(bits)

def make_caption(sess, d):
    v = d["specs"]
    lines = ["<b>" + esc(headline(d)) + "</b>"]
    lines.append("🔷 " + ("В продаже" if d["kind"] == "sale" else "В аренду"))
    if d["place"]:
        lines.append("📍 Район: " + esc(d["place"]))
    m = re.search(r"\d+", v.get("комнат", ""))
    if m:
        lines.append("🏢 Комнат: " + m.group(0))
    if d["area"]:
        lines.append("📐 Площадь: " + esc(d["area"]))
    if d["area_land"]:
        lines.append("🌿 Участок: " + esc(d["area_land"]))
    if d["floor"]:
        lines.append("🏙 Этаж: " + esc(d["floor"]))
    if v.get("застройка"):
        lines.append("🏗 Застройка: " + esc(low1(v["застройка"])))
    if v.get("коммерция"):
        lines.append("🏬 Назначение: " + esc(low1(v["коммерция"])))
    if d["state"]:
        lines.append("🛋 Состояние: " + esc(d["state"]))
    if v.get("отопление"):
        lines.append("🔥 Отопление: " + esc(low1(v["отопление"])))
    if "балкон" in (v.get("комфорт", "") + " " + v.get("техника", "")).lower():
        lines.append("🏞 Балкон: есть")
    if v.get("дети"):
        lines.append("👫 С детьми: " + esc(low1(v["дети"])))
    if v.get("животные"):
        lines.append("🐶 Животные: " + esc(low1(v["животные"])))
    if d["price"]:
        if d["kind"] == "sale":
            lines.append("💰 Цена: " + esc(d["price"]))
        else:
            lines.append("💰 Цена: " + esc(d["price"]) + " / месяц")
    if d["kind"] == "rent":
        if d["zalog"]:
            lines.append("🔑 Залог: " + esc(d["zalog"]))
        if d["kom"]:
            lines.append("🧾 Коммунальные: " + esc(d["kom"]))
    who = (v.get("кто") or "").lower()
    if who.startswith("собств"):
        lines.append("👤 Собственник")
    elif who.startswith("аген"):
        lines.append("🏢 Агентство")
    if d.get("phone"):
        lines.append("📞 " + esc(d["phone"]))

    cap = "\n".join(lines)
    desc = tidy_desc(d["desc"])
    room = 1024 - len(cap) - 2
    if desc and room > 80:
        t = cut_text(desc, min(600, room))
        while t and len(esc(t)) > room:
            t = cut_text(t, len(t) - 25) if len(t) > 25 else ""
        if t:
            cap += "\n\n" + esc(t)
    return cap[:1024]

# ---------- estate.am ----------

def meta(page, prop):
    """<meta property="og:..." content="..."> արժեքը։"""
    for m in re.finditer(r"<meta\b[^>]*>", page or "", re.I):
        tag = m.group(0)
        if re.search(r"(?:property|name)\s*=\s*[\"']%s[\"']" % re.escape(prop),
                     tag, re.I):
            c = (re.search(r"content\s*=\s*\"([^\"]*)\"", tag, re.I)
                 or re.search(r"content\s*=\s*'([^']*)'", tag, re.I))
            if c:
                return " ".join(unescape(c.group(1)).split())
    return ""

def html_text(page):
    """Էջի տեսանելի տեքստը՝ առանց script/style-ի։"""
    t = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", page or "")
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return " ".join(unescape(t).split())

def est_fetch(sess, url):
    """estate.am-ի էջը՝ հում HTML։ Պատ կամ սխալ լինի՝ դատարկ տող։"""
    try:
        r = sess.get(url, headers=HDRS, timeout=25)
        low = (r.text or "").lower()
        strong = [b for b in WALL_MARKS if b in low]
        print(f" estate.am {r.status_code}, {len(r.text)} նշան, "
              f"server={r.headers.get('server')}, "
              f"cf-ray={'այո' if r.headers.get('cf-ray') else 'ոչ'}, "
              f"պատի նշաններ={strong}")
        if r.status_code == 200 and len(r.text) > 1500 and not strong:
            return r.text
    except Exception as e:
        print(f" estate.am սխալ {type(e).__name__}")
    return ""

def est_ads(text):
    """Ցանկի էջից հայտարարությունների (id, path) զույգերը՝ առանց կրկնության։"""
    out, seen = [], set()
    for m in EST_AD_RE.finditer(text or ""):
        iid = m.group(2)
        if iid in seen:
            continue
        seen.add(iid)
        path = re.sub(r"^https?://(?:www\.)?estate\.am", "", m.group(1))
        out.append((iid, path))
    return out

def est_next_url(text, n):
    m = re.search(r"""href=["']([^"']*[?&]page=%d)["']""" % n, text or "")
    if not m:
        return ""
    u = unescape(m.group(1))
    if u.startswith("/"):
        u = EST_BASE + u
    return u

def est_price(vis):
    m = EST_PRICE_RE.search(vis)
    if m:
        num = " ".join(re.sub(r"[.,]00$", "", m.group(2).strip(" ,.")).split())
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", num):
            num = num.replace(",", " ")
        if re.search(r"[1-9]", num):
            cur = "֏" if m.group(3) in ("Դ", "֏") else m.group(3)
            return num + " " + cur
    if EST_ASK_RE.search(vis):
        return "Договорная"
    return ""

def est_parse(text, url, kind):
    """estate.am-ի հայտարարության էջից հավաքում ենք դաշտերը։"""
    title = meta(text, "og:title")
    if not title:
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
        if m:
            title = " ".join(unescape(m.group(1)).split())
    desc = meta(text, "og:description")
    vis = html_text(text)

    photos, seen = [], set()
    for m in EST_IMG_RE.finditer(text):
        if m.group(1) in seen:
            continue
        seen.add(m.group(1))
        photos.append(m.group(0))

    phone = ""
    m = re.search(r"tel:\s*(\+?[\d\s()\-]{8,20})", text)
    if m:
        phone = " ".join(m.group(1).split())
    if not phone:
        m = re.search(r"(\+374[\s\d()\-]{8,14}\d)", vis)
        if m:
            phone = " ".join(m.group(1).split())

    title_c = scrub(title)
    head = title_c + " " + vis[:3000]

    km = re.search(r"(Аренда|Продажа|Rent|Sale)\s*[-–:]\s*[\d]", vis)
    if km:
        kind = "rent" if km.group(1) in ("Аренда", "Rent") else "sale"

    price = est_price(vis[:3000])

    area = ""
    m = EST_AREA_RE.search(head)
    if m:
        area = m.group(1).replace(",", ".") + " м²"

    floor = ""
    m = EST_FLOOR_RE.search(head)
    if m:
        floor = m.group(1) + "/" + m.group(2)

    rooms = ""
    m = EST_ROOMS_RE.search(head)
    if m:
        rooms = m.group(1)

    low_t = title_c.lower()
    if re.search(r"квартир|apartment", low_t):
        otype = "Квартира"
    elif re.search(r"\bдом\b|house|особняк|коттедж|cottage", low_t):
        otype = "Дом"
    else:
        otype = ""

    # վերնագիր՝ «Квартира, 3 комнатная, Эребуни, Ереван» կամ «Дом, Бжни, Котайк»
    parts = [p.strip() for p in title_c.split(",") if p.strip()]
    loc = parts[1:]
    if loc and EST_ROOMS_RE.search(loc[0]):
        loc = loc[1:]
    place = ", ".join(loc)
    district = loc[0] if len(loc) >= 2 else ""

    desc_c = scrub(desc)
    zalog = kom = ""
    if kind == "rent" and desc_c:
        m = ZALOG_RE.search(desc_c)
        if m:
            zalog = no_label(scrub(m.group(0))[:45])
        m = KOM_RE.search(desc_c)
        if m:
            kom = no_label(scrub(m.group(0))[:45])

    v = {}
    if rooms:
        v["комнат"] = rooms

    return {"title": title_c, "price": price, "desc": desc_c, "place": place,
            "district": district, "area": area, "area_land": "", "floor": floor,
            "state": "", "zalog": zalog, "kom": kom, "specs": v, "otype": otype,
            "photos": photos[:10], "url": url, "kind": kind, "who": "",
            "agency": False, "phone": phone, "src": "estate"}

def est_item_data(sess, path, kind):
    url = ascii_url(path if path.startswith("http") else EST_BASE + path)
    text = est_fetch(sess, url)
    if not text:
        return None
    d = est_parse(text, url, kind)
    if d["desc"] and not has_cyr(d["desc"]):
        try:
            d["desc"] = scrub(translate(sess, d["desc"]))
        except Exception:
            pass
    if d["place"] and not has_cyr(d["place"]):
        try:
            d["place"] = fix_place(scrub(translate(sess, d["place"])))
            parts = [p.strip() for p in d["place"].split(",") if p.strip()]
            d["district"] = parts[0] if len(parts) >= 2 else ""
        except Exception:
            pass
    print(f" estate {path[-40:]}: նկար {len(d['photos'])}, տիպ {d['otype'] or '—'}, "
          f"գին «{d['price']}», մակերես «{d['area']}», հեռախոս «{d['phone'] or '—'}», "
          f"նկարագրություն {len(d['desc'])}, տեսակ {d['kind']}")
    return d

def est_gate(d):
    """Թերի հայտարարությունը չենք հրապարակում։ Վերադարձնում է պատճառը կամ ''։"""
    if not d["price"]:
        return "առանց գնի"
    if not d["phone"]:
        return "առանց հեռախոսի"
    if len(d["photos"]) < 3:
        return "քիչ նկար"
    if len(d["desc"]) < 60:
        return "կարճ նկարագրություն"
    if not (d["area"] or d["specs"].get("комнат")):
        return "առանց մակերեսի և սենյակների"
    return ""

def est_items(sess, deadline):
    """Հավաքում ենք estate.am-ի ցանկերը (սկզբում ru, չստացվեց՝ en)։"""
    found = {}
    for kind, path in EST_LISTS:
        text, ads = "", []
        for u in (EST_BASE + path, EST_BASE + path.replace("/ru/", "/en/", 1)):
            if time.time() > deadline:
                print("estate.am. ժամանակը վերջացավ")
                return found
            print("estate.am ստուգում.", u)
            text = est_fetch(sess, u)
            ads = est_ads(text)
            if text and ads:
                break
        if not ads:
            print(f"[estate {kind}] ցանկը չբացվեց կամ հայտարարություն չկա")
            continue
        for page in range(1, EST_MAX_PAGES + 1):
            if page > 1:
                if time.time() > deadline:
                    break
                nu = est_next_url(text, page)
                if not nu:
                    break
                text = est_fetch(sess, nu)
                ads = est_ads(text)
                if not ads:
                    break
            n = 0
            for iid, p in ads:
                if iid not in found:
                    found[iid] = {"id": iid, "path": p, "date": "",
                                  "kind": kind, "src": "estate"}
                    n += 1
            print(f"[estate {kind}] էջ {page}: հայտարարություն {len(ads)}, նոր {n}")
            if page == 1 and EST_SCOUT and ads and time.time() < deadline:
                est_scout(sess, ads[0][1], kind)
            time.sleep(1)
    return found

def est_scout(sess, path, kind):
    """Միայն լոգի համար. ցույց ենք տալիս, թե ինչ ենք կարդում մեկ հայտարարությունից։"""
    url = ascii_url(EST_BASE + path)
    text = est_fetch(sess, url)
    if not text:
        print(" estate.am նմուշ. էջը չբացվեց")
        return
    d = est_parse(text, url, kind)
    print(f" estate.am նմուշ: վերնագիր «{d['title'][:80]}», տեսակ {d['kind']}")
    print(f"   գին «{d['price']}», մակերես «{d['area']}», սենյակ "
          f"«{d['specs'].get('комнат', '')}», հարկ «{d['floor']}», "
          f"հեռախոս «{d['phone'] or '—'}», նկար {len(d['photos'])}")
    print(f"   նկարագրություն ({len(d['desc'])}): {d['desc'][:100]}")
    print(f"   արդյունք՝ {est_gate(d) or 'հրապարակելի է'}")
    if d["photos"]:
        print("   առաջին նկար:", d["photos"][0])

# ---------- Telegram ----------

def send_photo_bytes(sess, blob, caption, markup):
    """Մեկ նկար ուղարկում ենք ֆայլով։ Չանցավ՝ նույնը ֆայլի տեսքով, որ գրառումը չկորչի։"""
    data = {"chat_id": CHAT_ID, "caption": caption, "parse_mode": "HTML"}
    if markup:
        data["reply_markup"] = json.dumps(markup)
    r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
                  data=data, files={"photo": ("p.jpg", blob)}, timeout=90)
    print(" ուղարկում:", r.status_code, r.text[:200])
    if r.ok:
        return True
    r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                  data=data, files={"document": ("p.jpg", blob)}, timeout=120)
    print(" ֆայլով:", r.status_code, r.text[:200])
    return bool(r.ok)

def send(sess, d, caption):
    """Նկարները ներբեռնում ենք ինքներս ու ուղարկում ֆայլով. ուղիղ հղումով Telegram-ը
    դրանք չի քաշում։ Նկար չստացվեց՝ չենք հրապարակում, հայտարարությունը կվերադառնա հերթ։"""
    # կոճակը՝ միայն եթե հեռախոսը չի երևում
    markup = None
    if not d.get("phone"):
        markup = {"inline_keyboard": [[{"text": "Связываться",
                                        "url": ascii_url(d["url"])}]]}

    blobs = []
    for u in d["photos"][:10]:
        b = photo_bytes(sess, u, d["url"])
        if b:
            blobs.append(b)

    if not blobs:
        print(" նկարները չներբեռնվեցին, հրապարակում չկա")
        return False

    if len(blobs) >= 2:
        files = {f"p{i}": (f"p{i}.jpg", b) for i, b in enumerate(blobs)}
        media = [{"type": "photo", "media": "attach://p0", "caption": caption,
                  "parse_mode": "HTML"}]
        for i in range(1, len(blobs)):
            media.append({"type": "photo", "media": f"attach://p{i}"})
        r = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMediaGroup",
                      data={"chat_id": CHAT_ID,
                            "media": json.dumps(media, ensure_ascii=False)},
                      files=files, timeout=120)
        print(" ալբոմ:", r.status_code, r.text[:160])
        if r.ok:
            if not markup:
                return True
            mid = None
            try:
                res = r.json().get("result") or []
                if res:
                    mid = res[0]["message_id"]
            except Exception:
                mid = None
            payload = {"chat_id": CHAT_ID, "text": "Связаться с продавцом",
                       "reply_markup": json.dumps(markup)}
            if mid:
                payload["reply_parameters"] = json.dumps({"message_id": mid})
            r2 = sess.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                           data=payload, timeout=40)
            print(" կոճակ:", r2.status_code, r2.text[:160])
            return bool(r2.ok)
        print(" ալբոմը չանցավ, փորձում ենք մեկ նկարով")

    return send_photo_bytes(sess, blobs[0], caption, markup)

# ---------- վիճակ ----------

def load():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception as e:
            print("state-arenda.json չի կարդացվում:", e)
    return {"queue": [], "last_publish": 0, "published": {}, "failed": {},
            "skipped": {}}

def save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)

def norm_queue(st):
    q = []
    for e in st.get("queue", []):
        if isinstance(e, dict) and e.get("path"):
            d = dict(e)
            d["id"] = str(d.get("id", ""))
            d["date"] = d.get("date", "")
            d["kind"] = d.get("kind", "rent")
            d["src"] = d.get("src", "gortsarq")
            q.append(d)
    st["queue"] = q

# ---------- հրապարակում ----------

def drop(st, e, why):
    print(f" {why}՝", e["path"])
    st["skipped"][e["path"]] = e.get("date") or today_str()
    return "drop"

def publish_one(sess, st, e, now):
    path = e["path"]
    src = e.get("src", "gortsarq")
    if st["published"].get(path) == e.get("date"):
        return "skip"
    d = None
    try:
        if src == "estate":
            d = est_item_data(sess, path, e.get("kind", "rent"))
        else:
            d = item_data(sess, path, e.get("kind", "rent"))
    except Exception as ex:
        print("վերլուծության սխալ:", ex)
    if not d:
        return drop(st, e, "էջը չբացվեց")

    if src == "estate":
        why = est_gate(d)
        if why:
            return drop(st, e, why)
        # նույն հեռախոսը շատ հայտարարության մեջ՝ հավանաբար գործակալ է
        ph = re.sub(r"\D", "", d["phone"])
        phones = st.setdefault("phones", {})
        ids = phones.setdefault(ph, [])
        if e.get("id", "") not in ids:
            ids.append(e.get("id", ""))
        if len(phones) > 5000:
            for k in list(phones)[:2000]:
                phones.pop(k, None)
        if len(ids) > EST_MAX_PER_PHONE:
            d["agency"] = True
            d["who"] = f"հեռախոսը {len(ids)} հայտարարության մեջ"

    if OWNERS_ONLY and d.get("agency"):
        return drop(st, e, "գործակալություն (" + (d.get("who") or "") + ")")
    if not d["photos"]:
        return drop(st, e, "առանց նկարի")
    cap = make_caption(sess, d)
    if not cap:
        return drop(st, e, "առանց վերնագրի")
    if send(sess, d, cap):
        st["last_publish"] = now
        st["published"][path] = e.get("date") or today_str()
        led_add(SITE, ("E" if src == "estate" else "") + e.get("id", ""), now)
        print("հրապարակվեց:", path, "| նկար", len(d["photos"]))
        return "ok"
    return "fail"

def publish_phase(sess, st, now, limit=1):
    if not in_window(now):
        print("հրապարակման ժամը չէ (08:00–00:15), միայն հավաքում ենք")
        return 0
    done, tried = 0, 0
    while st["queue"] and done < limit and tried < 5:
        if now - st["last_publish"] < INTERVAL:
            print("հերթական գրառման ժամանակը դեռ չեկավ")
            break
        tried += 1
        e = st["queue"].pop(0)
        res = publish_one(sess, st, e, now)
        if res == "ok":
            done += 1
        elif res == "fail":
            path = e["path"]
            st["failed"][path] = st["failed"].get(path, 0) + 1
            if st["failed"][path] < 2:
                st["queue"].append(e)
    return done

# ---------- հավաքում ----------

def get_items(sess, deadline, seed):
    ok_dates = last_days(FRESH_DAYS)
    found = {}
    for cat, kind in CATS:
        per_cat = 0
        for page in range(1, MAX_PAGES + 1):
            if time.time() > deadline:
                print("հավաք. ժամանակը վերջացավ")
                return found
            md = fetch(sess, list_url(cat, page))
            if not md:
                break
            n, fresh = 0, 0
            for m in ITEM_RE.finditer(md):
                iid = m.group(1)
                path = m.group(0)[len(BASE):].split("]")[0].split(")")[0]
                tail = md[m.end():m.end() + 300]
                dm = DATE_RE.search(tail)
                date = dm.group(0) if dm else ""
                if not seed and date and date not in ok_dates:
                    continue
                if seed or date in ok_dates:
                    fresh += 1
                if iid not in found:
                    found[iid] = {"id": iid, "path": path,
                                  "date": date, "kind": kind,
                                  "src": "gortsarq"}
                    n += 1
            per_cat += n
            print(f"[{cat}] էջ {page}: նոր {n}, թարմ {fresh}")
            if n == 0 or per_cat >= PER_CAT:
                break
            if not seed and fresh == 0 and page > 1:
                break
            time.sleep(1)
    return found

def pick_new(st, items, qpaths, stats):
    """Թողնում ենք միայն նորերը. հրապարակվածը, դեն նետվածն ու հերթում եղածը՝ դուրս։"""
    out = []
    for iid, it in items.items():
        if not it["date"]:
            # estate.am-ը ամսաթիվ չունի. կայուն նշան, որ կրկնություն չլինի
            it["date"] = today_str() if it.get("src", "gortsarq") == "gortsarq" else "-"
        path = it["path"]
        if st["published"].get(path) == it["date"]:
            stats["published"] += 1
            continue
        if st["skipped"].get(path) == it["date"]:
            stats["skipped"] += 1
            continue
        if path in qpaths:
            stats["queue"] += 1
            continue
        out.append(it)
    return out

def interleave(a, b):
    out = []
    for i in range(max(len(a), len(b))):
        if i < len(a):
            out.append(a[i])
        if i < len(b):
            out.append(b[i])
    return out

# ---------- գլխավոր ----------

def main():
    st = load()
    st.setdefault("failed", {})
    st.setdefault("published", {})
    st.setdefault("skipped", {})
    st.setdefault("last_publish", 0)
    st.pop("seen", None)
    st.pop("hold", None)
    norm_queue(st)
    sess = requests.Session()
    now = time.time()
    deadline = now + MAX_SECONDS

    if RESET_ONCE and st.get("reset_nedv") != 2:
        st["queue"] = []
        st["failed"] = {}
        st["published"] = {}
        st["last_publish"] = 0
        st["reset_nedv"] = 2
        print("մաքրում. հին հերթը դատարկվեց")

    print(f"վիճակ. հերթում {len(st['queue'])}, հրապարակված "
          f"{len(st['published'])}, դեն նետված {len(st['skipped'])}")

    done = publish_phase(sess, st, now, 1)
    save(st)

    if TEST:
        for e in st["queue"][:1]:
            d = item_data(sess, e["path"], e.get("kind", "rent"))
            if d:
                print("նկար:", len(d["photos"]), "| վերնագիր:", headline(d))
        return done

    seed = not st.get("seeded")
    if seed:
        print("առաջին լցնել. վերցնում ենք ամբողջ բաժինը")

    # gortsarq.am (ամբողջ բաժինը, 3650 օր)
    items = get_items(sess, deadline, seed)
    print("gortsarq.am. ընդհանուր գտնված:", len(items))

    # estate.am
    eitems = {}
    if EST_PUBLISH:
        try:
            eitems = est_items(sess, deadline)
        except Exception as ex:
            print("estate.am սխալ:", type(ex).__name__, ex)
        print("estate.am. ընդհանուր գտնված:", len(eitems))

    qpaths = {e["path"] for e in st["queue"]}
    stats = {"published": 0, "skipped": 0, "queue": 0}
    fresh_g = pick_new(st, items, qpaths, stats)
    fresh_e = pick_new(st, eitems, qpaths, stats)
    print(f"բաց թողնված. արդեն հրապարակված {stats['published']}, "
          f"դեն նետված {stats['skipped']}, արդեն հերթում {stats['queue']}")

    fresh = interleave(fresh_g, fresh_e)
    if fresh:
        st["queue"].extend(fresh)
        print("հերթ մտավ:", len(fresh),
              f"(gortsarq {len(fresh_g)}, estate {len(fresh_e)})")
    st["seeded"] = True

    while len(st["queue"]) > QUEUE_MAX:
        st["queue"].pop(0)
    print("հերթում:", len(st["queue"]))
    save(st)

    if done == 0 and st["queue"]:
        done += publish_phase(sess, st, time.time(), 1)

    if len(st["published"]) > 50000:
        keys = list(st["published"])[-20000:]
        st["published"] = {k: st["published"][k] for k in keys}

    if len(st["skipped"]) > 20000:
        keys = list(st["skipped"])[-8000:]
        st["skipped"] = {k: st["skipped"][k] for k in keys}

    save(st)
    today = today_str()
    n_today = sum(1 for v in st["published"].values() if str(v) == today)
    print(f"պատրաստ. այս գործարկումը՝ {done} | այսօր՝ {n_today}")
    return done

if __name__ == "__main__":
    main()
