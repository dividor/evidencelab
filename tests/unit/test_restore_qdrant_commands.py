"""The Qdrant restore script runs docker with argument lists, never a shell.

Tests call the real functions in scripts/sync/db/restore_qdrant.py with
``subprocess.run`` replaced, and check the exact commands it would run.
"""

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

import scripts.sync.db.restore_qdrant as rq

DEV = ["docker", "compose", "-f", "docker-compose.yml"]


def _done(returncode: int = 0, stdout: str = ""):
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=""
    )


@pytest.mark.unit
class TestComposeBaseCommand:
    def test_compose_base_when_dev_then_default_file(self):
        assert rq._compose_base_command(use_dev=True) == DEV

    def test_compose_base_when_prod_then_compose_file_env(self, monkeypatch):
        monkeypatch.setenv("COMPOSE_FILE", "docker-compose.custom.yml")

        assert rq._compose_base_command(use_dev=False) == [
            "docker",
            "compose",
            "-f",
            "docker-compose.custom.yml",
        ]


@pytest.mark.unit
class TestRunCommand:
    def test_run_command_when_exit_zero_then_true_and_no_shell(self, tmp_path):
        with patch.object(rq.subprocess, "run", return_value=_done()) as run:
            assert rq._run_command(["docker", "ps"], cwd=tmp_path) is True

        run.assert_called_once_with(["docker", "ps"], check=True, cwd=tmp_path)

    def test_run_command_when_non_zero_exit_then_false(self):
        error = subprocess.CalledProcessError(1, ["docker", "ps"])

        with patch.object(rq.subprocess, "run", side_effect=error):
            assert rq._run_command(["docker", "ps"]) is False

    def test_run_command_when_program_missing_then_false(self):
        missing = FileNotFoundError(2, "No such file or directory", "docker")

        with patch.object(rq.subprocess, "run", side_effect=missing):
            assert rq._run_command(["docker", "ps"]) is False


@pytest.mark.unit
class TestRunInWorker:
    def test_run_in_worker_when_user_and_extra_mount_then_exact_command(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("RESTORE_WORKER_SERVICE", raising=False)
        db_mount = tmp_path / "db mount"
        source = tmp_path / "snap dir"

        with patch.object(rq.subprocess, "run", return_value=_done()) as run:
            ok = rq._run_in_worker(
                "cp /restore_src/a.snapshot /app/db/backups/tmp_restore/a.snapshot",
                cwd=tmp_path,
                user="0",
                db_mount=db_mount,
                extra_mounts=[(source, "/restore_src", "ro")],
                use_dev=True,
            )

        assert ok is True
        run.assert_called_once_with(
            [
                *DEV,
                "run",
                "--rm",
                "--no-deps",
                "--user",
                "0",
                "-v",
                f"{db_mount}:/app/db",
                "-v",
                f"{source}:/restore_src:ro",
                "--entrypoint",
                "sh",
                "api",
                "-c",
                "cp /restore_src/a.snapshot /app/db/backups/tmp_restore/a.snapshot",
            ],
            check=True,
            cwd=tmp_path,
        )

    def test_run_in_worker_when_no_user_then_no_user_flag(self, tmp_path, monkeypatch):
        monkeypatch.setenv("RESTORE_WORKER_SERVICE", "pipeline")

        with patch.object(rq.subprocess, "run", return_value=_done()) as run:
            rq._run_in_worker("mkdir -p /app/db/x", db_mount=tmp_path, use_dev=True)

        cmd = run.call_args.args[0]
        assert "--user" not in cmd
        assert cmd[-4:] == ["sh", "pipeline", "-c", "mkdir -p /app/db/x"]

    def test_run_in_worker_when_mount_has_no_mode_then_no_suffix(self, tmp_path):
        with patch.object(rq.subprocess, "run", return_value=_done()) as run:
            rq._run_in_worker(
                "true",
                db_mount=tmp_path,
                extra_mounts=[(Path("/src"), "/dst", "")],
                use_dev=True,
            )

        assert "/src:/dst" in run.call_args.args[0]

    def test_run_in_worker_when_no_db_mount_then_raises(self):
        with pytest.raises(RuntimeError, match="db_mount is required"):
            rq._run_in_worker("true", db_mount=None)

    def test_run_in_worker_when_command_fails_then_false(self, tmp_path):
        error = subprocess.CalledProcessError(2, ["docker"])

        with patch.object(rq.subprocess, "run", side_effect=error):
            assert rq._run_in_worker("false", db_mount=tmp_path, use_dev=True) is False


@pytest.mark.unit
class TestResolveDbMount:
    def test_resolve_db_mount_when_env_set_then_used(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DB_DATA_MOUNT", str(tmp_path))

        assert rq._resolve_db_mount(tmp_path) == tmp_path.resolve()

    def test_resolve_db_mount_when_from_docker_then_inspect_without_shell(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("DB_DATA_MOUNT", raising=False)
        storage = tmp_path / "db" / "qdrant"
        mounts = f'[{{"Destination": "/qdrant/storage", "Source": "{storage}"}}]'

        with patch.object(
            rq.subprocess, "run", return_value=_done(stdout=mounts)
        ) as run:
            resolved = rq._resolve_db_mount(tmp_path)

        assert resolved == (tmp_path / "db").resolve()
        run.assert_called_once_with(
            ["docker", "inspect", "qdrant", "--format", "{{json .Mounts}}"],
            check=True,
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    def test_resolve_db_mount_when_docker_missing_then_raises(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("DB_DATA_MOUNT", raising=False)
        missing = FileNotFoundError(2, "No such file or directory", "docker")

        with patch.object(rq.subprocess, "run", side_effect=missing):
            with pytest.raises(RuntimeError, match="Unable to resolve DB mount"):
                rq._resolve_db_mount(tmp_path)
