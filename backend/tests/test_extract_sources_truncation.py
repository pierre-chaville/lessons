"""Source extraction: an output cut at max_tokens fails clearly instead of losing sources."""

import asyncio
import importlib

import pytest
from langchain_core.messages import AIMessage

es = importlib.import_module("app.services.sources.extraction")

PARAGRAPHS = [
    es.EditedParagraphInput(paragraph_number=3, text="Rashi explique..."),
    es.EditedParagraphInput(paragraph_number=4, text="La Guemara dit..."),
]


class _FakeLLM:
    def __init__(self, message: AIMessage) -> None:
        self.message = message
        self.calls = 0

    async def ainvoke(self, _prompt):
        self.calls += 1
        return self.message


def test_truncated_output_raises_without_retry() -> None:
    llm = _FakeLLM(
        AIMessage(
            content='[{"p":3,"t":"Commentaire","e":"Rashi expl',
            response_metadata={"finish_reason": "length"},
            usage_metadata={
                "input_tokens": 10, "output_tokens": 4000, "total_tokens": 4010,
                "output_token_details": {"reasoning": 2500},
            },
        )
    )
    with pytest.raises(es.SourceExtractionTruncatedError, match=r"4000 output tokens, 2500 of them reasoning.*paragraphs 3-4"):
        asyncio.run(es.extract_sources_from_paragraphs_with_retry(PARAGRAPHS, llm, "Extrais"))
    assert llm.calls == 1


def test_complete_output_is_parsed() -> None:
    llm = _FakeLLM(
        AIMessage(
            content='[{"p":3,"t":"Commentaire","w":"Rashi","e":"Rashi explique","c":0.9}]',
            response_metadata={"finish_reason": "stop"},
        )
    )
    sources = asyncio.run(es.extract_sources_from_paragraphs_with_retry(PARAGRAPHS, llm, "Extrais"))
    assert [(s.paragraph_number, s.work) for s in sources] == [(3, "Rashi")]
