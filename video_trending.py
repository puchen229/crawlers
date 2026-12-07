#!/usr/bin/env python3
"""B 站热榜：科技区排行榜 + 全站热门 + 入站必刷（并发抓取）。"""
from __future__ import annotations

from datetime import datetime

import charts
from common import acquire_lock, esc, fetch_concurrent, fmt_num, get_json, load_config, setup_logging
from notify import is_dry_run, send_photo, send_telegram
from state import add_seen, load_seen

NAME = "video_trending"
log = setup_logging(NAME)

HEADERS = {"Referer": "https://www.bilibili.com"}


def parse_list(data, limit: int, label: str) -> list[dict]:
    if not isinstance(data, dict) or data.get("code") != 0:
        code = data.get("code") if isinstance(data, dict) else "N/A"
        log.warning("%s 接口返回异常（code=%s）", label, code)
        return []
    videos = []
    for v in (data.get("data") or {}).get("list") or []:
        bvid = v.get("bvid")
        title = (v.get("title") or "").strip()
        if not bvid or not title:
            continue
        videos.append({
            "bvid": bvid,
            "title": title,
            "owner": ((v.get("owner") or {}).get("name") or "未知UP主").strip(),
            "views": (v.get("stat") or {}).get("view", 0),
            "url": f"https://www.bilibili.com/video/{bvid}",
        })
        if len(videos) >= limit:
            break
    log.info("%s 获取 %d 条", label, len(videos))
    return videos


def fetch_all(cfg: dict) -> tuple[list[dict], list[dict], list[dict]]:
    results = fetch_concurrent([
        ("ranking", lambda: get_json(
            f"https://api.bilibili.com/x/web-interface/ranking/v2?rid={cfg.get('ranking_rid', 188)}&day=3",
            headers=HEADERS, rate_limit=False, log=log)),
        ("popular", lambda: get_json(
            "https://api.bilibili.com/x/web-interface/popular",
            headers=HEADERS, rate_limit=False, log=log)),
        ("precious", lambda: get_json(
            "https://api.bilibili.com/x/web-interface/popular/precious",
            headers=HEADERS, rate_limit=False, log=log)),
    ], workers=3)
    return (
        parse_list(results["ranking"], cfg["ranking_limit"], "科技区排行榜"),
        parse_list(results["popular"], cfg["popular_limit"], "全站热门"),
        parse_list(results["precious"], cfg.get("precious_limit", 10), "入站必刷"),
    )


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    root_cfg = load_config()
    cfg = root_cfg["video_trending"]
    ranking, popular, precious = fetch_all(cfg)
    if not (ranking or popular or precious):
        log.error("B 站三个接口均不可用，本次不推送")
        return 1

    seen = set(load_seen(NAME))
    used: set[str] = set()
    sections: list[str] = []
    buttons: list[dict] = []
    pushed_counts: list[tuple[str, int]] = []

    for label, emoji, videos in (
        ("科技区排行榜", "🔬", ranking),
        ("全站热门", "🔥", popular),
        ("入站必刷", "⭐", precious),
    ):
        fresh = [v for v in videos if v["bvid"] not in seen and v["bvid"] not in used]
        if not fresh:
            continue
        lines = [f"{emoji} <b>{label}</b>"]
        for idx, v in enumerate(fresh, 1):
            lines.append(f"{idx}. <b>{esc(v['title'])}</b>")
            lines.append(f"UP：{esc(v['owner'])} · 播放：{fmt_num(v['views'])}")
            buttons.append({"text": v["title"][:40], "url": v["url"]})
        sections.append("\n".join(lines))
        pushed_counts.append((label, len(fresh)))
        used.update(v["bvid"] for v in fresh)

    if not sections:
        log.info("没有新视频，不推送")
        return 0

    total = sum(n for _, n in pushed_counts)
    message = (
        f"📺 <b>B 站热榜</b> · {datetime.now():%m-%d}\n"
        f"今日新上榜 {total} 条（链接在下方按钮）\n\n" + "\n\n".join(sections)
    )
    ok = send_telegram(message, buttons=buttons[:16])
    if ok:
        if is_dry_run():
            log.info("dry-run：%d 条消息已生成，不写入 seen", total)
        else:
            add_seen(NAME, [b["url"] for b in buttons])
            log.info("推送完成：%d 条", total)
        if root_cfg.get("charts", True):
            png = charts.render_bar_chart(
                "B 站热榜推送统计", pushed_counts, color="#ec4899",
            )
            if png:
                send_photo(png, "本次 B 站各板块推送条数")
        return 0
    log.error("推送失败，本次不记入 seen")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
