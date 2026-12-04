"""The concurrent login test takes its accounts and password from its caller.

scripts/performance/test_user_concurrent.py is not a package module, so it is
loaded from its file here.
"""

import importlib.util
import re
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "performance"
    / "test_user_concurrent.py"
)


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("perf_user_concurrent", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
class TestTestAccounts:
    def test_read_password_when_set_then_returns_it(self, script):
        assert (
            script.read_password({script.LOGIN_ENV_VAR: "value-from-env"})
            == "value-from-env"
        )

    @pytest.mark.parametrize("environ", [{}, {"EVIDENCELAB_TEST_PASSWORD": ""}])
    def test_read_password_when_missing_then_stops(self, script, environ):
        with pytest.raises(SystemExit, match="Set EVIDENCELAB_TEST_PASSWORD"):
            script.read_password(environ)

    def test_parse_users_when_listed_then_returns_each_trimmed(self, script):
        users = script.parse_users(" a@example.org, b@example.org ,,")
        assert users == ["a@example.org", "b@example.org"]

    @pytest.mark.parametrize("text", ["", " , ,"])
    def test_parse_users_when_none_then_stops(self, script, text):
        with pytest.raises(SystemExit, match="at least one email"):
            script.parse_users(text)

    def test_script_when_read_then_holds_no_accounts_or_password(self, script):
        source = SCRIPT.read_text(encoding="utf-8")
        assert not hasattr(script, "DEFAULT_USERS")
        assert "--password" not in source
        assert "@example.org" in source
        addresses = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", source)
        assert addresses and all(a.endswith("@example.org") for a in addresses)
