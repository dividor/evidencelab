"""The ui container fills the api and mcp addresses into its nginx config.

``ui/frontend/nginx.conf`` used to hardcode ``api:8000``, ``mcp:8001`` and
Docker's DNS server, which only exist under Docker Compose. Cloud container
platforms give the services other addresses and put a load balancer in front
of nginx, so ``render-nginx-conf.sh`` fills these in at container start from
``API_UPSTREAM``, ``MCP_UPSTREAM``, ``NGINX_RESOLVER`` and
``NGINX_REAL_IP_FROM``, defaulting to the compose values. These tests run the
real script on the real template.
"""

import os
import re
import string
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "ui" / "frontend" / "render-nginx-conf.sh"
TEMPLATE = REPO_ROOT / "ui" / "frontend" / "nginx.conf"
SETTINGS = (
    "API_UPSTREAM",
    "MCP_UPSTREAM",
    "NGINX_RESOLVER",
    "NGINX_REAL_IP_FROM",
    "ORIGIN_SECRET",
    "UI_CSP_POLICY",
)

pytestmark = pytest.mark.unit


def _render(tmp_path, template=TEMPLATE, args=None, **settings):
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    env.update(settings)
    output = tmp_path / "default.conf"
    argv = [str(template), str(output)] if args is None else args
    result = subprocess.run(
        ["sh", str(SCRIPT), *argv],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, output


class TestRenderNginxConf:
    def test_template_when_read_then_has_placeholders_not_compose_addresses(self):
        text = TEMPLATE.read_text()
        assert "api:8000" not in text
        assert "mcp:8001" not in text
        assert "127.0.0.11" not in text
        assert "set $api_upstream __API_UPSTREAM__;" in text
        assert text.count("proxy_pass $api_upstream;") == 2
        assert "set $mcp_upstream __MCP_UPSTREAM__;" in text
        assert "resolver __NGINX_RESOLVER__ valid=10s;" in text
        assert "set_real_ip_from __NGINX_REAL_IP_FROM__;" in text

    def test_render_when_no_settings_then_uses_compose_service_names(self, tmp_path):
        result, output = _render(tmp_path)

        assert result.returncode == 0, result.stderr
        text = output.read_text()
        assert "set $api_upstream http://api:8000;" in text
        assert "set $mcp_upstream http://mcp:8001;" in text
        assert "resolver 127.0.0.11 valid=10s;" in text
        assert "set_real_ip_from 127.0.0.1;" in text
        assert "__" not in text.replace("__NAME__", "")

    def test_render_when_settings_given_then_fills_them_in(self, tmp_path):
        result, output = _render(
            tmp_path,
            API_UPSTREAM="http://api.evidencelab.internal:8000",
            MCP_UPSTREAM="http://mcp.evidencelab.internal:8001",
            NGINX_RESOLVER="169.254.169.253",
            NGINX_REAL_IP_FROM="10.0.0.0/16",
        )

        assert result.returncode == 0, result.stderr
        text = output.read_text()
        assert "set $api_upstream http://api.evidencelab.internal:8000;" in text
        assert "set $mcp_upstream http://mcp.evidencelab.internal:8001;" in text
        assert "resolver 169.254.169.253 valid=10s;" in text
        assert "set_real_ip_from 10.0.0.0/16;" in text
        assert "api:8000" not in text

    @pytest.mark.parametrize(
        "value",
        ["http://api:8000;evil", "http://api|x", "http://a&b", "http://a b", "a\\b"],
    )
    def test_render_when_value_unsafe_then_fails_without_writing(self, tmp_path, value):
        result, output = _render(tmp_path, API_UPSTREAM=value)

        assert result.returncode == 1
        assert "invalid API_UPSTREAM" in result.stderr
        assert not output.exists()

    def test_render_when_template_has_no_placeholders_then_copies_it(self, tmp_path):
        custom = tmp_path / "custom.conf"
        custom.write_text("server { listen 80; }\n")

        result, output = _render(tmp_path, template=custom)

        assert result.returncode == 0, result.stderr
        assert output.read_text() == "server { listen 80; }\n"

    def test_render_when_arguments_missing_then_exits_with_usage(self, tmp_path):
        result, _ = _render(tmp_path, args=[str(TEMPLATE)])

        assert result.returncode == 2
        assert "usage:" in result.stderr


SNIPPET = REPO_ROOT / "ui" / "frontend" / "nginx-security-headers.conf"


def _csp_line(text):
    lines = [line for line in text.splitlines() if "Content-Security-Policy" in line]
    assert len(lines) == 1, lines
    return lines[0]


class TestRenderContentSecurityPolicy:
    """The headers snippet's Content-Security-Policy is filled in at start.

    It comes from ``UI_CSP_POLICY``, or a default that allows scripts and
    workers from the site itself only (plus Google Analytics), now that the
    PDF viewer loads PDF.js from the site instead of a CDN.
    """

    def test_snippet_when_read_then_has_placeholder_not_a_policy(self):
        assert (
            'add_header Content-Security-Policy "__UI_CSP_POLICY__" always;'
            in SNIPPET.read_text()
        )

    def test_render_when_no_policy_set_then_default_restricts_scripts_to_site(
        self, tmp_path
    ):
        result, output = _render(tmp_path, template=SNIPPET)

        assert result.returncode == 0, result.stderr
        line = _csp_line(output.read_text())
        assert "__UI_CSP_POLICY__" not in line
        directives = {
            part.split()[0]: part.split()[1:]
            for part in line.split('"')[1].split(";")
            if part.strip()
        }
        assert directives["default-src"] == ["'self'"]
        assert directives["script-src"] == ["'self'", "https://*.googletagmanager.com"]
        assert directives["worker-src"] == ["'self'"]
        assert directives["object-src"] == ["'none'"]
        assert directives["frame-ancestors"] == ["'none'"]
        assert directives["base-uri"] == ["'self'"]
        assert "cdnjs.cloudflare.com" not in line
        assert "'unsafe-eval'" not in line
        assert "'wasm-unsafe-eval'" not in line
        # The MCP consent form's answer redirects to the client's own address.
        assert "form-action" not in directives

    def test_render_when_policy_set_then_uses_it(self, tmp_path):
        policy = "default-src 'self'; img-src 'self' https://cdn.example.org"

        result, output = _render(tmp_path, template=SNIPPET, UI_CSP_POLICY=policy)

        assert result.returncode == 0, result.stderr
        assert (
            _csp_line(output.read_text())
            == f'add_header Content-Security-Policy "{policy}" always;'
        )

    def test_render_when_policy_empty_then_uses_default(self, tmp_path):
        result, output = _render(tmp_path, template=SNIPPET, UI_CSP_POLICY="")

        assert result.returncode == 0, result.stderr
        assert "script-src 'self'" in _csp_line(output.read_text())

    @pytest.mark.parametrize(
        "policy",
        [
            'default-src "self"',
            "default-src 'self' $host",
            "default-src 'self' | x",
            "default-src 'self' & x",
            "default-src 'self' \\ x",
            "default-src 'self';\nscript-src *",
            "default-src 'self';\rscript-src *",
        ],
    )
    def test_render_when_policy_unsafe_then_fails_without_writing(
        self, tmp_path, policy
    ):
        result, output = _render(tmp_path, template=SNIPPET, UI_CSP_POLICY=policy)

        assert result.returncode == 1
        assert "invalid UI_CSP_POLICY" in result.stderr
        assert not output.exists()


SECRET = string.ascii_lowercase + string.digits


class TestRenderBehindFrontDoor:
    """Azure Front Door in front of the site (deploy/azure waf_enabled).

    nginx must trust Front Door's address ranges to find each visitor's own
    address, and refuse requests that did not come through Front Door: those
    lack the X-Origin-Secret header Front Door adds.
    """

    def test_render_when_a_list_is_given_then_trusts_each_range(self, tmp_path):
        result, output = _render(
            tmp_path, NGINX_REAL_IP_FROM="100.100.0.0/16,13.107.208.0/24,2a01:111::/44"
        )

        assert result.returncode == 0, result.stderr
        lines = [
            line.strip()
            for line in output.read_text().splitlines()
            if "set_real_ip_from" in line
        ]
        assert lines == [
            "set_real_ip_from 100.100.0.0/16;",
            "set_real_ip_from 13.107.208.0/24;",
            "set_real_ip_from 2a01:111::/44;",
        ]

    def test_render_when_no_secret_then_refuses_nothing(self, tmp_path):
        result, output = _render(tmp_path)

        assert result.returncode == 0, result.stderr
        text = output.read_text()
        assert "default 0;" in text
        assert '"" 0;' in text

    def test_render_when_secret_set_then_refuses_requests_without_it(self, tmp_path):
        result, output = _render(tmp_path, ORIGIN_SECRET=SECRET)

        assert result.returncode == 0, result.stderr
        text = output.read_text()
        assert "default 1;" in text
        assert f'"{SECRET}" 0;' in text
        assert "return 403;" in text
        # The health check comes from inside the deployment, without the header.
        assert "if ($uri = /health)" in text

    def test_render_when_secret_is_the_longest_allowed_then_its_map_bucket_fits_it(
        self, tmp_path
    ):
        # nginx stores each map key in a bucket entry of a pointer, the key and
        # 2 bytes, rounded up to a pointer, followed by a pointer that ends the
        # bucket. With nginx's default 64-byte bucket a 48-character secret
        # stopped the ui from starting ("could not build map_hash").
        longest = "a" * 128
        result, output = _render(tmp_path, ORIGIN_SECRET=longest)

        assert result.returncode == 0, result.stderr
        text = output.read_text()
        sizes = re.findall(r"^map_hash_bucket_size (\d+);", text, re.MULTILINE)
        assert len(sizes) == 1
        assert text.index("map_hash_bucket_size") < text.index(
            "map $http_x_origin_secret"
        )
        pointer = 8
        entry = -(-(pointer + len(longest) + 2) // pointer) * pointer
        assert entry + pointer <= int(sizes[0])

    @pytest.mark.parametrize(
        "settings, name",
        [
            ({"NGINX_REAL_IP_FROM": "10.0.0.0/8,example.com"}, "NGINX_REAL_IP_FROM"),
            ({"NGINX_REAL_IP_FROM": "10.0.0.0/8,10.1.0.0/99999"}, "NGINX_REAL_IP_FROM"),
            ({"ORIGIN_SECRET": SECRET[:5]}, "ORIGIN_SECRET"),
            ({"ORIGIN_SECRET": SECRET + "-dash"}, "ORIGIN_SECRET"),
        ],
    )
    def test_render_when_setting_unsafe_then_fails_without_writing(
        self, tmp_path, settings, name
    ):
        result, output = _render(tmp_path, **settings)

        assert result.returncode == 1
        assert f"invalid {name}" in result.stderr
        assert not output.exists()
