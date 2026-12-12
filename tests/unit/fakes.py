"""Shared test doubles for LangChain/LangGraph unit tests."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field


class ScriptedChatModel(BaseChatModel):
    """Deterministic `BaseChatModel` returning pre-scripted responses and recording every call."""

    responses: list[Any] = Field(default_factory=list)
    calls: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[Any] = Field(default_factory=list)
    tool_choice: str | None = None
    structured_schema: Any = None

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _next_response(self, messages: list[BaseMessage]) -> AIMessage:
        self.calls.append(list(messages))
        if not self.responses:
            raise AssertionError("ScriptedChatModel exhausted")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, AIMessage):
            return item
        if isinstance(item, BaseModel):
            return AIMessage(content=item.model_dump_json())
        return AIMessage(content=str(item))

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._next_response(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._next_response(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> ScriptedChatModel:
        self.bound_tools = list(tools)
        self.tool_choice = tool_choice
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        self.structured_schema = schema

        async def _acall(messages: list[BaseMessage], config: Any = None) -> Any:
            self.calls.append(list(messages))
            if not self.responses:
                raise AssertionError("ScriptedChatModel exhausted")
            item = self.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            if isinstance(schema, type) and issubclass(schema, BaseModel):
                if isinstance(item, schema):
                    return item
                if isinstance(item, AIMessage):
                    return schema.model_validate_json(str(item.content))
                if isinstance(item, dict):
                    return schema.model_validate(item)
                return schema.model_validate_json(str(item))
            return item

        def _call(messages: list[BaseMessage], config: Any = None) -> Any:
            self.calls.append(list(messages))
            if not self.responses:
                raise AssertionError("ScriptedChatModel exhausted")
            item = self.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            if isinstance(schema, type) and issubclass(schema, BaseModel):
                if isinstance(item, schema):
                    return item
                if isinstance(item, AIMessage):
                    return schema.model_validate_json(str(item.content))
                if isinstance(item, dict):
                    return schema.model_validate(item)
                return schema.model_validate_json(str(item))
            return item

        return RunnableLambda(_call, afunc=_acall)
