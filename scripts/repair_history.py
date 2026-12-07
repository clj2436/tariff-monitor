#!/usr/bin/env python3
"""一次性修复：清理被假下架灌满的 history.json。

背景
----
旧版 build_data.py 用 (prev_hist + changes)[-150:] 截取历史，而 diff_rows
产出顺序固定为「新增 → 修改 → 下架」。当某一轮出现海量下架（采样噪声导致
的假下架），末尾 150 条会全是下架，新增/修改被整批挤出窗口，网页「变化历史」
和统计因此严重失真（mobile 曾 150 条全下架，其中 130 条的下架日期还在 2037 年，
即资费仍在售）。

本脚本做两件事：
1. 过滤掉明确的假下架：note_full 里「下架日期」晚于脚本运行日期的记录；
2. 用 build_data.cap_history 按三类保底重采样，保证新增/修改/下架都有代表。

用法
----
    # 预览（不写文件）
    python3 scripts/repair_history.py --out data

    # 实际写回
    python3 scripts/repair_history.py --out data --write

注意
----
* 只处理 build_data.py 生成的「扁平数组」格式 history.json；
  pipeline 生成的按板块字典格式会跳过。
* 这是数据修复，不改动 items/latest。修复后需提升网页 CACHE_VER 让浏览器
  重新拉取 history（缓存签名只看 latest.json，history 变更不会自动触发重拉）。
"""
import argparse
import json
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_data as b  # noqa: E402  （复用 cap_history）

OPS = ["mobile", "telecom", "unicom", "gb", "unicom-sichuan",
       "mobile-focus", "telecom-focus", "unicom-focus", "gb-focus"]
TODAY = date.today().isoformat()
# 下架日期写成 2030 年及以后的，几乎可以断定是在售资费的「有效期截止日」，
# 被误当成下架。留一个缓冲，避免误伤真正已过期的下架。
FUTURE_YEAR = int(TODAY[:4]) + 1


def is_false_offline(h):
    """下架记录的公示「下架日期」还在未来 => 假下架（资费其实仍在售）。

    线上真实例子：mobile 150 条下架里 130 条 offDate=2037年1月1日；
    unicom-focus 150 条下架 offDate 全是 2029-12-31。这些都是接口采样噪声
    把仍在售的资费误判成「本轮下架」。

    日期来源有两处，任一命中即判定：
    * details.offDate（结构化字段，如 2029-12-31 / 2037年1月1日）
    * note_full 里的「下架日期：YYYY年M月D日」
    """
    if h.get("kind") != "下架":
        return False
    dates = []
    off = (h.get("details") or {}).get("offDate")
    if off:
        m = re.search(r"(\d{4})", str(off))
        if m:
            dates.append(int(m.group(1)))
    text = (h.get("note_full") or h.get("note") or "")
    for m in re.finditer(r"下架日期[：:]\s*(\d{4})年", text):
        dates.append(int(m.group(1)))
    return any(y >= FUTURE_YEAR for y in dates)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data", help="数据根目录（默认 data）")
    ap.add_argument("--write", action="store_true", help="实际写回；不给则只预览")
    args = ap.parse_args()

    for op in OPS:
        p = os.path.join(args.out, "ops", op, "history.json")
        if not os.path.exists(p):
            continue
        try:
            hist = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            print(f"[跳过] {p}: 读取失败 {e}")
            continue
        if not isinstance(hist, list):
            print(f"[跳过] {p}: 非扁平数组格式（pipeline 产物）")
            continue
        if not hist:
            print(f"[跳过] {p}: 空历史")
            continue

        before = len(hist)
        bad = [h for h in hist if is_false_offline(h)]
        kept = [h for h in hist if not is_false_offline(h)]
        fixed = b.cap_history(kept, [], limit=150)
        print(f"[{op:<16}] {before:>4} 条 → 剔除假下架 {len(bad):>4} 条 → 重采样 {len(fixed):>4} 条"
              f"  {dict(__import__('collections').Counter(x.get('kind') for x in fixed))}")
        if args.write:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(fixed, f, ensure_ascii=False, separators=(",", ":"))

    if not args.write:
        print("\n以上为预览。确认无误后加 --write 实际写回。")
    else:
        print("\n已写回。请提升网页 CACHE_VER 并推送，让浏览器重新拉取 history。")


if __name__ == "__main__":
    main()
