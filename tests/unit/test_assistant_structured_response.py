from unittest.mock import AsyncMock, Mock

import pytest
from botocore.exceptions import ClientError
from langchain_core.messages import AIMessage
from pydantic import TypeAdapter

from ui.backend.services.assistant_grounding import MalformedAssistantToolResponse
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.assistant_structured_response import (
    request_structured_response,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def rejected_tool():
    return ClientError(
        {
            "Error": {
                "Code": "ModelErrorException",
                "Message": "Model produced invalid sequence as part of ToolUse.",
            }
        },
        "Converse",
    )


def _model(*responses):
    model = Mock()
    invoke = AsyncMock(side_effect=responses)
    model.bind_tools.return_value.ainvoke = invoke
    return model, invoke


async def _request(model, force_tool_choice=True):
    return await request_structured_response(
        model,
        "Select relevant excerpts.",
        "Select from excerpts 1 and 2.",
        [],
        {},
        TypeAdapter(list[int]),
        assistant_prompt_templates.get_template("assistant_research_request.j2"),
        force_tool_choice=force_tool_choice,
    )


_UNFORCED_INSTRUCTION = (
    "Give the requested JSON only by calling the submit_result tool, once. "
    "Put the JSON value in the tool's result argument. "
    "Do not write the JSON as text."
)


def _result(value):
    return AIMessage(
        content="",
        tool_calls=[{"name": "submit_result", "args": {"result": value}, "id": "tool"}],
    )


@pytest.mark.asyncio
async def test_request_when_model_can_be_forced_then_names_the_result_tool():
    model, _ = _model(_result([2]))

    assert await _request(model) == [2]
    assert model.bind_tools.call_args.kwargs == {"tool_choice": "submit_result"}


@pytest.mark.asyncio
async def test_request_when_model_refuses_forced_tool_choice_then_none_is_sent():
    model, invoke = _model(_result([2]))

    assert await _request(model, force_tool_choice=False) == [2]
    assert model.bind_tools.call_args.kwargs == {}
    # The model is told to call the tool, before and after the request.
    system, request = invoke.await_args.args[0]
    assert system.content.endswith(_UNFORCED_INSTRUCTION)
    assert request.content == (
        "Select from excerpts 1 and 2.\n\n" + _UNFORCED_INSTRUCTION
    )


@pytest.mark.asyncio
async def test_request_when_model_can_be_forced_then_request_is_left_as_written():
    model, invoke = _model(_result([2]))

    assert await _request(model) == [2]
    system, request = invoke.await_args.args[0]
    assert system.content.endswith(
        "Call submit_result once. Put the requested JSON value in its result argument."
    )
    assert request.content == "Select from excerpts 1 and 2."


@pytest.mark.asyncio
async def test_request_when_unforced_reply_is_an_object_then_names_the_arguments():
    from ui.backend.services.assistant_research_plan import FOLLOW_UP

    reply = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_result",
                "args": {"queries": ["clinic opening hours"], "reason": "gap"},
                "id": "tool",
            }
        ],
    )
    model, invoke = _model(reply)

    plan = await request_structured_response(
        model,
        "Plan the next search.",
        "Plan.",
        [],
        {},
        FOLLOW_UP,
        assistant_prompt_templates.get_template("assistant_research_request.j2"),
        force_tool_choice=False,
    )

    assert plan.queries == ["clinic opening hours"]
    assert (
        "Put the JSON in the tool's arguments." in invoke.await_args.args[0][-1].content
    )


@pytest.mark.asyncio
async def test_request_when_unforced_model_answers_in_text_then_asks_again():
    model, invoke = _model(AIMessage(content="[2]"), _result([2]))

    assert await _request(model, force_tool_choice=False) == [2]
    assert invoke.await_count == 2
    correction = invoke.await_args.args[0][-1].content
    assert "expected_one_result_tool_call" in correction
    assert correction.endswith(_UNFORCED_INSTRUCTION)


@pytest.mark.asyncio
async def test_bedrock_rejected_tool_use_gets_the_format_correction(rejected_tool):
    corrected = AIMessage(
        content="",
        tool_calls=[{"name": "submit_result", "args": {"result": [2]}, "id": "tool"}],
    )
    model, invoke = _model(rejected_tool, corrected)

    assert await _request(model) == [2]
    assert invoke.await_count == 2
    assert "malformed_tool_use" in invoke.await_args.args[0][-1].content


@pytest.mark.asyncio
async def test_bedrock_rejects_tool_use_twice_then_reports_malformed_tool_call(
    rejected_tool,
):
    model, invoke = _model(rejected_tool, rejected_tool)

    with pytest.raises(MalformedAssistantToolResponse):
        await _request(model)

    assert invoke.await_count == 2


@pytest.mark.asyncio
async def test_bedrock_malformed_tool_stop_then_reports_malformed_tool_call():
    rejected = AIMessage(
        content="", response_metadata={"stopReason": "malformed_tool_use"}
    )
    model, invoke = _model(rejected, rejected)

    with pytest.raises(MalformedAssistantToolResponse):
        await _request(model)

    assert invoke.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["ModelErrorException", "AccessDeniedException"])
async def test_other_bedrock_errors_keep_the_provider_error(code):
    error = ClientError(
        {"Error": {"Code": code, "Message": "Other provider failure."}}, "Converse"
    )
    model, invoke = _model(error)

    with pytest.raises(ClientError) as failure:
        await _request(model)

    assert failure.value is error
    invoke.assert_awaited_once()


def test_a_rejected_duplicate_plan_explains_what_the_model_must_change():
    from ui.backend.services.assistant_research_plan import StreamPlan
    from ui.backend.services.assistant_structured_response import _result_errors

    duplicate = {"topic": "Hours", "query": "Clinic opening hours"}
    response = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_result",
                "id": "plan",
                "args": {"streams": [duplicate, duplicate], "geographic_scope": ""},
            }
        ],
    )
    _, errors = _result_errors(response, TypeAdapter(StreamPlan), False)
    assert any("distinct" in message for _, message in errors)
