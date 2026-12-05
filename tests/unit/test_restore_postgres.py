"""restore_postgres runs docker, psql and pg_restore without a shell.

Database and user names reach psql as psql variables (-v), and the SQL
refers to them as :'name' (a quoted string) or :"name" (a quoted
identifier), so a name is never pasted into the SQL or a shell command.
"""

import secrets
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

import scripts.sync.db.restore_postgres as rp

# Made up for each run, so no password is written in the test.
TEST_PASSWORD = secrets.token_hex(8)

EXEC_PREFIX = [
    "docker",
    "compose",
    "-f",
    "docker-compose.prod.yml",
    "exec",
    "-T",
    "-e",
    f"PGPASSWORD={TEST_PASSWORD}",
    "postgres",
]

PSQL_ON_POSTGRES = EXEC_PREFIX + [
    "psql",
    "-U",
    "evidencelab",
    "-d",
    "postgres",
    "-v",
    "ON_ERROR_STOP=1",
    "-v",
    "db_name=evidencelab_db",
    "-v",
    "db_user=evidencelab",
]


def _restore(tmp_path, *, clean, returncodes=None):
    dump = tmp_path / "backup.dump"
    dump.write_bytes(b"dump")
    codes = iter(returncodes or [])

    def fake_run(cmd, **kwargs):
        return CompletedProcess(cmd, next(codes, 0))

    with patch.object(rp.subprocess, "run", side_effect=fake_run) as run:
        rp.restore_postgres(
            source=dump,
            db_name="evidencelab_db",
            db_user="evidencelab",
            db_password=TEST_PASSWORD,
            use_dev=False,
            clean=clean,
        )
    return run


@pytest.mark.unit
class TestRestorePostgres:
    @pytest.fixture(autouse=True)
    def _prod_compose_file(self, monkeypatch):
        monkeypatch.delenv("COMPOSE_FILE", raising=False)

    def test_restore_when_clean_then_psql_gets_names_as_variables(self, tmp_path):
        run = _restore(tmp_path, clean=True)

        calls = run.call_args_list
        assert [c.args[0] for c in calls[:3]] == [PSQL_ON_POSTGRES] * 3
        assert [c.kwargs["input"] for c in calls[:3]] == [
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :'db_name' AND pid <> pg_backend_pid();\n",
            'DROP DATABASE IF EXISTS :"db_name";\n',
            'CREATE DATABASE :"db_name" OWNER :"db_user";\n',
        ]
        assert calls[3].args[0] == EXEC_PREFIX + [
            "psql",
            "-U",
            "evidencelab",
            "-d",
            "evidencelab_db",
            "-c",
            "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm",
        ]
        assert calls[4].args[0] == EXEC_PREFIX + [
            "pg_restore",
            "-U",
            "evidencelab",
            "-d",
            "evidencelab_db",
        ]

    def test_restore_when_run_then_no_call_uses_a_shell(self, tmp_path):
        run = _restore(tmp_path, clean=True)

        for call in run.call_args_list:
            assert isinstance(call.args[0], list)
            assert "shell" not in call.kwargs

    def test_restore_when_not_clean_then_only_pg_restore_runs(self, tmp_path):
        run = _restore(tmp_path, clean=False)

        assert len(run.call_args_list) == 1
        assert run.call_args.args[0][-5:] == [
            "pg_restore",
            "-U",
            "evidencelab",
            "-d",
            "evidencelab_db",
        ]

    def test_restore_when_drop_fails_then_raises(self, tmp_path):
        with pytest.raises(RuntimeError, match="Failed to drop database"):
            _restore(tmp_path, clean=True, returncodes=[0, 3])

    def test_restore_when_create_fails_then_raises(self, tmp_path):
        with pytest.raises(RuntimeError, match="Failed to create database"):
            _restore(tmp_path, clean=True, returncodes=[0, 0, 3])

    def test_restore_when_terminate_fails_then_carries_on(self, tmp_path):
        run = _restore(tmp_path, clean=True, returncodes=[2])

        assert len(run.call_args_list) == 5

    def test_restore_when_pg_restore_fails_then_raises(self, tmp_path):
        with pytest.raises(RuntimeError, match="Postgres restore failed"):
            _restore(tmp_path, clean=False, returncodes=[1])

    def test_compose_base_command_when_dev_then_uses_dev_file(self):
        assert rp._compose_base_command(True) == [
            "docker",
            "compose",
            "-f",
            "docker-compose.yml",
        ]

    def test_compose_base_command_when_compose_file_set_then_used(self, monkeypatch):
        monkeypatch.setenv("COMPOSE_FILE", "my compose.yml")

        assert rp._compose_base_command(False)[-1] == "my compose.yml"
