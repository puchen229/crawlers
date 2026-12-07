"""公共工具：配置、HTTP 请求（UA/超时/重试/限速）、RSS 解析、文本清洗。"""
from __future__ import annotations

import html
import json
import logging
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

_config: dict | None = None
_session: requests.Session | None = None
_request_count = 0


def load_config() -> dict:
    global _config
    if _config is None:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            _config = json.load(f)
    return _config


def setup_logging(name: str) -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    return logging.getLogger(name)


def _get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
    return _session


def fetch(
    url: str,
    *,
    headers: dict | None = None,
    timeout: int | None = None,
    retries: int | None = None,
    log: logging.Logger | None = None,
) -> requests.Response | None:
    """GET 请求。失败重试一次；两次请求之间 sleep 1-2 秒。失败返回 None。"""
    global _request_count
    cfg = load_config().get("request", {})
    timeout = timeout or cfg.get("timeout", 15)
    retries = cfg.get("retries", 1) if retries is None else retries
    sleep_min = cfg.get("sleep_min", 1.0)
    sleep_max = cfg.get("sleep_max", 2.0)
    log = log or logging.getLogger("http")

    for attempt in range(retries + 1):
        if _request_count > 0:
            time.sleep(random.uniform(sleep_min, sleep_max))
        _request_count += 1
        try:
            resp = _get_session().get(url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            log.warning("请求失败（第 %d 次）%s：%s", attempt + 1, url, exc)
            if attempt < retries:
                time.sleep(2)
    return None


def get_json(url: str, *, headers: dict | None = None, log: logging.Logger | None = None):
    resp = fetch(url, headers=headers, log=log)
    if resp is None:
        return None
    try:
        return resp.json()
    except ValueError:
        if log:
            log.warning("返回不是合法 JSON：%s", url)
        return None


def clean_text(raw: str | None, limit: int = 160) -> str:
    """去 HTML 标签、压缩空白、截断。"""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def esc(text: str | None) -> str:
    return html.escape(text or "", quote=False)


def fmt_num(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "0"
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}亿"
    if n >= 10_000:
        return f"{n / 10_000:.1f}万"
    return f"{n:,}"


def parse_feed(content: bytes) -> list[dict]:
    """解析 RSS 2.0 / Atom，返回 [{title, link, summary}]，保持原始顺序。"""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []

    items: list[dict] = []
    channel = root.find("channel")
    if channel is not None:  # RSS 2.0
        for node in channel.findall("item"):
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            summary = node.findtext("description") or ""
            if not link:
                guid = (node.findtext("guid") or "").strip()
                if guid.startswith("http"):
                    link = guid
            if title and link:
                items.append({"title": title, "link": link, "summary": summary})
        return items

    # Atom
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for node in root.findall("a:entry", ns):
        title = (node.findtext("a:title", default="", namespaces=ns) or "").strip()
        link = ""
        for ln in node.findall("a:link", ns):
            if ln.get("rel") in (None, "alternate") and ln.get("href"):
                link = ln.get("href")
                break
        summary = node.findtext("a:summary", default="", namespaces=ns) or ""
        if title and link:
            items.append({"title": title, "link": link, "summary": summary})
    return items


def parse_hostloc(content: bytes, base_url: str) -> list[dict]:
    """解析 Discuz 版块列表；匿名被挡时返回空列表。"""
    soup = BeautifulSoup(content, "html.parser")
    items: list[dict] = []
    seen: set[str] = set()
    for a in soup.select('a[href*="viewthread"]'):
        title = a.get_text(" ", strip=True)
        href = a.get("href", "")
        if not title or len(title) < 4:
            continue
        link = urljoin(base_url, href)
        if link in seen:
            continue
        seen.add(link)
        items.append({"title": title, "link": link, "summary": ""})
    return items


def absolute(link: str, base: str) -> str:
    return urljoin(base, link)


def keyword_hit(text: str, keywords: list[str]) -> bool:
    """关键词匹配：英文按词边界（允许复数），中文按子串；避免 ai 命中 said/training。"""
    lowered = (text or "").lower()
    for kw in keywords:
        k = kw.lower().strip()
        if not k:
            continue
        if k == "ai" and "openai" in lowered:
            return True
        if re.fullmatch(r"[a-z0-9$]+", k):
            pattern = rf"(?<![a-z0-9]){re.escape(k)}(?:s)?(?![a-z0-9])"
            if re.search(pattern, lowered):
                return True
        elif k in lowered:
            return True
    return False
