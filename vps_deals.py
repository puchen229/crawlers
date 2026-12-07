#!/usr/bin/env python3
"""VPS 优惠监控：RSS/论坛聚合，关键词过滤后推送新条目。"""
from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from common import (
    acquire_lock,
    clean_text,
    esc,
    fetch,
    load_config,
    parse_feed,
    parse_hostloc,
    setup_logging,
)
from keywords import compile_keywords, hit
from notify import is_dry_run, send_telegram
from state import add_seen, load_seen

NAME = "vps_deals"
log = setup_logging(NAME)


def normalize_link(link: str) -> str:
    parts = urlsplit(link.strip())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def collect(cfg: dict) -> tuple[list[dict], int]:
    items: list[dict] = []
    failed = 0
    for src in cfg["sources"]:
        name, url, kind = src["name"], src["url"], src.get("type", "rss")
        resp = fetch(url, log=log)
        if resp is None:
            failed += 1
            log.warning("[%s] 请求失败，跳过", name)
            continue

        if kind == "html":
            found = parse_hostloc(resp.content, url)
            if not found:
                log.warning("[%s] 未解析到帖子（匿名访问可能受限），跳过", name)
                failed += 1
                continue
        else:
            found = parse_feed(resp.content)
            if not found:
                log.warning("[%s] 未解析到 RSS 条目（可能已改版或返回错误页），跳过", name)
                failed += 1
                continue

        for item in found:
            item["source"] = name
        items.extend(found)
        log.info("[%s] 获取 %d 条", name, len(found))
    return items, failed


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    cfg = load_config()["vps_deals"]
    pattern = compile_keywords(cfg["keywords"])
    limit = cfg.get("max_items_per_run", 15)

    items, failed = collect(cfg)
    if not items:
        log.error("所有数据源均不可用（失败 %d 个），本次不推送", failed)
        return 1

    seen = set(load_seen(NAME))
    picked: list[dict] = []
    picked_links: set[str] = set()
    for item in items:
        link = normalize_link(item["link"])
        if link in seen or link in picked_links:
            continue
        blob = f"{item['title']} {clean_text(item.get('summary'), 400)}"
        if not hit(blob, pattern):
            continue
        item["link"] = link
        item["summary"] = clean_text(item.get("summary"), 140)
        picked.append(item)
        picked_links.add(link)
        if len(picked) >= limit:
            break

    log.info("抓取 %d 条，命中未推送 %d 条（本次上限 %d）", len(items), len(picked), limit)
    if not picked:
        log.info("没有新内容，不推送")
        return 0

    lines = [
        f"🖥 <b>VPS 优惠监控</b> · {datetime.now():%m-%d %H:%M}",
        f"发现 <b>{len(picked)}</b> 条新内容",
        "",
    ]
    for idx, item in enumerate(picked, 1):
        lines.append(f"{idx}. <b>{esc(item['title'])}</b>")
        lines.append(esc(item["link"]))
        if item["summary"]:
            lines.append(esc(item["summary"]))
        lines.append("")

    ok = send_telegram("\n".join(lines).strip())
    if ok:
        if is_dry_run():
            log.info("dry-run：%d 条消息已生成，不写入 seen（配置 token 后首次运行会正常推送）", len(picked))
        else:
            add_seen(NAME, [item["link"] for item in picked])
            log.info("推送完成：%d 条", len(picked))
        return 0
    log.error("推送失败，本次条目不记入 seen，下次会重试")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
