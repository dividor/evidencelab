"""The MCP server listens where MCP_HOST says, and has no default address.

It used to fall back to 0.0.0.0, every network interface, when MCP_HOST was
unset. The Docker Compose files and the cloud templates now set it.
"""

import ipaddress
from pathlib import Path

import pytest
import yaml

from mcp_server.http_server import bind_address

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = [
    "docker-compose.yml",
    "docker-compose.prod.yml",
    "docker-compose.hub.yml",
]


def test_bind_address_when_host_unset_then_refuses_to_start(monkeypatch):
    monkeypatch.delenv("MCP_HOST", raising=False)

    with pytest.raises(RuntimeError, match="MCP_HOST is not set"):
        bind_address()


def test_bind_address_when_host_blank_then_refuses_to_start(monkeypatch):
    monkeypatch.setenv("MCP_HOST", "  ")

    with pytest.raises(RuntimeError, match="MCP_HOST is not set"):
        bind_address()


def test_bind_address_when_host_set_then_used_with_default_port(monkeypatch):
    monkeypatch.setenv("MCP_HOST", "127.0.0.1")
    monkeypatch.delenv("MCP_PORT", raising=False)

    assert bind_address() == ("127.0.0.1", 8001)


def test_bind_address_when_port_set_then_used(monkeypatch):
    monkeypatch.setenv("MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("MCP_PORT", "9001")

    assert bind_address() == ("127.0.0.1", 9001)


def _mcp_environment(compose_file):
    service = yaml.safe_load((ROOT / compose_file).read_text())["services"]["mcp"]
    environment = service["environment"]
    if isinstance(environment, list):
        return dict(item.split("=", 1) for item in environment)
    return environment


@pytest.mark.parametrize("compose_file", COMPOSE_FILES)
def test_compose_mcp_service_when_started_then_listens_for_other_containers(
    compose_file,
):
    # 0.0.0.0, every IPv4 address, so the other containers reach the server.
    host = ipaddress.ip_address(_mcp_environment(compose_file)["MCP_HOST"])
    assert host.is_unspecified and host.version == 4
