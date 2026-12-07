#!/usr/bin/env python3
"""AI/科技资讯：Hacker News + arXiv + 量子位 + Solidot，并发抓取，汇总一次推送。

- HN 优先走 Algolia front_page API（一次请求），失败回退 Firebase topstories
- 各来源并发抓取；公共 API 不限速（rate_limit=False）
- 链接转为 Telegram inline 按钮，消息更紧凑
- 推送后附带一张来源条数统计图（Pillow 未安装时自动跳过）
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime

from charts import render_bar_chart
from common import (
    acquire_lock,
    clean_text,
    esc,
    fetch,
    fetch_concurrent,
    get_json,
    load_config,
    parse_feed,
    setup_logging,
)
from keywords import compile_keywords, hit
from notify import is_dry_run, send_photo, send_telegram
from state import add_seen, load_seen

NAME = "ai_news"
log = setup_logging(NAME)


def fetch_hn(cfg: dict, pattern: re.Pattern) -> list[dict]:
    """Hacker News：Algolia front_page 优先，回退 Firebase topstories。"""
    items = _hn_front_page(cfg, pattern)
    if items:
        return items
    log.warning("Algolia front_page 失败，回退 Firebase topstories")
    return _hn_topstories(cfg, pattern)


def _hn_front_page(cfg: dict, pattern: re.Pattern) -> list[dict]:
    data = get_json(
        "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=50",
        rate_limit=False, log=log,
    )
    if not isinstance(data, dict) or not data.get("hits"):
        return []
    picked = []
    for item in data["hits"]:
        title = (item.get("title") or "").strip()
        if not title or not hit(title, pattern):
            continue
        picked.append({
            "title": title,
            "link": f"https://news.ycombinator.com/item?id={item['objectID']}",
            "score": item.get("points", 0),
        })
    picked.sort(key=lambda x: x["score"], reverse=True)
    result = picked[: cfg["hn_limit"]]
    log.info("HN front_page 命中 %d 条，取前 %d", len(picked), len(result))
    return result


def _hn_topstories(cfg: dict, pattern: re.Pattern) -> list[dict]:
    ids = get_json("https://hacker-news.firebaseio.com/v0/topstories.json",
                   rate_limit=False, log=log)
    if not isinstance(ids, list) or not ids:
        log.warning("HN topstories 获取失败，跳过")
        return []

    def _item(i: int, item_id):
        return get_json(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json",
                        rate_limit=False, log=log)

    details = fetch_concurrent(
        [(str(i), lambda i=i, iid=item_id: _item(i, iid))
         for i, item_id in enumerate(ids[: cfg["hn_top_n"]], 1)],
        workers=5,
    )
    picked = []
    for i in sorted(details, key=int):
        item = details[i]
        if not item or item.get("type") != "story" or item.get("dead"):
            continue
        title = item.get("title") or ""
        if not hit(title, pattern):
            continue
        picked.append({
            "title": title,
            "link": f"https://news.ycombinator.com/item?id={ids[int(i) - 1]}",
            "score": item.get("score", 0),
        })
    picked.sort(key=lambda x: x["score"], reverse=True)
    result = picked[: cfg["hn_limit"]]
    log.info("HN 命中 %d 条，取前 %d", len(picked), len(result))
    return result


def fetch_arxiv(cfg: dict) -> list[dict]:
    url = (
        "https://export.arxiv.org/api/query"
        "?search_query=cat:cs.AI+OR+cat:cs.CL+OR+cat:cs.CV"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={cfg['arxiv_limit'] * 2}"
    )
    resp = fetch(url, rate_limit=False, log=log)
    if resp is None:
        log.warning("arXiv 请求失败，跳过")
        return []
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError:
        log.warning("arXiv 返回无法解析，跳过")
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    papers = []
    for entry in root.findall("a:entry", ns):
        title = clean_text(entry.findtext("a:title", default="", namespaces=ns), 200)
        link = entry.findtext("a:id", default="", namespaces=ns).strip()
        if title and link:
            papers.append({"title": title, "link": link.replace("http://", "https://", 1)})
        if len(papers) >= cfg["arxiv_limit"]:
            break
    log.info("arXiv 获取 %d 篇", len(papers))
    return papers


def fetch_qbitai(cfg: dict) -> list[dict]:
    resp = fetch("https://www.qbitai.com/feed", log=log)
    if resp is None:
        log.warning("量子位请求失败，跳过")
        return []
    items = parse_feed(resp.content)
    if not items:
        log.warning("量子位 RSS 未解析到条目，跳过")
        return []
    log.info("量子位获取 %d 条", len(items))
    # 兼容旧配置里的 jqzx_limit（机器之心时代的键名）
    limit = cfg.get("qbitai_limit", cfg.get("jqzx_limit", 5))
    return [{"title": clean_text(i["title"], 200), "link": i["link"]} for i in items[:limit]]


def fetch_solidot(cfg: dict) -> list[dict]:
    resp = fetch("https://www.solidot.org/index.rss", log=log)
    if resp is None:
        log.warning("Solidot 请求失败，跳过")
        return []
    items = parse_feed(resp.content)
    if not items:
        log.warning("Solidot RSS 未解析到条目，跳过")
        return []
    log.info("Solidot 获取 %d 条", len(items))
    return [
        {"title": clean_text(i["title"], 200), "link": i["link"]}
        for i in items[: cfg.get("solidot_limit", 5)]
    ]


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    root_cfg = load_config()
    cfg = root_cfg["ai_news"]
    pattern = compile_keywords(cfg["keywords"])

    results = fetch_concurrent([
        ("hn", lambda: fetch_hn(cfg, pattern)),
        ("arxiv", lambda: fetch_arxiv(cfg)),
        ("solidot", lambda: fetch_solidot(cfg)),
        ("qbitai", lambda: fetch_qbitai(cfg)),
    ], workers=4)
    hn = results["hn"] or []
    arxiv = results["arxiv"] or []
    solidot = results["solidot"] or []
    qbitai = results["qbitai"] or []

    if not (hn or arxiv or solidot or qbitai):
        log.error("四个来源均不可用，本次不推送")
        return 1

    seen = set(load_seen(NAME))
    sections: list[str] = []
    buttons: list[dict] = []
    pushed_counts: list[tuple[str, int]] = []
    for label, emoji, items in (
        ("Hacker News", "🧠", hn),
        ("arXiv 最新论文", "📄", arxiv),
        ("量子位", "🤖", qbitai),
        ("Solidot", "🛰", solidot),
    ):
        fresh = [i for i in items if i["link"] not in seen]
        if not fresh:
            continue
        lines = [f"{emoji} <b>{label}</b>"]
        for idx, item in enumerate(fresh, 1):
            score = f"（▲ {item['score']}）" if "score" in item else ""
            lines.append(f"{idx}. {esc(item['title'])}{score}")
            buttons.append({"text": item["title"][:40], "url": item["link"]})
        sections.append("\n".join(lines))
        pushed_counts.append((label, len(fresh)))

    if not sections:
        log.info("没有新内容，不推送")
        return 0

    total = sum(n for _, n in pushed_counts)
    header = f"📰 <b>AI 与科技资讯</b> · {datetime.now():%m-%d}\n今日精选 {total} 条（链接在下方按钮）"
    message = header + "\n\n" + "\n\n".join(sections)

    ok = send_telegram(message, buttons=buttons[:16])
    if ok:
        if is_dry_run():
            log.info("dry-run：%d 条消息已生成，不写入 seen", total)
        else:
            add_seen(NAME, [b["url"] for b in buttons])
            log.info("推送完成：%d 条", total)
        # 统计图（best-effort）
        if root_cfg.get("charts", True):
            png = render_bar_chart("AI 资讯推送统计", pushed_counts)
            if png:
                send_photo(png, "本次 AI 资讯各来源推送条数")
        return 0
    log.error("推送失败，本次不记入 seen")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
