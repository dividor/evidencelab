"""A2A tasks belong to the caller who sent them.

Someone else who asks for a task, or cancels it, gets the same answer as for a
task that doesn't exist. The attempt goes to the audit log with the caller's
identity; the server log says only that it happened.
"""

import json
import logging

import pytest

import a2a_server.app as a2a
from a2a_server.schemas import Task, TaskState, TaskStatus

pytestmark = pytest.mark.unit

OWNER = "managed:aaaaaaaaaaaaaaaa"
OTHER = "managed:bbbbbbbbbbbbbbbb"
TASK_ID = "task-1"


@pytest.fixture
def audit(monkeypatch):
    """A stored task owned by OWNER, and the audit rows written meanwhile."""
    rows = []
    monkeypatch.setattr("mcp_server.audit.log_mcp_call", lambda **row: rows.append(row))
    task = Task(
        id=TASK_ID, contextId="context-1", status=TaskStatus(state=TaskState.WORKING)
    )
    monkeypatch.setattr(a2a, "_tasks", {TASK_ID: (task, OWNER)})
    return rows


async def _call(method: str, principal: str | None, task_id: str = TASK_ID) -> dict:
    """Send one JSON-RPC request as ``principal`` and return the answer."""
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"id": task_id}}
    sent = []

    async def receive():
        return {"body": json.dumps(body).encode(), "more_body": False}

    async def send(message):
        sent.append(message)

    await a2a.handle_a2a_request(
        {"headers": []},
        receive,
        send,
        principal=principal,
        auth_info={"type": "api_key", "user_id": principal},
        client_ip="192.0.2.1",
    )
    return json.loads(sent[-1]["body"])


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["tasks/get", "tasks/cancel"])
async def test_task_when_caller_is_not_its_owner_then_not_found_and_audited(
    audit, caplog, method
):
    with caplog.at_level(logging.INFO):
        refused = await _call(method, OTHER)
        missing = await _call(method, OTHER, task_id="no-such-task")

    assert refused["error"]["message"] == f"Task not found: {TASK_ID}"
    assert refused["error"]["code"] == missing["error"]["code"]
    assert a2a._tasks[TASK_ID][0].status.state == TaskState.WORKING
    # One row, for the task that exists, naming who tried.
    assert len(audit) == 1
    assert audit[0]["auth_info"]["user_id"] == OTHER
    assert audit[0]["client_ip"] == "192.0.2.1"
    assert audit[0]["input_params"] == {"task_id": TASK_ID}
    assert (audit[0]["tool_name"], audit[0]["status"]) == (method, "error")
    # The server log says that it happened, not who either caller is.
    assert "belongs to another caller" in caplog.text
    assert OTHER not in caplog.text
    assert OWNER not in caplog.text


@pytest.mark.asyncio
async def test_task_when_caller_is_its_owner_then_returned_and_not_audited(audit):
    answer = await _call("tasks/get", OWNER)
    assert answer["result"]["id"] == TASK_ID
    assert audit == []


@pytest.mark.asyncio
async def test_task_when_owner_cancels_then_cancelled(audit):
    await _call("tasks/cancel", OWNER)
    assert a2a._tasks[TASK_ID][0].status.state == TaskState.CANCELED
    assert audit == []


@pytest.mark.asyncio
async def test_task_when_sign_in_is_off_then_returned(audit):
    # With REQUIRE_API_KEY=false there is no caller to compare.
    answer = await _call("tasks/get", None)
    assert answer["result"]["id"] == TASK_ID
    assert audit == []
