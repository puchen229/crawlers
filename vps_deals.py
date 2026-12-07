#!/usr/bin/env python3
"""VPS 优惠监控：RSS/论坛聚合（并发抓取），关键词过滤（支持排除词）后推送新条目。"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

import charts
from common import (
    acquire_lock,
    clean_text,
    esc,
    fetch,
    fetch_concurrent,
    load_config,
    parse_feed,
    parse_hostloc,
    setup_logging,
)
from keywords import build, hit
from notify import is_dry_run, send_photo, send_telegram
from state import add_seen, load_seen

NAME = "vps_deals"
log = setup_logging(NAME)


def normalize_link(link: str) -> str:
    parts = urlsplit(link.strip())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def _fetch_source(src: dict) -> tuple[list[dict], str | None]:
    """抓取并解析单个数据源，返回 (items, 错误说明)。"""
    name, url, kind = src["name"], src["url"], src.get("type", "rss")
    resp = fetch(url, log=log)
    if resp is None:
        return [], f"[{name}] 请求失败"
    if kind == "html":
        found = parse_hostloc(resp.content, url)
        if not found:
            return [], f"[{name}] 未解析到帖子（匿名访问可能受限）"
    else:
        found = parse_feed(resp.content)
        if not found:
            return [], f"[{name}] 未解析到 RSS 条目（可能已改版）"
    for item in found:
        item["source"] = name
    log.info("[%s] 获取 %d 条", name, len(found))
    return found, None


def collect(cfg: dict) -> tuple[list[dict], int]:
    jobs = [(src["name"], lambda s=src: _fetch_source(s)) for src in cfg["sources"]]
    results = fetch_concurrent(jobs, workers=4)
    items: list[dict] = []
    failed = 0
    for name, (found, err) in results.items():
        if err:
            failed += 1
            log.warning("%s，跳过", err)
            continue
        items.extend(found)
    return items, failed


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    root_cfg = load_config()
    cfg = root_cfg["vps_deals"]
    pattern, exclude = build(cfg["keywords"], cfg.get("exclude_keywords"))
    limit = cfg.get("max_items_per_run", 15)

    items, failed = collect(cfg)
    if not items:
        log.error("所有数据源均不可用（失败 %d 个），本次不推送", failed)
        return 1

    seen = set(load_seen(NAME))
    picked: list[dict] = []
    picked_links: set[str] = set()
    source_counts: dict[str, int] = {}
    for item in items:
        link = normalize_link(item["link"])
        if link in seen or link in picked_links:
            continue
        blob = f"{item['title']} {clean_text(item.get('summary'), 400)}"
        if not hit(blob, pattern, exclude):
            continue
        item["link"] = link
        item["summary"] = clean_text(item.get("summary"), 140)
        picked.append(item)
        source_counts[item["source"]] = source_counts.get(item["source"], 0) + 1
        picked_links.add(link)
        if len(picked) >= limit:
            break

    log.info("抓取 %d 条，命中未推送 %d 条（本次上限 %d）", len(items), len(picked), limit)
    if not picked:
        log.info("没有新内容，不推送")
        return 0

    lines = [
        f"🖥 <b>VPS 优惠监控</b> · {datetime.now():%m-%d %H:%M}",
        f"发现 <b>{len(picked)}</b> 条新内容（链接在下方按钮）",
        "",
    ]
    buttons: list[dict] = []
    for idx, item in enumerate(picked, 1):
        lines.append(f"{idx}. <b>{esc(item['title'])}</b>（{esc(item['source'])}）")
        if item["summary"]:
            lines.append(esc(item["summary"]))
        buttons.append({"text": item["title"][:40], "url": item["link"]})
    lines.append("")

    ok = send_telegram("\n".join(lines).strip(), buttons=buttons[:16])
    if ok:
        if is_dry_run():
            log.info("dry-run：%d 条消息已生成，不写入 seen", len(picked))
        else:
            add_seen(NAME, [item["link"] for item in picked])
            log.info("推送完成：%d 条", len(picked))
        if root_cfg.get("charts", True) and source_counts:
            png = charts.render_bar_chart(
                "VPS 优惠命中统计（按来源）",
                sorted(source_counts.items(), key=lambda x: -x[1]),
                color="#16a34a",
            )
            if png:
                send_photo(png, "本次命中条目按来源分布")
        return 0
    log.error("推送失败，本次条目不记入 seen，下次会重试")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
