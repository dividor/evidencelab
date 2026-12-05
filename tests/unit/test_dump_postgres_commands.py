"""The backup script runs docker with argument lists, never through a shell.

Tests call the real functions in scripts/sync/db/dump_postgres.py with
``subprocess.run`` replaced, and check the exact commands it would run.
"""

import importlib.util
import secrets
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

# Made up for each run, so no password is written in the test.
TEST_PASSWORD = secrets.token_hex(8)
# A password with shell characters must still reach docker as one argument.
SHELL_CHARACTERS = "a b;$(echo x)"

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "sync" / "db" / "dump_postgres.py"
)
_spec = importlib.util.spec_from_file_location("dump_postgres_commands", _SCRIPT_PATH)
dump_postgres = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dump_postgres)

DEV = ["docker", "compose", "-f", "docker-compose.yml"]
SCRATCH = "/var/lib/postgresql/data/_dump_validate_postgres.dump"


def _done(returncode: int = 0, stderr: str = ""):
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout="", stderr=stderr
    )


def _fake_run_writing_dump(content: bytes = b"PGDMP-archive"):
    """A ``subprocess.run`` stand-in that writes ``content`` as pg_dump's output."""
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if "stdout" in kwargs:
            kwargs["stdout"].write(content)
        return _done()

    return fake_run, calls


@pytest.mark.unit
class TestComposeBaseCommand:
    def test_compose_base_when_dev_then_default_file(self):
        assert dump_postgres._compose_base_command(False) == DEV

    def test_compose_base_when_prod_then_compose_file_env_is_one_argument(
        self, monkeypatch
    ):
        monkeypatch.setenv("COMPOSE_FILE", "my compose.yml")

        assert dump_postgres._compose_base_command(True) == [
            "docker",
            "compose",
            "-f",
            "my compose.yml",
        ]

    def test_compose_base_when_prod_without_env_then_prod_file(self, monkeypatch):
        monkeypatch.delenv("COMPOSE_FILE", raising=False)

        assert (
            dump_postgres._compose_base_command(True)[-1] == "docker-compose.prod.yml"
        )


@pytest.mark.unit
class TestValidateCommands:
    def test_validate_when_run_then_exact_commands_without_shell(self, tmp_path):
        dump = tmp_path / "postgres.dump"
        dump.write_bytes(b"placeholder")

        with patch.object(dump_postgres.subprocess, "run", return_value=_done()) as run:
            dump_postgres._validate_dump_archive(
                root_dir=tmp_path, use_prod=False, dump_path=dump
            )

        commands = [c.args[0] for c in run.call_args_list]
        assert commands == [
            [*DEV, "cp", str(dump), f"postgres:{SCRATCH}"],
            [*DEV, "exec", "-T", "postgres", "pg_restore", "-l", SCRATCH],
            [*DEV, "exec", "-T", "postgres", "rm", "-f", SCRATCH],
        ]
        for call in run.call_args_list:
            assert "shell" not in call.kwargs
            assert call.kwargs["cwd"] == tmp_path

    def test_validate_when_host_path_has_spaces_then_passed_unchanged(self, tmp_path):
        folder = tmp_path / "my backups; rm -rf x"
        folder.mkdir()
        dump = folder / "postgres.dump"
        dump.write_bytes(b"placeholder")

        with patch.object(dump_postgres.subprocess, "run", return_value=_done()) as run:
            dump_postgres._validate_dump_archive(
                root_dir=tmp_path, use_prod=False, dump_path=dump
            )

        assert run.call_args_list[0].args[0][-2] == str(dump)


@pytest.mark.unit
class TestPgDumpCommand:
    def test_pg_dump_command_when_full_database_then_no_table_flags(self):
        cmd = dump_postgres._pg_dump_command(
            use_prod=False,
            db_name="evidencelab",
            db_user="evidencelab",
            db_password=TEST_PASSWORD,
            data_source=None,
        )

        assert cmd == [
            *DEV,
            "exec",
            "-T",
            "-e",
            f"PGPASSWORD={TEST_PASSWORD}",
            "postgres",
            "pg_dump",
            "-U",
            "evidencelab",
            "-d",
            "evidencelab",
            "-F",
            "c",
        ]

    def test_pg_dump_command_when_data_source_then_its_two_tables(self):
        cmd = dump_postgres._pg_dump_command(
            use_prod=False,
            db_name="db",
            db_user="user",
            db_password=TEST_PASSWORD,
            data_source="uneg",
        )

        assert cmd[-4:] == ["-t", "docs_uneg", "-t", "chunks_uneg"]

    def test_pg_dump_command_when_password_has_shell_characters_then_one_argument(self):
        cmd = dump_postgres._pg_dump_command(
            use_prod=False,
            db_name="db",
            db_user="user",
            db_password=SHELL_CHARACTERS,
            data_source=None,
        )

        assert f"PGPASSWORD={SHELL_CHARACTERS}" in cmd


@pytest.mark.unit
class TestDumpPostgres:
    def test_dump_when_pg_dump_succeeds_then_output_written_and_validated(
        self, tmp_path
    ):
        fake_run, calls = _fake_run_writing_dump()

        with patch.object(dump_postgres.subprocess, "run", side_effect=fake_run):
            backup_dir = dump_postgres.dump_postgres(
                root_dir=tmp_path,
                output_dir=tmp_path / "out",
                db_name="db",
                db_user="user",
                db_password=TEST_PASSWORD,
                use_prod=False,
                data_source="uneg",
            )

        assert (backup_dir / "postgres.dump").read_bytes() == b"PGDMP-archive"
        dump_cmd, dump_kwargs = calls[0]
        assert dump_cmd[dump_cmd.index("pg_dump") :] == [
            "pg_dump",
            "-U",
            "user",
            "-d",
            "db",
            "-F",
            "c",
            "-t",
            "docs_uneg",
            "-t",
            "chunks_uneg",
        ]
        assert "shell" not in dump_kwargs
        assert [c[0][-3] for c in calls[1:]] == ["cp", "pg_restore", "rm"]

    def test_dump_when_pg_dump_exits_non_zero_then_raises(self, tmp_path):
        with patch.object(dump_postgres.subprocess, "run", return_value=_done(1)):
            with pytest.raises(RuntimeError, match="Postgres dump failed"):
                dump_postgres.dump_postgres(
                    root_dir=tmp_path,
                    output_dir=tmp_path / "out",
                    db_name="db",
                    db_user="user",
                    db_password=TEST_PASSWORD,
                    use_prod=False,
                )

    def test_dump_when_output_empty_then_raises(self, tmp_path):
        fake_run, _ = _fake_run_writing_dump(b"")

        with patch.object(dump_postgres.subprocess, "run", side_effect=fake_run):
            with pytest.raises(RuntimeError, match="Postgres dump is empty"):
                dump_postgres.dump_postgres(
                    root_dir=tmp_path,
                    output_dir=tmp_path / "out",
                    db_name="db",
                    db_user="user",
                    db_password=TEST_PASSWORD,
                    use_prod=False,
                )


@pytest.mark.unit
class TestMain:
    def _run_main(self, tmp_path, monkeypatch, run_side_effect):
        monkeypatch.setattr(dump_postgres, "_load_env", lambda: tmp_path)
        monkeypatch.setattr(
            "sys.argv",
            [
                "dump_postgres.py",
                "--output",
                str(tmp_path / "out"),
                "--db-name",
                "db",
                "--db-user",
                "user",
                "--db-password",
                TEST_PASSWORD,
            ],
        )
        with patch.object(dump_postgres.subprocess, "run", side_effect=run_side_effect):
            return dump_postgres.main()

    def test_main_when_docker_cannot_start_then_exit_code_1(
        self, tmp_path, monkeypatch
    ):
        missing = FileNotFoundError(2, "No such file or directory", "docker")

        assert self._run_main(tmp_path, monkeypatch, missing) == 1

    def test_main_when_dump_fails_then_exit_code_1(self, tmp_path, monkeypatch):
        assert self._run_main(tmp_path, monkeypatch, [_done(1)]) == 1

    def test_main_when_everything_succeeds_then_exit_code_0(
        self, tmp_path, monkeypatch
    ):
        fake_run, _ = _fake_run_writing_dump()

        assert self._run_main(tmp_path, monkeypatch, fake_run) == 0
