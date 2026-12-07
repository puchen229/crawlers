"""已推送记录：每个爬虫一个 JSON 文件，最多保留 500 条，按加入顺序淘汰最旧的。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from common import DATA_DIR

MAX_SEEN = 500


def _path(name: str) -> Path:
    return DATA_DIR / f"{name}_seen.json"


def load_seen(name: str) -> list[str]:
    path = _path(name)
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [str(x) for x in data]
    except (OSError, ValueError):
        pass
    return []


def add_seen(name: str, keys: list[str]) -> None:
    """追加去重后的 key，并只保留最近 MAX_SEEN 条。"""
    if not keys:
        return
    current = load_seen(name)
    seen = set(current)
    for key in keys:
        if key and key not in seen:
            current.append(key)
            seen.add(key)
    current = current[-MAX_SEEN:]
    path = _path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=0)
    os.replace(tmp, path)
