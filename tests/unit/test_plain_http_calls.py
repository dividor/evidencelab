"""HTTP calls that used urllib's urlopen, run against a real local server.

The embedding server health check, the demo script's readiness checks and
the two search performance scripts each send plain GET requests. These tests
start a small HTTP server on 127.0.0.1 and run the real functions against it,
so what is sent and how each answer is handled is checked end to end.
"""

import gzip
import importlib.util
import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import pytest
import requests

import scripts.demo.run_demo as demo
from scripts.performance import verify_search_performance as verify
from ui.backend.services import search_models

# Made up for each run, so no key is written in the test.
API_KEY = secrets.token_hex(8)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_stress_test():
    path = PROJECT_ROOT / "scripts" / "performance" / "search-stress-test.py"
    spec = importlib.util.spec_from_file_location("search_stress_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stress = _load_stress_test()


class _Handler(BaseHTTPRequestHandler):
    """Answers each path from the server's ``routes``; 404 for the rest."""

    def do_GET(self):
        self.server.seen.append({"path": self.path, "headers": dict(self.headers)})
        status, body, headers = self.server.routes.get(self.path, (404, b"missing", {}))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


@pytest.fixture
def server():
    """A local HTTP server; set ``server.routes[path] = (status, body, headers)``."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.routes = {}
    httpd.seen = []
    httpd.base_url = f"http://127.0.0.1:{httpd.server_address[1]}"
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def closed_port():
    """A local port nothing listens on, so connecting is refused."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# --- search_models._embedding_server_healthy ---------------------------------


@pytest.mark.unit
class TestEmbeddingServerHealthy:
    def test_healthy_when_health_answers_200_then_true(self, server):
        server.routes["/health"] = (200, b"ok", {})

        assert search_models._embedding_server_healthy(server.base_url) is True
        assert [r["path"] for r in server.seen] == ["/health"]

    def test_healthy_when_only_root_answers_then_true(self, server):
        server.routes["/"] = (204, b"", {})

        assert search_models._embedding_server_healthy(server.base_url) is True
        assert [r["path"] for r in server.seen] == ["/health", "/"]

    def test_healthy_when_both_paths_fail_then_false(self, server):
        server.routes["/health"] = (503, b"loading", {})

        assert search_models._embedding_server_healthy(server.base_url) is False

    def test_healthy_when_refused_then_false(self, closed_port):
        url = f"http://127.0.0.1:{closed_port}"

        assert search_models._embedding_server_healthy(url) is False

    def test_healthy_when_not_http_then_false_without_sending(self):
        with mock.patch.object(search_models.requests, "get") as get:
            assert search_models._embedding_server_healthy("file:///etc") is False
        get.assert_not_called()

    def test_healthy_when_checking_then_waits_one_second_at_most(self, server):
        server.routes["/health"] = (200, b"ok", {})
        with mock.patch.object(
            search_models.requests, "get", wraps=search_models.requests.get
        ) as get:
            search_models._embedding_server_healthy(server.base_url)
        assert get.call_args.kwargs["timeout"] == 1


# --- scripts/demo/run_demo.py -------------------------------------------------


@pytest.mark.unit
class TestDemoHttpGetStatus:
    def test_status_when_answered_then_returns_code_and_sends_headers(self, server):
        server.routes["/api/health?x=1"] = (200, b"{}", {})

        status = demo.http_get_status(
            f"{server.base_url}/api/health?x=1", headers={"X-API-Key": "k"}
        )

        assert status == 200
        assert server.seen[0]["headers"]["X-API-Key"] == "k"

    def test_status_when_error_code_then_returned_not_raised(self, server):
        assert demo.http_get_status(f"{server.base_url}/nowhere") == 404

    def test_status_when_no_path_then_asks_for_root(self, server):
        server.routes["/"] = (200, b"", {})

        assert demo.http_get_status(server.base_url) == 200
        assert server.seen[0]["path"] == "/"

    def test_status_when_refused_then_os_error(self, closed_port):
        with pytest.raises(OSError):
            demo.http_get_status(f"http://127.0.0.1:{closed_port}/")

    @pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x"])
    def test_status_when_not_http_then_refused(self, url):
        with pytest.raises(ValueError, match="Only http and https"):
            demo.http_get_status(url)

    def test_status_when_https_then_uses_an_https_connection(self):
        with mock.patch.object(demo.http.client, "HTTPSConnection") as https:
            https.return_value.getresponse.return_value.status = 200
            assert demo.http_get_status("https://example.org:8443/a?b=c") == 200
        https.assert_called_once_with("example.org", 8443, timeout=3)
        https.return_value.request.assert_called_once_with("GET", "/a?b=c", headers={})
        https.return_value.close.assert_called_once_with()


@pytest.mark.unit
class TestDemoWaitForHubApiOverHttp:
    def test_wait_when_health_answers_then_returns(self, server):
        port = server.server_address[1]
        server.routes["/api/health"] = (200, b"{}", {})

        demo.wait_for_hub_api(str(port), attempts=2, delay=0)

        assert server.seen[0]["path"] == "/api/health"

    def test_wait_when_health_keeps_failing_then_exits(self, server):
        port = server.server_address[1]
        server.routes["/api/health"] = (502, b"bad gateway", {})

        with pytest.raises(SystemExit):
            demo.wait_for_hub_api(str(port), attempts=2, delay=0)

        assert len(server.seen) == 2

    def test_wait_when_nothing_listens_then_exits(self, closed_port):
        with pytest.raises(SystemExit):
            demo.wait_for_hub_api(str(closed_port), attempts=2, delay=0)


# --- scripts/performance/search-stress-test.py --------------------------------


@pytest.mark.unit
class TestStressExecuteRequest:
    def test_request_when_answered_then_counts_results(self, server):
        server.routes["/search?q=a"] = (200, json.dumps({"total": 7}).encode(), {})

        status, duration, error, count = stress.execute_request(
            f"{server.base_url}/search?q=a", timeout=5, api_key=API_KEY
        )

        assert (status, error, count) == (200, None, 7)
        assert duration >= 0
        sent = server.seen[0]["headers"]
        assert sent["X-API-Key"] == API_KEY
        assert sent["Accept-Encoding"] == "identity"

    def test_request_when_answer_is_gzipped_then_unpacked(self, server):
        body = gzip.compress(json.dumps({"results": [1, 2]}).encode())
        server.routes["/s"] = (200, body, {"Content-Encoding": "gzip"})

        status, _, error, count = stress.execute_request(
            f"{server.base_url}/s", timeout=5
        )

        assert (status, error, count) == (200, None, 2)

    def test_request_when_not_json_then_count_unknown(self, server):
        server.routes["/s"] = (200, b"<html>", {})

        assert stress.execute_request(f"{server.base_url}/s", timeout=5)[3] == -1

    def test_request_when_results_not_a_list_then_count_unknown(self, server):
        server.routes["/s"] = (200, json.dumps({"results": 5}).encode(), {})

        assert stress.execute_request(f"{server.base_url}/s", timeout=5)[3] == -1

    def test_request_when_server_error_then_reported_as_failed(self, server):
        server.routes["/s"] = (500, b"boom", {})

        status, _, error, count = stress.execute_request(
            f"{server.base_url}/s", timeout=5
        )

        assert (status, count) == (0, 0)
        assert "500" in error

    def test_request_when_refused_then_reported_as_failed(self, closed_port):
        status, _, error, count = stress.execute_request(
            f"http://127.0.0.1:{closed_port}/s", timeout=5
        )

        assert (status, count) == (0, 0)
        assert error

    def test_request_when_not_http_then_reported_as_failed(self):
        status, _, error, _ = stress.execute_request("file:///etc/passwd", timeout=5)

        assert status == 0
        assert "No connection adapters" in error


# --- scripts/performance/verify_search_performance.py -------------------------


@pytest.mark.unit
class TestVerifyOpenGet:
    def test_open_when_answered_then_body_readable_and_identity_asked(self, server):
        server.routes["/search"] = (200, b'{"results": []}', {})

        with verify.open_get(
            f"{server.base_url}/search", {"X-API-Key": "k"}
        ) as response:
            assert response.status_code == 200
            assert json.loads(response.content) == {"results": []}

        sent = server.seen[0]["headers"]
        assert sent["Accept-Encoding"] == "identity"
        assert sent["X-API-Key"] == "k"

    @pytest.mark.parametrize("status", [404, 500])
    def test_open_when_error_status_then_raises(self, server, status):
        server.routes["/search"] = (status, b"no", {})

        with pytest.raises(requests.HTTPError):
            verify.open_get(f"{server.base_url}/search", {})

    def test_open_when_sending_then_uses_the_timeout_setting(self, server):
        server.routes["/search"] = (200, b"{}", {})
        with mock.patch.object(
            verify.requests, "get", wraps=verify.requests.get
        ) as get:
            verify.open_get(f"{server.base_url}/search", {}).close()
        assert get.call_args.kwargs["timeout"] == verify.REQUEST_TIMEOUT_SECONDS

    def test_open_when_not_http_then_refused(self):
        with pytest.raises(requests.exceptions.InvalidSchema):
            verify.open_get("file:///etc/passwd", {})

    def test_endpoint_when_server_errors_then_reports_failure(self, server, capsys):
        server.routes["/stats"] = (500, b"boom", {})

        result = verify.test_endpoint("Stats", f"{server.base_url}/stats", {})

        assert result[3] == 0
        assert "Request failed" in capsys.readouterr().out
