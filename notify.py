"""Telegram 推送。token 为空时进入 dry-run：只打印，不发请求。"""
from __future__ import annotations

import logging
import os
import time

import requests

from common import load_config

log = logging.getLogger("notify")

TELEGRAM_LIMIT = 4096
SAFE_LIMIT = 4000  # 留余量，按行切分


def _credentials() -> tuple[str, str]:
    cfg = load_config()
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or cfg.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or cfg.get("TELEGRAM_CHAT_ID") or "").strip()
    return token, chat_id


def split_message(text: str, limit: int = SAFE_LIMIT) -> list[str]:
    """按行切分，保证每段不超过 limit；单行超长时硬切。"""
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def is_dry_run() -> bool:
    token, chat_id = _credentials()
    return not token or not chat_id


def send_telegram(text: str) -> bool:
    """发送消息。返回是否成功（dry-run 视为成功）。"""
    token, chat_id = _credentials()
    chunks = split_message(text)

    if not token or not chat_id:
        print("[DRY-RUN] 未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID，以下消息未发送：")
        for i, chunk in enumerate(chunks, 1):
            print(f"---------- 第 {i}/{len(chunks)} 段 ----------")
            print(chunk)
        print("---------- DRY-RUN 结束 ----------")
        return True

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok = True
    for i, chunk in enumerate(chunks, 1):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        sent = False
        for attempt in range(2):
            try:
                resp = requests.post(url, json=payload, timeout=15)
                data = resp.json()
                if resp.ok and data.get("ok"):
                    sent = True
                    break
                log.error("Telegram 拒绝第 %d 段：HTTP %s %s", i, resp.status_code, data)
                if resp.status_code == 429:
                    time.sleep(min(int(data.get("parameters", {}).get("retry_after", 3)), 10))
            except (requests.RequestException, ValueError) as exc:
                log.error("Telegram 发送异常（第 %d 段，第 %d 次）：%s", i, attempt + 1, exc)
                time.sleep(2)
        if not sent:
            ok = False
    return ok
