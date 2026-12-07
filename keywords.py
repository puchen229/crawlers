"""统一关键词匹配：中文按子串、英文按词边界（允许复数）、特殊词别名。

原先 common.keyword_hit 与 ai_news.build_keyword_pattern 是两套行为略有差异的
实现（open source / ai 的特判各写一遍），现统一到这里，各爬虫共用一个编译结果。
"""
from __future__ import annotations

import re


def compile_keywords(keywords: list[str] | None) -> re.Pattern:
    """把关键词列表编译成一个正则。

    规则：
    - ``ai``   -> ``\\bai\\b|openai``（避免命中 said/training，同时覆盖 openai）
    - ``open source`` -> ``open[\\s-]?source``（覆盖 open-source / opensource 变体）
    - 纯英文/数字/$ -> 词边界匹配，允许复数 s
    - 其他（中文等）-> 子串匹配
    """
    parts: list[str] = []
    for kw in keywords or []:
        k = (kw or "").lower().strip()
        if not k:
            continue
        if k == "ai":
            parts.append(r"\bai\b|openai")
        elif k == "open source":
            parts.append(r"open[\s-]?source")
        elif re.fullmatch(r"[a-z0-9$]+", k):
            parts.append(rf"(?<![a-z0-9]){re.escape(k)}(?:s)?(?![a-z0-9])")
        else:
            parts.append(re.escape(k))
    if not parts:
        return re.compile(r"(?!x)x")  # 永不匹配
    return re.compile("|".join(parts), re.IGNORECASE)


def hit(text: str | None, pattern: re.Pattern) -> bool:
    """判断文本是否命中已编译的关键词正则。"""
    return bool((text or "") and pattern.search(text))
