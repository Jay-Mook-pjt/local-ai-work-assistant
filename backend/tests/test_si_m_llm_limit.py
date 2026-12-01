"""SI-M: an AI chat answer has an output limit (the load test saw one answer generate ~21,000 tokens for 15 minutes while
every other question waited). Meeting analysis keeps having none (a merge legitimately needs 10k+ tokens)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.agents.chat_orchestrator import ChatAnswer
from app.agents.llm_schemas import FinalMinutes
from app.config import get_settings
from app.services import llm_service

GOOD = {"meeting_summary": "요약", "discussion_items": [], "decisions": [], "action_items": [], "open_issues": [], "next_meeting_checks": []}


def ollama(content: str, done_reason: str = "stop"):
    seen = []

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": content}, "done_reason": done_reason, "eval_count": 40,
                                         "eval_duration": 2_000_000_000, "prompt_eval_count": 300, "load_duration": 0})

    return httpx.MockTransport(handler), seen


def test_chat_answers_are_limited():
    t, seen = ollama(json.dumps({"answer": "네 [S1]", "general_knowledge": "", "insufficient": False}, ensure_ascii=False))
    result, _ = llm_service.chat_json(system="s", user="u", schema=ChatAnswer, purpose="chat", transport=t)
    assert result.answer == "네 [S1]"
    assert seen[0]["options"]["num_predict"] == get_settings().chat_max_output_tokens == 2048


@pytest.mark.parametrize("purpose", ["single", "merge", "chunk 1/3", "report", "risk_summary", ""])
def test_other_calls_keep_no_limit(purpose):
    t, seen = ollama(json.dumps(GOOD, ensure_ascii=False), done_reason="length")  # even a "length" stop is not judged there
    llm_service.chat_json(system="s", user="u", schema=FinalMinutes, purpose=purpose, transport=t)
    assert "num_predict" not in seen[0]["options"]


def test_a_cut_off_chat_answer_fails_once_without_retrying():
    t, seen = ollama('{"answer": "같은 말 같은 말 같은 말', done_reason="length")
    with pytest.raises(llm_service.LLMError, match="2048토큰을 넘어 중단"):
        llm_service.chat_json(system="s", user="u", schema=ChatAnswer, purpose="chat", retries=1, transport=t)
    assert len(seen) == 1  # the retry would only run into the same limit again
    log = (get_settings().log_dir / "llm_calls.log").read_text(encoding="utf-8").strip().splitlines()[-1]
    assert json.loads(log)["error"] == "output limit 2048"

