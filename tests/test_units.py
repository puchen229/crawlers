"""keywords.py / notify.py / common.py 纯函数的单元测试。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from keywords import compile_keywords, hit
from notify import split_message
from common import fmt_num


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
