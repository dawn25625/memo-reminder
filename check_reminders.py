#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""备忘提醒：检查到期事项，通过 PushPlus（微信）推送。

用法：
  python check_reminders.py            正常检查并推送（GitHub Actions 用这个）
  python check_reminders.py --dry-run  只打印将要发送的内容，不推送、不写状态
  python check_reminders.py --test     发一条测试消息，验证推送通道

环境变量（二选一，PushPlus 优先）：
  PUSHPLUS_TOKEN   PushPlus 的令牌（pushplus.plus「一对一推送」页面复制）
  WXPUSHER_SPT     WxPusher 的 SPT（备用通道）
"""

import argparse
import html
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REMINDERS_FILE = BASE_DIR / "reminders.json"
STATE_FILE = BASE_DIR / "state.json"

CN_TZ = timezone(timedelta(hours=8))
PUSHPLUS_API = "https://www.pushplus.plus/send"
WXPUSHER_API = "https://wxpusher.zjiecode.com/api/send/message/simple-push"
TIME_FMT = "%Y-%m-%d %H:%M"
LATE_LIMIT = timedelta(hours=24)          # 单次提醒超过这么久还没发出，就不再补发
VALID_REPEAT = ("once", "daily", "weekly", "monthly")


def now_cn():
    return datetime.now(CN_TZ)


def parse_time(text):
    return datetime.strptime(str(text).strip(), TIME_FMT).replace(tzinfo=CN_TZ)


def latest_occurrence(item, now):
    """返回该提醒「最近一次应当触发」的时刻；无法计算时返回 None。"""
    repeat = str(item.get("repeat") or "once").strip().lower()
    if repeat not in VALID_REPEAT:
        raise ValueError("repeat 只能是 once / daily / weekly / monthly，当前是 %r" % repeat)
    base = parse_time(item["time"])
    if repeat == "once":
        return base

    def at(target_month, target_year):
        day = base.day
        while day >= 1:
            try:
                return datetime(target_year, target_month, day, base.hour, base.minute, tzinfo=CN_TZ)
            except ValueError:
                day -= 1
        return None

    if repeat == "daily":
        occ = now.replace(hour=base.hour, minute=base.minute, second=0, microsecond=0)
        return occ if occ <= now else occ - timedelta(days=1)

    if repeat == "weekly":
        occ = now.replace(hour=base.hour, minute=base.minute, second=0, microsecond=0)
        occ -= timedelta(days=(occ.weekday() - base.weekday()) % 7)
        return occ if occ <= now else occ - timedelta(days=7)

    # monthly
    occ = at(now.month, now.year)
    if occ is None or occ > now:
        month = now.month - 1
        year = now.year
        if month == 0:
            month, year = 12, year - 1
        occ = at(month, year)
    return occ


def human_late(delta):
    minutes = int(delta.total_seconds() // 60)
    if minutes < 60:
        return "%d 分钟" % minutes
    hours = minutes // 60
    if hours < 24:
        return "%d 小时" % hours
    return "%d 天" % (hours // 24)


def build_html(item, occ, late_text=None):
    title = html.escape(str(item.get("title") or "备忘提醒"))
    when = occ.strftime("%Y-%m-%d %H:%M")
    parts = [
        '<div style="font-family:-apple-system,BlinkMacSystemFont,Helvetica Neue,sans-serif;'
        'line-height:1.8;color:#1f2329;">',
        '<p style="margin:0 0 14px;font-size:22px;font-weight:600;color:#b7791f;">'
        '\u23f0 %s</p>' % title,
        '<p style="margin:0 0 8px;color:#4a5568;">\u8ba1\u5212\u65f6\u95f4\uff1a%s</p>' % when,
    ]
    if late_text:
        parts.append('<p style="margin:0 0 8px;color:#c05621;">\u5ef6\u8fdf %s \u9001\u8fbe</p>' % late_text)
    detail = item.get("detail")
    if detail:
        parts.append('<p style="margin:0 0 8px;color:#4a5568;">\u5907\u6ce8\uff1a%s</p>'
                     % html.escape(str(detail)))
    parts.append('<p style="margin:16px 0 0;color:#a0aec0;font-size:12px;">'
                 '\u6765\u81ea\u4f60\u7684\u5907\u5fd8\u63d0\u9192</p>')
    parts.append('</div>')
    return "".join(parts)


def brief(item, occ):
    text = "%s \u00b7 %s" % (item.get("title") or "备忘提醒", occ.strftime("%m-%d %H:%M"))
    return text[:100]


def _post(url, payload):
    """统一 POST，网络抖动时重试一次，返回 (ok, 结果或错误描述)。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_err = ""
    for _ in range(2):
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return True, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_err = "HTTP %s" % exc.code
        except Exception as exc:
            last_err = str(exc)
    return False, last_err


def send_message(title, content_html):
    """按已配置的通道发送一条消息，返回 (是否成功, 说明)。"""
    token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if token:
        ok, res = _post(PUSHPLUS_API, {
            "token": token,
            "title": title,
            "content": content_html,
            "template": "html",
        })
        if not ok:
            return False, res
        return res.get("code") == 200, "code=%s msg=%s" % (res.get("code"), res.get("msg"))

    spt = os.environ.get("WXPUSHER_SPT", "").strip()
    if spt:
        ok, res = _post(WXPUSHER_API, {
            "spt": spt,
            "content": content_html,
            "summary": title,
            "contentType": 2,
        })
        if not ok:
            return False, res
        return res.get("code") == 1000, "code=%s msg=%s" % (res.get("code"), res.get("msg"))

    return False, "既没有 PUSHPLUS_TOKEN 也没有 WXPUSHER_SPT"


def has_channel():
    return bool(os.environ.get("PUSHPLUS_TOKEN", "").strip()
                or os.environ.get("WXPUSHER_SPT", "").strip())


def load_json(path, default):
    if not path.exists():
        return default, None
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh), None
    except json.JSONDecodeError as exc:
        return default, "%s 不是合法 JSON（第 %d 行）：%s" % (path.name, exc.lineno, exc.msg)


def load_reminders():
    raw, err = load_json(REMINDERS_FILE, {"reminders": []})
    if err:
        return [], err
    if isinstance(raw, list):
        raw = {"reminders": raw}
    items = raw.get("reminders") or []
    if not isinstance(items, list):
        return [], "reminders 必须是数组"
    return items, None


def load_state():
    state, err = load_json(STATE_FILE, {"sent": {}})
    if err:
        state = {"sent": {}}
    if not isinstance(state.get("sent"), dict):
        state["sent"] = {}
    return state


def save_state(state):
    tmp = STATE_FILE.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    tmp.replace(STATE_FILE)


def save_reminders(items):
    tmp = REMINDERS_FILE.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump({"reminders": items}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    tmp.replace(REMINDERS_FILE)


def run_check(dry_run):
    if not dry_run and not has_channel():
        print("[错误] 没有配置推送令牌（PUSHPLUS_TOKEN 或 WXPUSHER_SPT）。")
        return 1

    items, err = load_reminders()
    if err:
        print("[错误] %s" % err)
        return 1

    state = load_state()
    sent_map = state["sent"]
    now = now_cn()
    print("检查时间：%s（北京时间）" % now.strftime("%Y-%m-%d %H:%M:%S"))
    print("共 %d 条备忘" % len(items))

    failures = 0
    pushed = 0
    disabled = []
    for index, item in enumerate(items):
        if item.get("enabled") is False:
            continue
        key = str(item.get("id") or ("index-%d" % index))
        title = item.get("title") or "备忘提醒"
        try:
            occ = latest_occurrence(item, now)
        except (KeyError, ValueError) as exc:
            print("[跳过] %s：%s" % (title, exc))
            continue
        if occ is None:
            print("[跳过] %s：无法计算提醒时间" % title)
            continue
        if occ > now:
            continue                       # 还没到时间

        mark = occ.isoformat()
        last = sent_map.get(key)
        if last and last >= mark:
            continue

        late = now - occ
        if late > LATE_LIMIT:
            sent_map[key] = mark
            print("[过期] %s（%s，已超过 %s，不再补发）" % (title, occ.strftime(TIME_FMT), human_late(late)))
            continue

        late_text = human_late(late) if late >= timedelta(minutes=10) else None
        content = build_html(item, occ, late_text)
        summary = brief(item, occ)

        if dry_run:
            print("[待发] %s -> %s" % (key, summary))
            pushed += 1
            continue

        ok, detail = send_message(summary, content)
        if ok:
            sent_map[key] = mark
            pushed += 1
            print("[已发] %s -> %s" % (key, summary))
            if str(item.get("repeat") or "once").strip().lower() == "once":
                item["enabled"] = False          # 一次性提醒发完自动关闭，避免清单堆积
                item["sentAt"] = mark
                disabled.append(key)
        else:
            failures += 1
            print("[失败] %s：%s" % (key, detail))

    if not dry_run and pushed:
        save_state(state)
    if not dry_run and disabled:
        save_reminders(items)
        print("已自动关闭 %d 条一次性提醒：%s" % (len(disabled), ", ".join(disabled)))

    print("本次推送 %d 条，失败 %d 条" % (pushed, failures))
    return 1 if failures else 0


def run_test():
    if not has_channel():
        print("[错误] 没有配置推送令牌。")
        return 1
    content = (
        '<div style="font-family:-apple-system,sans-serif;line-height:1.8;">'
        '<p style="font-size:20px;font-weight:600;color:#b7791f;">\u2705 \u63a8\u9001\u901a\u9053\u5df2\u6253\u901a</p>'
        '<p style="color:#4a5568;">\u4ee5\u540e\u4f60\u7684\u5907\u5fd8\u5230\u70b9\u4f1a\u50cf\u8fd9\u6837\u53d1\u5230\u5fae\u4fe1\u3002</p>'
        '<p style="color:#a0aec0;font-size:12px;">\u6765\u81ea\u4f60\u7684\u5907\u5fd8\u63d0\u9192</p>'
        '</div>'
    )
    ok, detail = send_message("\u63a8\u9001\u901a\u9053\u6d4b\u8bd5", content)
    print("结果：", "成功" if ok else "失败", "|", detail)
    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="只打印，不推送")
    parser.add_argument("--test", action="store_true", help="发送测试消息")
    args = parser.parse_args()
    if args.test:
        sys.exit(run_test())
    sys.exit(run_check(args.dry_run))


if __name__ == "__main__":
    main()
