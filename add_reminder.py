#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一条备忘追加进 reminders.json（由 GitHub Actions 的「添加备忘」工作流调用）。

环境变量：
  TITLE      提醒内容
  TIME_TEXT  提醒时间，格式 2026-12-11 15:00（北京时间）
  REPEAT     once / daily / weekly / monthly
  DETAIL     备注，可空
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CN_TZ = timezone(timedelta(hours=8))
TIME_FMT = "%Y-%m-%d %H:%M"
VALID_REPEAT = ("once", "daily", "weekly", "monthly")
FILE = Path(__file__).resolve().parent / "reminders.json"


def fail(msg):
    print("[错误] " + msg)
    sys.exit(1)


def main():
    title = os.environ.get("TITLE", "").strip()
    time_text = os.environ.get("TIME_TEXT", "").strip()
    repeat = (os.environ.get("REPEAT", "once").strip().lower() or "once")
    detail = os.environ.get("DETAIL", "").strip()

    if not title:
        fail("提醒内容不能为空")
    if repeat not in VALID_REPEAT:
        fail("重复方式只能是 once / daily / weekly / monthly，收到的是 %r" % repeat)

    try:
        due = datetime.strptime(time_text, TIME_FMT).replace(tzinfo=CN_TZ)
    except ValueError:
        fail("时间格式不对，应该是 2026-12-11 15:00 这种（注意中间是一个空格），收到的是 %r" % time_text)

    now = datetime.now(CN_TZ)
    if repeat == "once" and due < now - timedelta(hours=1):
        fail("这个时间已经过去了（%s），一次性提醒不会生效。请填将来的时间。" % time_text)

    raw = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"reminders": []}
    items = raw.setdefault("reminders", [])

    new_id = "r" + now.strftime("%Y%m%d%H%M%S")
    existing = {str(i.get("id")) for i in items}
    base_id = new_id
    suffix = 2
    while new_id in existing:
        new_id = "%s-%d" % (base_id, suffix)
        suffix += 1
    items.insert(0, {
        "id": new_id,
        "title": title,
        "detail": detail,
        "time": due.strftime(TIME_FMT),
        "repeat": repeat,
        "enabled": True,
    })

    FILE.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("已添加：%s" % title)
    print("  时间：%s（%s）" % (due.strftime(TIME_FMT), {
        "once": "只提醒一次",
        "daily": "每天这个时间",
        "weekly": "每周这一天",
        "monthly": "每月这一天",
    }[repeat]))
    if detail:
        print("  备注：%s" % detail)
    print("  编号：%s" % new_id)
    print("当前共 %d 条开启的备忘" % len([i for i in items if i.get("enabled", True)]))


if __name__ == "__main__":
    main()
