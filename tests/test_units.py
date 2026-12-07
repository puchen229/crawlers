"""keywords.py / notify.py / common.py 纯函数的单元测试。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from keywords import build, compile_keywords, hit
from notify import _reply_markup, split_message
from common import fmt_num, parse_feed


# ---------- keywords ----------
class TestKeywords:
    def setup_method(self):
        self.pattern = compile_keywords(["ai", "llm", "香港", "$5"])

    def test_ai_word_boundary(self):
        assert hit("OpenAI releases new model", self.pattern)
        assert hit("AI is booming", self.pattern)
        assert not hit("said something", self.pattern)
        assert not hit("training data", self.pattern)

    def test_llm_plural(self):
        assert hit("best LLMs of 2024", self.pattern)

    def test_chinese_substring(self):
        assert hit("香港VPS大促销", self.pattern)

    def test_dollar(self):
        assert hit("only $5/month", self.pattern)
        assert not hit("price is $55", self.pattern)

    def test_empty_keywords_never_match(self):
        assert not hit("anything", compile_keywords([]))

    def test_open_source_variants(self):
        pattern = compile_keywords(["open source"])
        assert hit("an open source project", pattern)
        assert hit("Open-Source tool", pattern)
        assert hit("opensource", pattern)


class TestExclude:
    def test_exclude_blocks_match(self):
        pattern, exclude = build(["优惠"], ["游戏"])
        assert hit("VPS 优惠大促销", pattern, exclude)
        assert not hit("游戏服务器优惠", pattern, exclude)

    def test_exclude_none(self):
        pattern, exclude = build(["vps"], None)
        assert exclude is None
        assert hit("cheap vps deal", pattern, exclude)


class TestRdfFeed:
    def test_parse_solidot_rdf(self):
        rdf = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns="http://purl.org/rss/1.0/">
  <channel><title>Solidot</title></channel>
  <item><title>标题一</title><link>https://www.solidot.org/story?a=1</link>
    <description>摘要</description></item>
  <item><title>标题二</title><link>https://www.solidot.org/story?a=2</link></item>
</rdf:RDF>""".encode("utf-8")
        items = parse_feed(rdf)
        assert len(items) == 2
        assert items[0]["title"] == "标题一"
        assert items[0]["link"].startswith("https://")


class TestReplyMarkup:
    def test_buttons_structure(self):
        buttons = [{"text": f"n{i}", "url": f"https://x.com/{i}"} for i in range(5)]
        markup = _reply_markup(buttons)
        assert markup["inline_keyboard"][0][0]["text"] == "n0"
        assert markup["inline_keyboard"][0][0]["url"] == "https://x.com/0"
        assert len(markup["inline_keyboard"]) == 3  # 5 个按钮按 2 列分 3 行

    def test_buttons_capped_at_16(self):
        buttons = [{"text": "x", "url": "https://x.com"} for _ in range(20)]
        markup = _reply_markup(buttons)
        total = sum(len(r) for r in markup["inline_keyboard"])
        assert total == 16

    def test_none(self):
        assert _reply_markup(None) is None


# ---------- notify ----------
class TestSplitMessage:
    def test_short_message_unchanged(self):
        assert split_message("hello") == ["hello"]

    def test_line_break_split(self):
        text = "\n".join(["a" * 50] * 200)
        chunks = split_message(text, limit=100)
        assert all(len(c) <= 100 for c in chunks)
        assert sum(len(c) for c in chunks) >= len(text) - len(chunks) + 1

    def test_overlong_single_line_hard_split(self):
        chunks = split_message("x" * 250, limit=100)
        assert chunks == ["x" * 100, "x" * 100, "x" * 50]


# ---------- common ----------
class TestFmtNum:
    def test_plain(self):
        assert fmt_num(123) == "123"
        assert fmt_num(9999) == "9,999"

    def test_wan(self):
        assert fmt_num(20000) == "2.0万"

    def test_invalid(self):
        assert fmt_num(None) == "0"
        assert fmt_num("abc") == "0"
