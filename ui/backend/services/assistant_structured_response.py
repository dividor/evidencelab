"""Validate an Assistant reply against the requested schema and request a correction if needed."""

import logging
from typing import TypeVar

from botocore.exceptions import ClientError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import TypeAdapter, ValidationError

from ui.backend.services.assistant_grounding import (
    InvalidAssistantResponse,
    MalformedAssistantToolResponse,
    TruncatedAssistantResponse,
)

logger = logging.getLogger(__name__)
_Result = TypeVar("_Result")
_RESULT_TOOL = "submit_result"


def _bedrock_rejected_tool_result(error: ClientError) -> bool:
    details = error.response.get("Error", {})
    return (
        error.operation_name == "Converse"
        and details.get("Code") == "ModelErrorException"
        and "invalid sequence as part of ToolUse" in details.get("Message", "")
    )


def _result_parameters(schema: dict) -> dict:
    # Tool arguments must be an object, even when the result is a JSON array.
    result = dict(schema)
    definitions = result.pop("$defs", {})
    parameters = {
        "type": "object",
        "properties": {"result": result},
        "required": ["result"],
        "additionalProperties": False,
    }
    if definitions:
        parameters["$defs"] = definitions
    return parameters


def _tool_parameters(reply_schema: dict, wrapped: bool) -> dict:
    """The result tool's parameters, each shared definition written out where
    it is used.

    pydantic describes a nested model once, under ``$defs``, and points to it
    with ``$ref``. Not every provider follows those references. Measured with
    Qwen3-Next-80B on DeepInfra through the Hugging Face router: a forced call
    to a tool whose parameters hold a ``$ref`` ends at once with the finish
    reason ``abort``, which the router reports as a 422. The same parameters
    without references are answered. The two forms describe the same JSON.
    """
    parameters = _result_parameters(reply_schema) if wrapped else reply_schema
    return _written_out(parameters, parameters.get("$defs", {}), ())


_DEFINITION = "#/$defs/"


def _written_out(node, definitions: dict, inside: tuple[str, ...]):
    """NODE with every reference replaced by the definition it points to.

    ``inside`` names the definitions being written out around NODE. A model
    that contains itself has no finite written-out form, so it is refused.
    """
    if isinstance(node, list):
        return [_written_out(item, definitions, inside) for item in node]
    if not isinstance(node, dict):
        return node
    reference = node.get("$ref")
    own = {
        key: _written_out(value, definitions, inside)
        for key, value in node.items()
        if key != "$defs" and not (key == "$ref" and isinstance(value, str))
    }
    if not isinstance(reference, str):
        return own
    name = reference.removeprefix(_DEFINITION)
    if not reference.startswith(_DEFINITION) or name not in definitions:
        raise ValueError(
            f"Unknown reference in a structured result schema: {reference}"
        )
    if name in inside:
        raise ValueError(
            f"The structured result schema's {name} contains itself, so it cannot "
            "be sent as tool parameters"
        )
    return {**_written_out(definitions[name], definitions, (*inside, name)), **own}


def _tool_instruction(wrapped: bool, forced: bool) -> str:
    if forced:
        if wrapped:
            return (
                "Call submit_result once. "
                "Put the requested JSON value in its result argument."
            )
        return "Call submit_result once with the requested JSON as its arguments."
    # The prompts ask for "only JSON", and a model that is not forced to call
    # the tool sometimes writes that JSON as text instead. Measured with Claude
    # Sonnet 5.5 on Bedrock: 3 of 48 first replies with the wording above, none
    # of 36 with this one, given before and after the request.
    where = (
        "Put the JSON value in the tool's result argument. "
        if wrapped
        else "Put the JSON in the tool's arguments. "
    )
    return (
        "Give the requested JSON only by calling the submit_result tool, once. "
        f"{where}Do not write the JSON as text."
    )


def _stop_reason(response: AIMessage) -> str:
    metadata = response.response_metadata
    return str(
        metadata.get("finish_reason") or metadata.get("stopReason") or ""
    ).lower()


def _misplaced_arguments(arguments: dict) -> list[tuple[tuple, str]]:
    """Errors for a wrapped result's arguments other than the one ``result``.

    Each names the stray field and where it belongs, so the correction says
    what to change. Measured with GPT-4.1 mini on the research plan: 1 reply
    in 30 put the plan's ``reason`` beside ``result`` instead of inside it,
    and the earlier correction, "invalid_result_tool_arguments", did not say
    so; in Demo E2E the second reply did the same and the research failed.
    """
    errors = [
        ((key,), f"{key} is not an argument of submit_result; put it inside result")
        for key in sorted(arguments)
        if key != "result"
    ]
    if "result" not in arguments:
        errors.append((("result",), "missing; put the whole JSON value in result"))
    return errors


def _result_errors(response: AIMessage, schema: TypeAdapter[_Result], wrapped: bool):
    calls = response.tool_calls
    if response.invalid_tool_calls or len(calls) != 1:
        return None, [((), "expected_one_result_tool_call")]
    call = calls[0]
    if call["name"] != _RESULT_TOOL:
        return None, [((), "invalid_result_tool_arguments")]
    if wrapped and (misplaced := _misplaced_arguments(call["args"])):
        return None, misplaced
    arguments = call["args"]
    try:
        return schema.validate_python(arguments["result"] if wrapped else arguments), []
    except ValidationError as exc:
        return None, [
            (
                error["loc"],
                error["msg"] if error["type"] == "value_error" else error["type"],
            )
            for error in exc.errors(
                include_input=False, include_context=False, include_url=False
            )
        ]


async def request_structured_response(
    model,
    system,
    prompt,
    history,
    config,
    schema: TypeAdapter[_Result],
    request_template,
    *,
    force_tool_choice: bool,
) -> _Result:
    """MODEL's reply as SCHEMA describes it, asked for through one tool call.

    ``force_tool_choice`` is false for a model that refuses a request naming
    the tool it must call. Such a model is only told to call it, before and
    after the request, and a reply without the call is sent back for
    correction like any other reply that doesn't fit.
    """
    reply_schema = schema.json_schema()
    wrapped = reply_schema.get("type") != "object"
    tool = {
        "name": _RESULT_TOOL,
        "description": "Return the requested structured result.",
        "parameters": _tool_parameters(reply_schema, wrapped),
    }
    structured_model = (
        model.bind_tools([tool], tool_choice=_RESULT_TOOL)
        if force_tool_choice
        else model.bind_tools([tool])
    )
    tool_instruction = _tool_instruction(wrapped, force_tool_choice)
    messages = [SystemMessage(content=f"{system}\n\n{tool_instruction}"), *history]
    reminder = "" if force_tool_choice else f"\n\n{tool_instruction}"
    request = prompt + reminder
    for _ in range(2):
        try:
            response = await structured_model.ainvoke(
                [*messages, HumanMessage(content=request)], config=config
            )
        except ClientError as error:
            if not _bedrock_rejected_tool_result(error):
                raise
            stop_reason = "malformed_tool_use"
            output_tokens = None
            errors = [((), "malformed_tool_use")]
        else:
            stop_reason = _stop_reason(response)
            output_tokens = (response.usage_metadata or {}).get("output_tokens")
            result, errors = _result_errors(response, schema, wrapped)
            if not errors:
                return result
        logger.warning(
            "Invalid structured Assistant response (stop=%s, output_tokens=%s): %s",
            stop_reason,
            output_tokens,
            errors,
        )
        request = (
            prompt
            + "\n\n"
            + request_template.render(
                stage="retry_plan",
                validation_errors=errors[:12],
                reply_schema=reply_schema,
            )
            + reminder
        )
    if stop_reason in {"length", "max_tokens"}:
        raise TruncatedAssistantResponse(
            "The structured response reached its output limit"
        )
    if stop_reason == "malformed_tool_use":
        raise MalformedAssistantToolResponse("The model returned a malformed tool call")
    raise InvalidAssistantResponse(
        "The Assistant model could not produce a valid structured response"
    )
