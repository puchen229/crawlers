#!/usr/bin/env python3
"""B 站热榜：科技区排行榜 + 全站热门。"""
from __future__ import annotations

from datetime import datetime

from common import acquire_lock, esc, fmt_num, get_json, load_config, setup_logging
from notify import is_dry_run, send_telegram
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


def fetch_all(cfg: dict) -> tuple[list[dict], list[dict]]:
    ranking = get_json(
        f"https://api.bilibili.com/x/web-interface/ranking/v2?rid={cfg.get('ranking_rid', 188)}&day=3",
        headers=HEADERS, log=log,
    )
    popular = get_json(
        "https://api.bilibili.com/x/web-interface/popular",
        headers=HEADERS, log=log,
    )
    return (
        parse_list(ranking, cfg["ranking_limit"], "科技区排行榜"),
        parse_list(popular, cfg["popular_limit"], "全站热门"),
    )


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    cfg = load_config()["video_trending"]
    ranking, popular = fetch_all(cfg)
    if not (ranking or popular):
        log.error("B 站两个接口均不可用，本次不推送")
        return 1

    seen = set(load_seen(NAME))
    used: set[str] = set()
    sections = []
    pushed: list[str] = []

    for title, videos in (("🔬 <b>科技区排行榜</b>", ranking), ("🔥 <b>全站热门</b>", popular)):
        fresh = [v for v in videos if v["bvid"] not in seen and v["bvid"] not in used]
        if not fresh:
            continue
        lines = [title]
        for idx, v in enumerate(fresh, 1):
            lines.append(f"{idx}. <b>{esc(v['title'])}</b>")
            lines.append(f"UP：{esc(v['owner'])} · 播放：{fmt_num(v['views'])}")
            lines.append(esc(v["url"]))
        sections.append("\n".join(lines))
        pushed.extend(v["bvid"] for v in fresh)
        used.update(v["bvid"] for v in fresh)

    if not sections:
        log.info("没有新视频，不推送")
        return 0

    message = (
        f"📺 <b>B 站热榜</b> · {datetime.now():%m-%d}\n"
        f"今日新上榜 {len(pushed)} 条\n\n" + "\n\n".join(sections)
    )
    ok = send_telegram(message)
    if ok:
        if is_dry_run():
            log.info("dry-run：%d 条消息已生成，不写入 seen", len(pushed))
        else:
            add_seen(NAME, pushed)
            log.info("推送完成：%d 条", len(pushed))
        return 0
    log.error("推送失败，本次不记入 seen")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
