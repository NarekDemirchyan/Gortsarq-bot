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
    if
