"""公共工具：配置、HTTP 请求（UA/超时/重试/限速）、RSS 解析、文本清洗、单实例锁。"""
from __future__ import annotations

import fcntl
import html
import json
import logging
import random
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from logging.handlers import RotatingFileHandler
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
_thread_local = threading.local()
_request_count = 0


def load_config() -> dict:
    global _config
    if _config is None:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            _config = json.load(f)
    return _config


def setup_logging(name: str) -> logging.Logger:
    """stdout 输出（cron 重定向可用），同时写入 logs/<name>.log 并按 5MB×3 轮转。"""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    root.handlers.clear()
    root.addHandler(logging.StreamHandler(sys.stdout))
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(LOG_DIR / f"{name}.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass  # 日志目录不可写时退回仅 stdout
    return logging.getLogger(name)


def _get_session() -> requests.Session:
    """线程内复用 session；并发抓取时每个线程独立一个，避免共享状态竞争。"""
    s = getattr(_thread_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
        _thread_local.session = s
    return s


def fetch(
    url: str,
    *,
    headers: dict | None = None,
    timeout: int | None = None,
    retries: int | None = None,
    rate_limit: bool = True,
    log: logging.Logger | None = None,
) -> requests.Response | None:
    """GET 请求。失败重试一次；限速开启时两次请求之间 sleep 1-2 秒。失败返回 None。

    rate_limit=False 用于公共 API（Firebase / Algolia / GitHub API 等，无反爬限制），
    可显著缩短抓取耗时。
    """
    global _request_count
    cfg = load_config().get("request", {})
    timeout = timeout or cfg.get("timeout", 15)
    retries = cfg.get("retries", 1) if retries is None else retries
    sleep_min = cfg.get("sleep_min", 1.0)
    sleep_max = cfg.get("sleep_max", 2.0)
    log = log or logging.getLogger("http")

    for attempt in range(retries + 1):
        if rate_limit and _request_count > 0:
            time.sleep(random.uniform(sleep_min, sleep_max))
        _request_count += 1
        try:
            resp = _get_session().get(url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            log.warning("请求失败（第 %d 次）%s：%s", attempt + 1, url, exc)
            # 4xx 是客户端错误（404/403 等），重试不会成功，直接放弃
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and 400 <= status < 500:
                break
            if attempt < retries:
                time.sleep(2)
    return None


def get_json(url: str, *, headers: dict | None = None, rate_limit: bool = True,
             log: logging.Logger | None = None):
    resp = fetch(url, headers=headers, rate_limit=rate_limit, log=log)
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
    """解析 RSS 2.0 / Atom / RDF (RSS 1.0)，返回 [{title, link, summary}]，保持原始顺序。"""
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

    # RDF (RSS 1.0)，如 Solidot：item 直接挂在根节点下
    if root.tag.endswith("RDF"):
        ns = {"r": "http://purl.org/rss/1.0/"}
        for node in root.findall("r:item", ns):
            title = (node.findtext("r:title", default="", namespaces=ns) or "").strip()
            link = (node.findtext("r:link", default="", namespaces=ns) or "").strip()
            summary = node.findtext("r:description", default="", namespaces=ns) or ""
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


def fetch_concurrent(jobs: list[tuple[str, callable]], *, workers: int = 4) -> dict:
    """并发执行多个抓取任务。

    jobs: [(key, fn)]，fn 是无参可调用（内部自行调用 fetch）。
    返回 {key: 结果}；异常的 key 结果为 None，不会中断其他任务。
    """
    results: dict = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fn): key for key, fn in jobs}
        for fut in as_completed(futures):
            key = futures[fut]
            try:
                results[key] = fut.result()
            except Exception:
                results[key] = None
    return results


_lock_files: dict[str, object] = {}


def acquire_lock(name: str) -> bool:
    """进程级单实例锁（cron 防重入）。拿到锁返回 True 并持有到进程退出。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(DATA_DIR / f"{name}.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return False
    _lock_files[name] = fh  # 保持引用，防止文件句柄被 GC 释放锁
    return True
