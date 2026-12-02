"""Tests for the ScriptedChatModel test double."""
from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from tests.unit.fakes import ScriptedChatModel


async def test_scripted_model_returns_in_order_and_records_calls():
    tool_msg = AIMessage(
        content="",
        tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "call_1"}],
    )
    final_msg = AIMessage(content="Quota is 50/day.")
    model = ScriptedChatModel(responses=[tool_msg, final_msg])

    bound = model.bind_tools([{"name": "search"}])
    assert bound is model
    assert len(model.bound_tools) == 1

    r1 = await model.ainvoke([HumanMessage(content="What is the quota?")])
    r2 = await model.ainvoke([HumanMessage(content="Summarize")])

    assert r1.tool_calls == [{"name": "search", "args": {"query": "quota"}, "id": "call_1", "type": "tool_call"}]
    assert r2.content == "Quota is 50/day."
    assert len(model.calls) == 2
    assert model.calls[0][0].content == "What is the quota?"
    assert model.calls[1][0].content == "Summarize"

    with pytest.raises(AssertionError, match="ScriptedChatModel exhausted"):
        await model.ainvoke([HumanMessage(content="extra")])
