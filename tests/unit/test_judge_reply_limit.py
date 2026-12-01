"""The judge's answer length is a setting, and words around its JSON are ignored."""

import pytest
from langchain_core.messages import AIMessage

import pipeline.db
import utils.llm_factory
from ui.backend.services import judge_reply, test_runner


def _config(monkeypatch, application):
    monkeypatch.setattr(pipeline.db, "get_application_config", lambda: application)


class _FakeLLM:
    def __init__(self, reply):
        self.reply = reply

    async def ainvoke(self, _messages, config=None):
        return AIMessage(content=self.reply)


@pytest.mark.unit
class TestJudgeMaxTokens:
    def test_judge_max_tokens_when_unset_then_default(self, monkeypatch):
        _config(monkeypatch, {})
        assert judge_reply.judge_max_tokens() == judge_reply.JUDGE_MAX_TOKENS_DEFAULT

    def test_judge_max_tokens_when_set_then_used(self, monkeypatch):
        _config(monkeypatch, {"judge": {"max_tokens": 6000}})
        assert judge_reply.judge_max_tokens() == 6000

    @pytest.mark.parametrize("value", [0, -5, "900", True, 1.5, None])
    def test_judge_max_tokens_when_invalid_then_raises(self, monkeypatch, value):
        _config(monkeypatch, {"judge": {"max_tokens": value}})
        with pytest.raises(ValueError, match="application.judge.max_tokens"):
            judge_reply.judge_max_tokens()


@pytest.mark.unit
class TestLeadingJson:
    def test_leading_json_when_text_follows_then_object_only(self):
        reply = '{"score": 1, "reason": "Meets it."}\n\nThe section meets every requirement.'
        assert judge_reply.leading_json(reply) == '{"score": 1, "reason": "Meets it."}'

    def test_leading_json_when_text_precedes_then_object_only(self):
        reply = 'Here is my verdict:\n{"negatives": [], "positives": ["Clear."]}'
        assert (
            judge_reply.leading_json(reply)
            == '{"negatives": [], "positives": ["Clear."]}'
        )

    def test_leading_json_when_braces_inside_strings_then_whole_object(self):
        reply = '{"reason": "Uses {braces} and \\"quotes\\"", "score": 0.5} trailing'
        assert judge_reply.leading_json(reply) == (
            '{"reason": "Uses {braces} and \\"quotes\\"", "score": 0.5}'
        )

    def test_leading_json_when_no_object_then_unchanged(self):
        assert judge_reply.leading_json("Score: 0.8") == "Score: 0.8"

    def test_leading_json_when_object_cut_off_then_unchanged(self):
        cut = '{\n  "negatives": [\n    "The instructions require 2-4'
        assert judge_reply.leading_json(cut) == cut


@pytest.mark.unit
class TestJudgeCall:
    @pytest.mark.asyncio
    async def test_judge_call_when_text_follows_json_then_returns_object_with_limit(
        self, monkeypatch
    ):
        _config(monkeypatch, {"judge": {"max_tokens": 5000}})
        seen = {}

        def fake_get_llm(model=None, temperature=None, max_tokens=None, **_kw):
            seen.update(model=model, temperature=temperature, max_tokens=max_tokens)
            return _FakeLLM(
                '```json\n{"reason": "The section is clear.", "score": 1}\n```\n'
                "All requirements are satisfied."
            )

        monkeypatch.setattr(utils.llm_factory, "get_llm", fake_get_llm)
        reply, _usage = await test_runner._judge_call("Grade this.", "grader")
        assert reply == '{"reason": "The section is clear.", "score": 1}'
        assert seen == {"model": "grader", "temperature": 0.0, "max_tokens": 5000}

    @pytest.mark.asyncio
    async def test_judge_call_when_limit_invalid_then_raises_before_calling(
        self, monkeypatch
    ):
        _config(monkeypatch, {"judge": {"max_tokens": 0}})

        def fail_get_llm(**_kw):
            raise AssertionError("the model must not be called")

        monkeypatch.setattr(utils.llm_factory, "get_llm", fail_get_llm)
        with pytest.raises(ValueError, match="application.judge.max_tokens"):
            await test_runner._judge_call("Grade this.", "grader")
