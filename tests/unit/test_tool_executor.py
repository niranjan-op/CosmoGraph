from __future__ import annotations

import pytest
from langchain_core.tools import StructuredTool

from src.kc.modules.chat.tools import execute_tool_calls


def _echo_tool(calls: list[dict]) -> StructuredTool:
    async def echo(text: str) -> str:
        calls.append({"text": text})
        return f"echo:{text}"

    return StructuredTool.from_function(coroutine=echo, name="echo", description="echo")


@pytest.mark.asyncio
async def test_executor_returns_terminal_args_and_skips_execution() -> None:
    ran: list[dict] = []
    traces: list[dict] = []
    counter = iter(range(1, 10))

    async def emit(step: dict) -> None:
        traces.append(step)

    msgs, terminal = await execute_tool_calls(
        [
            {"id": "c1", "name": "echo", "args": {"text": "hi"}},
            {"id": "c2", "name": "submit_findings", "args": '{"summary": "done"}'},
            {"id": "c3", "name": "submit_findings_bad", "args": "not json"},
        ],
        tools_by_name={"echo": _echo_tool(ran)},
        emit_trace=emit,
        step_counter=lambda: next(counter),
        terminal_tools={"submit_findings", "submit_findings_bad"},
    )

    assert ran == [{"text": "hi"}]
    assert terminal == [("c2", "submit_findings", {"summary": "done"})]
    assert [(m.tool_call_id, m.status) for m in msgs] == [("c1", "success"), ("c3", "error")]
    assert msgs[0].content == "echo:hi"
    assert msgs[1].content.startswith("TOOL_ERROR: invalid JSON tool arguments")
    assert [t["id"] for t in traces] == ["tr-tool-1", "tr-tool-1"]


@pytest.mark.asyncio
async def test_executor_preserves_duplicate_terminal_call_ids() -> None:
    msgs, terminal = await execute_tool_calls(
        [
            {"id": "t1", "name": "submit_answer", "args": {"answer": "first"}},
            {"id": "t2", "name": "submit_answer", "args": {"answer": "second"}},
        ],
        tools_by_name={},
        emit_trace=None,
        step_counter=lambda: 1,
        terminal_tools={"submit_answer"},
    )

    assert msgs == []
    assert terminal == [
        ("t1", "submit_answer", {"answer": "first"}),
        ("t2", "submit_answer", {"answer": "second"}),
    ]


@pytest.mark.asyncio
async def test_executor_unknown_tool_error_message() -> None:
    msgs, terminal = await execute_tool_calls(
        [{"id": "c1", "name": "nope", "args": {}}],
        tools_by_name={},
        emit_trace=None,
        step_counter=lambda: 1,
        terminal_tools=set(),
    )

    assert terminal == []
    assert msgs[0].status == "error"
    assert msgs[0].content == "TOOL_ERROR: unknown tool 'nope'"
