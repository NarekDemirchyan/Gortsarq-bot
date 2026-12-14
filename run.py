# -*- coding: utf-8 -*-
"""
Запуск gortsarq.am / igma.am -> «Барахолка Երևան».

Один запуск = один пост. Сайты чередуются по четверти часа:
  :00-:14 и :30-:44 — gortsarq
  :15-:29 и :45-:59 — igma
Если выбранный сайт ничего не опубликовал (сбой, пустая очередь),
в этом же запуске пробуется второй сайт.
Если задан SITE (gortsarq | igma), запускается только он.
"""
import importlib
import os
import time

SITES = ("gortsarq", "igma")

def order():
    env = (os.environ.get("SITE") or "").strip().lower()
    if env in SITES:
        return [env]
    slot = time.gmtime().tm_min // 15
    return ["gortsarq", "igma"] if slot % 2 == 0 else ["igma", "gortsarq"]

def run(which):
    try:
        m = importlib.import_module(which)
        return int(m.main() or 0)
    except Exception as e:
        print(f"{which}: сбой {type(e).__name__}: {e}")
        return 0

def main():
    for which in order():
        print("запуск ->", which)
        if run(which) > 0:
            return 1
    print("ни один сайт ничего не опубликовал")
    return 0

main()
