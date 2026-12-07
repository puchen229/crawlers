#!/usr/bin/env python3
"""AI/科技资讯：Hacker News + arXiv + 机器之心，汇总一次推送。"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime

from common import clean_text, esc, fetch, get_json, load_config, parse_feed, setup_logging
from notify import is_dry_run, send_telegram
from state import add_seen, load_seen

NAME = "ai_news"
log = setup_logging(NAME)


def build_keyword_pattern(keywords: list[str]) -> re.Pattern:
    """英文按词边界匹配，避免 ai 命中 said/training；允许复数与 open-source 变体。"""
    parts = []
    for kw in keywords:
        k = kw.lower()
        if k == "ai":
            parts.append(r"\bai\b|openai")
        elif k == "open source":
            parts.append(r"open[\s-]?source")
        else:
            parts.append(rf"\b{re.escape(k)}(?:s)?\b")
    return re.compile("|".join(parts), re.IGNORECASE)


def fetch_hn(cfg: dict, pattern: re.Pattern) -> list[dict]:
    ids = get_json("https://hacker-news.firebaseio.com/v0/topstories.json", log=log)
    if not isinstance(ids, list) or not ids:
        log.warning("HN topstories 获取失败，跳过")
        return []

    picked = []
    for i, item_id in enumerate(ids[: cfg["hn_top_n"]], 1):
        item = get_json(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json", log=log)
        if not item or item.get("type") != "story" or item.get("dead"):
            continue
        title = item.get("title") or ""
        if not pattern.search(title):
            continue
        picked.append({
            "title": title,
            "link": f"https://news.ycombinator.com/item?id={item_id}",
            "score": item.get("score", 0),
        })
        if i % 10 == 0:
            log.info("HN 已检查 %d/%d", i, min(cfg["hn_top_n"], len(ids)))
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
    resp = fetch(url, log=log)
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


def fetch_jqzx(cfg: dict) -> list[dict]:
    resp = fetch("https://www.jiqizhixin.com/rss", log=log)
    if resp is None:
        log.warning("机器之心请求失败，跳过")
        return []
    items = parse_feed(resp.content)
    if not items:
        log.warning("机器之心 RSS 已失效（重定向到网页），跳过")
        return []
    log.info("机器之心获取 %d 条", len(items))
    return [
        {"title": clean_text(i["title"], 200), "link": i["link"]}
        for i in items[: cfg["jqzx_limit"]]
    ]


def main() -> int:
    cfg = load_config()["ai_news"]
    pattern = build_keyword_pattern(cfg["keywords"])

    hn = fetch_hn(cfg, pattern)
    arxiv = fetch_arxiv(cfg)
    jqzx = fetch_jqzx(cfg)

    if not (hn or arxiv or jqzx):
        log.error("三个来源均不可用，本次不推送")
        return 1

    seen = set(load_seen(NAME))
    sections = []
    pushed: list[str] = []
    for title, items in (("🧠 <b>Hacker News</b>", hn), ("📄 <b>arXiv 最新论文</b>", arxiv), ("🇨🇳 <b>机器之心</b>", jqzx)):
        fresh = [i for i in items if i["link"] not in seen]
        if not fresh:
            continue
        lines = [title]
        for idx, item in enumerate(fresh, 1):
            score = f"（▲ {item['score']}）" if "score" in item else ""
            lines.append(f"{idx}. {esc(item['title'])}{score}")
            lines.append(esc(item["link"]))
        sections.append("\n".join(lines))
        pushed.extend(i["link"] for i in fresh)

    if not sections:
        log.info("没有新内容，不推送")
        return 0

    header = f"📰 <b>AI 与科技资讯</b> · {datetime.now():%m-%d}\n今日精选 {len(pushed)} 条"
    message = header + "\n\n" + "\n\n".join(sections)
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
