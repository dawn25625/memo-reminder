#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一句话记备忘：把自然语言解析成一条备忘，写进 reminders.json，并回一条确认消息。

环境变量：
  TEXT  一句话，例如「明天下午3点交开题报告」「每天早上7:30吃优甲乐」

支持的写法：
  时间：3点 / 3点半 / 15:00 / 下午3点 / 晚上8点 / 上午9点 / 中午12点 / 凌晨1点
  日期：今天 / 明天 / 后天 / 大后天 / 12月11日 / 12-11
  重复：每天 / 每日 / 每周五 / 每周 / 每月1号
"""

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE_DIR = Path(__file__).resolve().parent
FILE = BASE_DIR / "reminders.json"
CN_TZ = timezone(timedelta(hours=8))
TIME_FMT = "%Y-%m-%d %H:%M"
WEEKDAY_CN = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
              "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}
CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9}


def fail(msg):
    print("[错误] " + msg)
    sys.exit(1)


def cn_to_int(text):
    """把「三」「十二」「二十一」这类数字转成 int。"""
    text = text.strip()
    if text.isdigit():
        return int(text)
    if text in CN_NUM:
        return CN_NUM[text]
    if "十" in text:
        left, _, right = text.partition("十")
        tens = CN_NUM.get(left, 1) if left else 1
        ones = CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def normalize(text):
    text = text.replace("：", ":").replace("．", ".").replace("　", " ")
    full = "０１２３４５６７８９"
    for i, ch in enumerate(full):
        text = text.replace(ch, str(i))
    return text.strip()


def parse(text):
    """返回 (repeat, 具体时刻 datetime, 星期 day, 月内日 day, 去掉时间信息后的标题)"""
    raw = normalize(text)
    work = raw

    repeat = "once"
    weekday = None
    monthday = None

    # ---- 重复方式 ----
    m = re.search(r"每(?:天|日)", work)
    if m:
        repeat = "daily"
        work = work[:m.start()] + " " + work[m.end():]

    if repeat == "once":
        m = re.search(r"每(?:周|星期|礼拜)\s*([一二三四五六日天1-7])", work)
        if m:
            repeat = "weekly"
            weekday = WEEKDAY_CN[m.group(1)]
            work = work[:m.start()] + " " + work[m.end():]
        else:
            m = re.search(r"每(?:周|星期|礼拜)", work)
            if m:
                repeat = "weekly"
                work = work[:m.start()] + " " + work[m.end():]

    if repeat == "once":
        m = re.search(r"每(?:个)?月\s*([0-9一二三四五六七八九十]+)\s*[日号]", work)
        if m:
            repeat = "monthly"
            monthday = cn_to_int(m.group(1))
            work = work[:m.start()] + " " + work[m.end():]

    # ---- 时间 ----
    hour = minute = None
    period = ""
    start = end = -1

    m = re.search(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里)?\s*"
                  r"([0-9]{1,2})\s*[:：]\s*([0-9]{1,2})", work)
    if m:
        period = m.group(1) or ""
        hour, minute = int(m.group(2)), int(m.group(3))
        start, end = m.start(), m.end()
    else:
        m = re.search(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里)?\s*"
                      r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*(?:点|时)", work)
        if m:
            period = m.group(1) or ""
            hour, minute = cn_to_int(m.group(2)), 0
            start, end = m.start(), m.end()
            after = work[m.end():]
            # 分钟只认：点半 / 数字+分 / 中文+分 / 紧贴点的两位数
            m2 = re.match(r"\s*(半)", after)
            m3 = re.match(r"\s*([0-9]{1,2})\s*分", after)
            m4 = re.match(r"\s*([一二三四五六七八九十]{1,3})\s*分", after)
            m5 = re.match(r"([0-9]{1,2})(?![0-9])", after)
            if m2:
                minute, end = 30, m.end() + m2.end()
            elif m3:
                minute, end = int(m3.group(1)), m.end() + m3.end()
            elif m4:
                minute, end = cn_to_int(m4.group(1)), m.end() + m4.end()
            elif m5:
                minute, end = int(m5.group(1)), m.end() + m5.end()

    if hour is not None:
        if period in ("下午", "傍晚", "晚上", "夜里") and hour < 12:
            hour += 12
        elif period == "凌晨" and hour == 12:
            hour = 0
        elif period == "中午" and hour < 11:
            hour += 12
        if hour > 23 or minute is None or minute > 59:
            hour = minute = None
        else:
            work = work[:start] + " " + work[end:]

    # ---- 日期 ----
    today = datetime.now(CN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    date = None
    evening_hint = False
    for kw, delta in (("大后天", 3), ("后天", 2), ("明晚", 1), ("明天", 1), ("明日", 1),
                      ("今天", 0), ("今日", 0), ("今晚", 0)):
        idx = work.find(kw)
        if idx >= 0:
            date = today + timedelta(days=delta)
            if "晚" in kw:
                evening_hint = True
            work = work[:idx] + " " + work[idx + len(kw):]
            break

    if date is None and repeat == "once":
        m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", work)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            year = today.year
            try:
                date = datetime(year, month, day, tzinfo=CN_TZ)
            except ValueError:
                fail("日期不合法：%s 月 %s 日" % (month, day))
            if date < today - timedelta(days=1):
                date = date.replace(year=year + 1)
            work = work[:m.start()] + " " + work[m.end():]
        else:
            m = re.search(r"\b(\d{1,2})[-/](\d{1,2})\b", work)
            if m:
                month, day = int(m.group(1)), int(m.group(2))
                try:
                    date = datetime(today.year, month, day, tzinfo=CN_TZ)
                except ValueError:
                    fail("日期不合法：%s-%s" % (month, day))
                if date < today - timedelta(days=1):
                    date = date.replace(year=today.year + 1)
                work = work[:m.start()] + " " + work[m.end():]

    if repeat == "once" and date is None:
        fail("没听出是哪一天。请带上「今天 / 明天 / 后天 / 12月11日」这类时间词。")

    if hour is None:
        if evening_hint:
            hour, minute = 21, 0
        else:
            fail("没听出几点。请写成「下午3点」「9:30」「晚上8点」这样。")

    if evening_hint and hour is not None and hour < 12:
        hour += 12

    if repeat == "weekly" and weekday is None:
        weekday = datetime.now(CN_TZ).weekday()

    # ---- 拼出具体时刻 ----
    if repeat == "once":
        target = date.replace(hour=hour, minute=minute, second=0, microsecond=0)
    elif repeat == "weekly":
        base = today
        delta = (weekday - base.weekday()) % 7
        target = base + timedelta(days=delta)
        target = target.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target < datetime.now(CN_TZ):
            target += timedelta(days=7)
    elif repeat == "monthly":
        day = monthday or today.day
        target = today.replace(day=day, hour=hour, minute=minute, second=0, microsecond=0)
        if target.date() < today.date():
            month = today.month + 1
            year = today.year
            if month == 13:
                month, year = 1, year + 1
            while True:
                try:
                    target = target.replace(year=year, month=month)
                    break
                except ValueError:
                    day -= 1
                    target = target.replace(day=day)
    else:  # daily
        target = today.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target < datetime.now(CN_TZ):
            target += timedelta(days=1)

    # ---- 标题 ----
    title = re.sub(r"\s+", " ", work).strip(" ，,。.、!！?？~ ")
    for junk in ("提醒我", "提醒", "记一下", "记录一下", "帮我记", "帮我", "备忘", "记得"):
        title = title.replace(junk, "")
    title = re.sub(r"\s+", " ", title).strip(" ，,。.、!！?？~ ")
    if not title:
        fail("没听出要提醒你做什么，请在时间后面加上事情，例如「明天下午3点 交报告」。")

    return repeat, target, title


def main():
    text = os.environ.get("TEXT", "").strip()
    if not text:
        fail("内容是空的。请在输入框里写一句话，例如：明天下午3点交开题报告")

    repeat, target, title = parse(text)

    raw = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"reminders": []}
    items = raw.setdefault("reminders", [])

    now = datetime.now(CN_TZ)
    new_id = "r" + now.strftime("%Y%m%d%H%M%S")
    existing = {str(i.get("id")) for i in items}
    base_id, suffix = new_id, 2
    while new_id in existing:
        new_id = "%s-%d" % (base_id, suffix)
        suffix += 1

    items.insert(0, {
        "id": new_id,
        "title": title,
        "detail": "",
        "time": target.strftime(TIME_FMT),
        "repeat": repeat,
        "enabled": True,
    })
    FILE.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    label = {"once": "只提醒一次", "daily": "每天", "weekly": "每周", "monthly": "每月"}[repeat]
    weekday_name = "一二三四五六日"[target.weekday()]
    when = target.strftime("%Y年%m月%d日 %H:%M")
    if repeat == "daily":
        when = "每天 " + target.strftime("%H:%M")
    elif repeat == "weekly":
        when = "每周%s %s" % (weekday_name, target.strftime("%H:%M"))
    elif repeat == "monthly":
        when = "每月%s号 %s" % (target.day, target.strftime("%H:%M"))

    print("原文：%s" % text)
    print("理解：%s → %s（%s）" % (when, title, label))
    print("编号：%s" % new_id)

    # 回一条确认消息，让你立刻知道有没有被理解错
    try:
        from check_reminders import send_message
        content = (
            '<div style="font-family:-apple-system,sans-serif;line-height:1.8;">'
            '<p style="font-size:20px;font-weight:600;color:#2b6cb0;">\U0001F4DD \u5df2\u8bb0\u4e0b</p>'
            '<p style="color:#1f2329;font-size:17px;">%s</p>'
            '<p style="color:#4a5568;">%s \u00b7 %s</p>'
            '<p style="color:#a0aec0;font-size:12px;">\u5982\u679c\u7406\u89e3\u6709\u8bef\uff0c'
            '\u76f4\u63a5\u56de\u4e00\u53e5\u91cd\u65b0\u8bb0\u4e00\u6b21\u5c31\u884c\u3002</p>'
            '</div>'
        ) % (
            title.replace("<", "&lt;"),
            when,
            label,
        )
        ok, detail = send_message("已记下：" + title, content)
        print("确认消息：", "已发送" if ok else ("发送失败 " + str(detail)))
    except Exception as exc:                       # 确认消息失败不影响备忘本身
        print("确认消息发送异常（备忘已保存）：", exc)


if __name__ == "__main__":
    main()
