import json
from unittest.mock import AsyncMock, Mock

import pytest
from botocore.exceptions import ClientError
from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field, TypeAdapter

from ui.backend.services import assistant_research_plan as research_plans
from ui.backend.services.assistant_grounding import (
    BRIEF_PROSE_CHECK,
    InvalidAssistantResponse,
    MalformedAssistantToolResponse,
    _citation_check_schema,
)
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.assistant_structured_response import (
    _tool_parameters,
    request_structured_response,
)
from ui.backend.services.brief_evidence_selection import _EVIDENCE_SELECTION
from ui.backend.services.brief_excerpt_citations import _MATCHES
from ui.backend.services.brief_finding_scope import _FINDING_SCOPE, _SINGLE_FINDING
from ui.backend.services.brief_repetition import _BRIEF_REPETITION_CHECK
from ui.backend.services.brief_section_prompt import BRIEF_SECTION_SCOPE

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


# The user request every test sends.
_REQUEST_TEXT = "Select from excerpts 1 and 2."


async def _request(model, force_tool_choice=True):
    return await request_structured_response(
        model,
        "Select relevant excerpts.",
        _REQUEST_TEXT,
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
    assert request.content == _REQUEST_TEXT + "\n\n" + _UNFORCED_INSTRUCTION


@pytest.mark.asyncio
async def test_request_when_model_can_be_forced_then_request_is_left_as_written():
    model, invoke = _model(_result([2]))

    assert await _request(model) == [2]
    system, request = invoke.await_args.args[0]
    assert system.content.endswith(
        "Call submit_result once. Put the requested JSON value in its result argument."
    )
    assert request.content == _REQUEST_TEXT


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


# --- The tool's parameters are sent without references -----------------------
#
# pydantic describes a nested model once, under "$defs", and points to it with
# "$ref". A forced call to a tool whose parameters hold a "$ref" is aborted by
# DeepInfra (Qwen3-Next-80B through the Hugging Face router), so every
# definition is written out where it is used.


class _Stream(BaseModel):
    topic: str
    query: str


class _Streams(BaseModel):
    streams: list[_Stream] = Field(min_length=2)


class _Queries(BaseModel):
    queries: list[str]


class _Lead(BaseModel):
    first: _Stream = Field(description="The stream to search first")


class _Folder(BaseModel):
    name: str
    folders: list["_Folder"] = []


_NO_TOOL_CALL = AIMessage(content="")


async def _sent_parameters(schema: TypeAdapter) -> dict:
    """The parameters of the tool the model is given for SCHEMA."""
    model, _ = _model(_NO_TOOL_CALL, _NO_TOOL_CALL)
    with pytest.raises(InvalidAssistantResponse):
        await request_structured_response(
            model,
            "Plan the research.",
            "Plan the next searches.",
            [],
            {},
            schema,
            assistant_prompt_templates.get_template("assistant_research_request.j2"),
            force_tool_choice=True,
        )
    return model.bind_tools.call_args.args[0][0]["parameters"]


def _schema(model) -> dict:
    return TypeAdapter(model).json_schema()


@pytest.mark.asyncio
async def test_request_when_result_is_one_of_two_models_then_each_is_written_out():
    parameters = await _sent_parameters(TypeAdapter(_Queries | _Streams))

    assert "$ref" not in json.dumps(parameters)
    assert "$defs" not in parameters
    queries, streams = parameters["properties"]["result"]["anyOf"]
    assert queries == _schema(_Queries)
    assert streams["title"] == "_Streams"
    assert streams["properties"]["streams"]["minItems"] == 2
    assert streams["properties"]["streams"]["items"] == _schema(_Stream)


@pytest.mark.asyncio
async def test_request_when_result_has_a_nested_model_then_it_is_written_out_in_place():
    parameters = await _sent_parameters(TypeAdapter(_Streams))

    assert "$defs" not in parameters
    assert parameters["properties"]["streams"]["items"] == _schema(_Stream)
    assert parameters["required"] == ["streams"]


@pytest.mark.asyncio
async def test_request_when_a_reference_has_its_own_keys_then_they_are_kept():
    # pydantic writes a described field as {"$ref": ..., "description": ...}.
    assert "$ref" in json.dumps(_schema(_Lead))

    parameters = await _sent_parameters(TypeAdapter(_Lead))

    assert parameters["properties"]["first"] == {
        **_schema(_Stream),
        "description": "The stream to search first",
    }


@pytest.mark.asyncio
async def test_request_when_result_has_no_nested_model_then_schema_is_sent_as_it_is():
    assert await _sent_parameters(TypeAdapter(_Queries)) == _schema(_Queries)


@pytest.mark.asyncio
async def test_request_when_a_model_contains_itself_then_it_is_refused():
    model, invoke = _model(_NO_TOOL_CALL)

    with pytest.raises(ValueError, match="_Folder contains itself"):
        await request_structured_response(
            model,
            "List the folders.",
            "List them.",
            [],
            {},
            TypeAdapter(_Folder),
            assistant_prompt_templates.get_template("assistant_research_request.j2"),
            force_tool_choice=True,
        )

    model.bind_tools.assert_not_called()
    invoke.assert_not_awaited()


def test_tool_parameters_when_a_reference_points_nowhere_then_it_is_refused():
    schema = {"type": "object", "properties": {"a": {"$ref": "#/$defs/Missing"}}}

    with pytest.raises(ValueError, match="Unknown reference.*Missing"):
        _tool_parameters(schema, wrapped=False)


def test_tool_parameters_when_a_field_is_named_like_a_keyword_then_it_is_kept():
    # A property called "$ref" is a field of the result, not a reference.
    schema = {"type": "object", "properties": {"$ref": {"type": "string"}}}

    assert _tool_parameters(schema, wrapped=False) == schema


_APP_SCHEMAS = {
    "context plan": research_plans.CONTEXT_PLAN,
    "initial plan": research_plans.INITIAL_PLAN,
    "deep plan": research_plans.DEEP_PLAN,
    "follow-up plan": research_plans.FOLLOW_UP,
    "stream follow-up plan": research_plans.STREAM_FOLLOW_UP,
    "brief section scope": BRIEF_SECTION_SCOPE,
    "brief prose check": BRIEF_PROSE_CHECK,
    "brief evidence selection": _EVIDENCE_SELECTION,
    "brief repetition check": _BRIEF_REPETITION_CHECK,
    "finding scope review": _FINDING_SCOPE,
    "single finding": _SINGLE_FINDING,
    "excerpt matches": _MATCHES,
    "citation check batch": _citation_check_schema([1, 2]),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _APP_SCHEMAS)
async def test_request_when_app_schema_then_tool_parameters_hold_no_reference(name):
    parameters = await _sent_parameters(_APP_SCHEMAS[name])

    sent = json.dumps(parameters)
    assert "$ref" not in sent
    assert "$defs" not in sent
    assert parameters["type"] == "object"


def test_app_schemas_when_read_then_some_use_references():
    # Guards the test above: if no schema had a reference it would prove nothing.
    with_references = [
        name
        for name, schema in _APP_SCHEMAS.items()
        if "$ref" in json.dumps(schema.json_schema())
    ]

    assert {"initial plan", "deep plan", "citation check batch"} <= set(with_references)


# --- A stray argument beside "result" -----------------------------------------
#
# GPT-4.1 mini sometimes put the plan's "reason" beside "result" instead of
# inside it. The correction used to say only "invalid_result_tool_arguments";
# it now names the field and where it goes.


def _call(args):
    return AIMessage(
        content="", tool_calls=[{"name": "submit_result", "args": args, "id": "tool"}]
    )


@pytest.mark.asyncio
async def test_request_when_a_field_is_beside_result_then_the_correction_names_it():
    model, invoke = _model(
        _call({"result": {"queries": ["bid rotation"]}, "reason": "first gap"}),
        _call({"result": {"queries": ["bid rotation"], "reason": "first gap"}}),
    )

    plan = await request_structured_response(
        model,
        "Plan the research.",
        "Plan the next searches.",
        [],
        {},
        research_plans.INITIAL_PLAN,
        assistant_prompt_templates.get_template("assistant_research_request.j2"),
        force_tool_choice=True,
    )

    assert plan.queries == ["bid rotation"]
    assert plan.reason == "first gap"
    correction = invoke.await_args.args[0][-1].content
    assert (
        "reason is not an argument of submit_result; put it inside result" in correction
    )
    assert "invalid_result_tool_arguments" not in correction


@pytest.mark.asyncio
async def test_request_when_result_is_missing_then_the_correction_says_so():
    model, invoke = _model(_call({"queries": ["bid rotation"]}), _result([1]))

    await _request(model)

    correction = invoke.await_args.args[0][-1].content
    assert "queries is not an argument of submit_result" in correction
    assert "missing; put the whole JSON value in result" in correction


@pytest.mark.asyncio
async def test_request_when_another_tool_is_called_then_reported_as_before():
    wrong_tool = AIMessage(
        content="",
        tool_calls=[{"name": "search", "args": {"result": [1]}, "id": "tool"}],
    )
    model, invoke = _model(wrong_tool, _result([1]))

    assert await _request(model) == [1]
    assert "invalid_result_tool_arguments" in invoke.await_args.args[0][-1].content
