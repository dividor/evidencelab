import argparse
import logging
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def _load_env() -> Path:
    root_dir = Path(__file__).resolve().parents[3]
    load_dotenv(root_dir / ".env")
    return root_dir


def _compose_base_command(use_dev: bool) -> list[str]:
    if use_dev:
        return ["docker", "compose", "-f", "docker-compose.yml"]
    compose_file = os.getenv("COMPOSE_FILE", "docker-compose.prod.yml")
    return ["docker", "compose", "-f", compose_file]


def _postgres_exec(use_dev: bool, db_password: str) -> list[str]:
    """``docker compose exec`` into the postgres service, with the password set."""
    return _compose_base_command(use_dev) + [
        "exec",
        "-T",
        "-e",
        f"PGPASSWORD={db_password}",
        "postgres",
    ]


# Statements run by psql, which reads them from stdin. The names they use are
# psql variables passed with -v: :'name' puts the value in as a quoted string
# and :"name" as a quoted identifier, so a name is never pasted into the SQL.
TERMINATE_CONNECTIONS_SQL = (
    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
    "WHERE datname = :'db_name' AND pid <> pg_backend_pid();\n"
)
DROP_DATABASE_SQL = 'DROP DATABASE IF EXISTS :"db_name";\n'
CREATE_DATABASE_SQL = 'CREATE DATABASE :"db_name" OWNER :"db_user";\n'
CREATE_EXTENSIONS_SQL = (
    "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm"
)


def _run_psql_script(
    *,
    script: str,
    db_name: str,
    db_user: str,
    db_password: str,
    use_dev: bool,
    cwd: Path,
) -> subprocess.CompletedProcess:
    """Run ``script`` in psql on the maintenance database ``postgres``.

    ON_ERROR_STOP makes psql exit non-zero when a statement fails, as it does
    for a single ``-c`` command.
    """
    cmd = _postgres_exec(use_dev, db_password) + [
        "psql",
        "-U",
        db_user,
        "-d",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        "-v",
        f"db_name={db_name}",
        "-v",
        f"db_user={db_user}",
    ]
    return subprocess.run(cmd, cwd=cwd, input=script, text=True)


def _recreate_database(
    *, db_name: str, db_user: str, db_password: str, use_dev: bool, cwd: Path
) -> None:
    """Drop ``db_name``, create it again empty, and add the extensions it needs."""
    psql_args = {
        "db_name": db_name,
        "db_user": db_user,
        "db_password": db_password,
        "use_dev": use_dev,
        "cwd": cwd,
    }
    logger.info("Dropping and recreating database %s...", db_name)

    # Terminate active connections first
    logger.info("Terminating active connections to %s...", db_name)
    _run_psql_script(script=TERMINATE_CONNECTIONS_SQL, **psql_args)

    if _run_psql_script(script=DROP_DATABASE_SQL, **psql_args).returncode != 0:
        raise RuntimeError("Failed to drop database.")

    if _run_psql_script(script=CREATE_DATABASE_SQL, **psql_args).returncode != 0:
        raise RuntimeError("Failed to create database.")

    # Enable pgvector extension
    ext_cmd = _postgres_exec(use_dev, db_password) + [
        "psql",
        "-U",
        db_user,
        "-d",
        db_name,
        "-c",
        CREATE_EXTENSIONS_SQL,
    ]
    subprocess.run(ext_cmd, cwd=cwd)


def _require_value(value: str | None, name: str) -> str:
    if value:
        return value
    raise RuntimeError(f"Missing required value: {name}")


def _resolve_dump_path(source: Path) -> Path:
    # Handle .zip files by extracting to temp directory
    if source.is_file() and source.suffix == ".zip":
        temp_dir = Path(tempfile.mkdtemp(prefix="postgres_restore_"))
        logger.info("Extracting %s to %s...", source, temp_dir)
        with zipfile.ZipFile(source, "r") as zip_ref:
            zip_ref.extractall(temp_dir)
        # Look for .dump file in extracted contents
        candidates = list(temp_dir.rglob("*.dump"))
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise RuntimeError(f"Multiple .dump files found in {source}")
        raise RuntimeError(f"No .dump file found in {source}")

    if source.is_file():
        return source
    if source.is_dir():
        candidates = list(source.glob("*.dump"))
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise RuntimeError("Multiple .dump files found; pass a single file.")
    raise RuntimeError(f"Unable to resolve Postgres dump from: {source}")


def restore_postgres(
    *,
    source: Path,
    db_name: str,
    db_user: str,
    db_password: str,
    use_dev: bool,
    clean: bool,
) -> None:
    root_dir = Path(__file__).resolve().parents[3]
    dump_path = _resolve_dump_path(source.resolve())
    if not dump_path.exists():
        raise RuntimeError(f"Dump not found: {dump_path}")

    # If clean flag is set, drop and recreate the database
    if clean:
        _recreate_database(
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            use_dev=use_dev,
            cwd=root_dir,
        )

    logger.info("Restoring Postgres database from %s...", dump_path)
    cmd = _postgres_exec(use_dev, db_password) + [
        "pg_restore",
        "-U",
        db_user,
        "-d",
        db_name,
    ]
    with open(dump_path, "rb") as handle:
        result = subprocess.run(cmd, cwd=root_dir, stdin=handle)
    if result.returncode != 0:
        raise RuntimeError("Postgres restore failed.")


def main() -> int:
    # Load .env before parsing args so defaults work
    _load_env()

    parser = argparse.ArgumentParser(description="Restore Postgres from backup.")
    parser.add_argument(
        "--source",
        "-s",
        required=True,
        help="Path to a .dump file, .zip archive, or directory containing a single .dump file.",
    )
    parser.add_argument(
        "--db-name",
        default=os.getenv("POSTGRES_DB"),
        help="Database name (default: POSTGRES_DB)",
    )
    parser.add_argument(
        "--db-user",
        default=os.getenv("POSTGRES_USER"),
        help="Database user (default: POSTGRES_USER)",
    )
    parser.add_argument(
        "--db-password",
        default=os.getenv("POSTGRES_PASSWORD"),
        help="Database password (default: POSTGRES_PASSWORD)",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Drop objects before restore (pg_restore --clean --if-exists).",
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="Use docker-compose.yml instead of docker-compose.prod.yml.",
    )
    args = parser.parse_args()

    try:
        db_name = _require_value(args.db_name, "POSTGRES_DB")
        db_user = _require_value(args.db_user, "POSTGRES_USER")
        db_password = _require_value(args.db_password, "POSTGRES_PASSWORD")
        restore_postgres(
            source=Path(args.source),
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            use_dev=args.dev,
            clean=args.clean,
        )
    except RuntimeError as exc:
        logger.error(str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
