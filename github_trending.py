#!/usr/bin/env python3
"""GitHub 热门项目：Search API 优先，失败时解析 github.com/trending。"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

import charts
from common import acquire_lock, esc, fetch, fmt_num, get_json, load_config, setup_logging
from keywords import compile_keywords, hit
from notify import is_dry_run, send_photo, send_telegram
from state import add_seen, load_seen

NAME = "github_trending"
log = setup_logging(NAME)


def is_ai(repo: dict, pattern: re.Pattern) -> bool:
    return hit(f"{repo['full_name']} {repo.get('description') or ''}", pattern)


def from_api(cfg: dict) -> list[dict]:
    since = (date.today() - timedelta(days=1)).isoformat()
    url = (
        "https://api.github.com/search/repositories"
        f"?q=created:%3E{since}+stars:%3E{cfg['min_stars']}"
        f"&sort=stars&order=desc&per_page={cfg['per_page']}"
    )
    data = get_json(
        url,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        log=log,
    )
    if not data or "items" not in data:
        log.warning("GitHub Search API 失败，改用 trending 页面")
        return []

    repos = []
    for item in data["items"]:
        repos.append({
            "full_name": item.get("full_name", ""),
            "url": item.get("html_url", ""),
            "stars": item.get("stargazers_count", 0),
            "description": (item.get("description") or "").strip(),
        })
    log.info("Search API 返回 %d 个仓库（created:>%s）", len(repos), since)
    return repos


def from_trending() -> list[dict]:
    resp = fetch("https://github.com/trending?since=daily", log=log)
    if resp is None:
        return []
    soup = BeautifulSoup(resp.content, "html.parser")
    repos = []
    for article in soup.select("article.Box-row"):
        link = article.select_one("h2 a[href]")
        if not link:
            continue
        full_name = link.get("href", "").strip("/")
        desc = article.select_one("p")
        star_tag = article.select_one('a[href$="/stargazers"]')
        stars = 0
        if star_tag:
            digits = re.sub(r"[^\d]", "", star_tag.get_text())
            stars = int(digits) if digits else 0
        repos.append({
            "full_name": full_name,
            "url": f"https://github.com/{full_name}",
            "stars": stars,
            "description": desc.get_text(" ", strip=True) if desc else "",
        })
    log.info("Trending 页面解析到 %d 个仓库", len(repos))
    return repos


def block(repo: dict, idx: int) -> list[str]:
    lines = [f"{idx}. <b>{esc(repo['full_name'])}</b> · ⭐ {fmt_num(repo['stars'])}"]
    if repo["description"]:
        lines.append(esc(repo["description"]))
    lines.append(esc(repo["url"]))
    lines.append("")
    return lines


def main() -> int:
    if not acquire_lock(NAME):
        log.warning("已有实例在运行，本次退出")
        return 0

    cfg = load_config()["github_trending"]
    ai_pattern = compile_keywords(cfg["ai_keywords"])
    repos = from_api(cfg) or from_trending()
    if not repos:
        log.error("Search API 与 Trending 页面均不可用，本次不推送")
        return 1

    seen = set(load_seen(NAME))
    fresh = [r for r in repos if r["full_name"] and r["full_name"] not in seen]
    if not fresh:
        log.info("没有新仓库，不推送")
        return 0

    ai_repos = [r for r in fresh if is_ai(r, ai_pattern)][: cfg["ai_limit"]]
    overall = [r for r in fresh if r not in ai_repos][: cfg["overall_limit"]]

    lines = [
        f"🔥 <b>GitHub 热门项目</b> · {datetime.now():%m-%d}",
        f"口径：昨天以来新建、star &gt; {cfg['min_stars']}（链接在下方按钮）",
        "",
        "🤖 <b>AI 相关</b>",
    ]
    buttons: list[dict] = []
    if ai_repos:
        for i, repo in enumerate(ai_repos, 1):
            lines.append(f"{i}. <b>{esc(repo['full_name'])}</b> · ⭐ {fmt_num(repo['stars'])}")
            if repo["description"]:
                lines.append(esc(repo["description"]))
            buttons.append({"text": repo["full_name"][:40], "url": repo["url"]})
    else:
        lines.extend(["今日无 AI 相关新项目", ""])

    lines.append("📈 <b>总榜</b>")
    for i, repo in enumerate(overall, 1):
        lines.append(f"{i}. <b>{esc(repo['full_name'])}</b> · ⭐ {fmt_num(repo['stars'])}")
        if repo["description"]:
            lines.append(esc(repo["description"]))
        buttons.append({"text": repo["full_name"][:40], "url": repo["url"]})

    pushed = ai_repos + overall
    ok = send_telegram("\n".join(lines).strip(), buttons=buttons[:16])
    if ok:
        if is_dry_run():
            log.info("dry-run：AI %d 条、总榜 %d 条已生成，不写入 seen", len(ai_repos), len(overall))
        else:
            add_seen(NAME, [r["full_name"] for r in pushed])
            log.info("推送完成：AI %d 条，总榜 %d 条", len(ai_repos), len(overall))
        root_cfg = load_config()
        if root_cfg.get("charts", True):
            png = charts.render_bar_chart(
                "GitHub 热门推送统计",
                [("AI 相关", len(ai_repos)), ("总榜", len(overall))],
                color="#f59e0b",
            )
            if png:
                send_photo(png, "本次 GitHub 热门推送条数")
        return 0
    log.error("推送失败，本次不记入 seen")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
