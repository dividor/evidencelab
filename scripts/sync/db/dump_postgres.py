import argparse
import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def _load_env() -> Path:
    root_dir = Path(__file__).resolve().parents[3]
    load_dotenv(root_dir / ".env")
    return root_dir


def _compose_base_command(use_prod: bool) -> List[str]:
    """The ``docker compose -f <file>`` words every command starts with."""
    if use_prod:
        compose_file = os.getenv("COMPOSE_FILE", "docker-compose.prod.yml")
        return ["docker", "compose", "-f", compose_file]
    return ["docker", "compose", "-f", "docker-compose.yml"]


def _resolve_output_dir(output_dir: Path, root_dir: Path) -> Path:
    if str(output_dir) == "backups":
        return root_dir / "db" / "backups"
    return output_dir


def _require_value(value: Optional[str], name: str) -> str:
    if value:
        return value
    raise RuntimeError(f"Missing required value: {name}")


def _get_valid_data_sources(root_dir: Path) -> List[str]:
    config_path = root_dir / "config.json"
    if not config_path.exists():
        raise RuntimeError(f"Config file not found: {config_path}")
    with open(config_path, encoding="utf-8") as handle:
        config = json.load(handle)
    datasources = config.get("datasources", {})
    return [
        ds.get("data_subdir")
        for ds in datasources.values()
        if isinstance(ds, dict) and ds.get("data_subdir")
    ]


def _validate_dump_archive(
    *,
    root_dir: Path,
    use_prod: bool,
    dump_path: Path,
) -> None:
    """Validate that the custom-format dump can be read by pg_restore.

    Catches truncated / incomplete dumps early (broken pipe or EOF during
    write would otherwise produce a file that ``pg_dump`` exited cleanly
    on but ``pg_restore`` can't read). The validation copies the dump
    into the postgres container at a scratch path under the data dir
    (writable by the postgres user, and not under ``/tmp``, which bandit
    flags as an insecure temporary path), runs ``pg_restore -l`` against
    it, and removes the scratch copy on the way out — even if validation
    fails. Every command is an argument list run without a shell.
    """
    compose_cmd = _compose_base_command(use_prod)
    dump_name = dump_path.name
    container_dump_path = f"/var/lib/postgresql/data/_dump_validate_{dump_name}"

    copy_cmd = [*compose_cmd, "cp", str(dump_path), f"postgres:{container_dump_path}"]
    copy_result = subprocess.run(copy_cmd, cwd=root_dir)
    if copy_result.returncode != 0:
        raise RuntimeError(
            "Postgres dump validation failed: could not copy dump into container."
        )

    try:
        validate_cmd = [
            *compose_cmd,
            "exec",
            "-T",
            "postgres",
            "pg_restore",
            "-l",
            container_dump_path,
        ]
        validate_result = subprocess.run(
            validate_cmd,
            cwd=root_dir,
            capture_output=True,
            text=True,
        )
        if validate_result.returncode != 0:
            stderr = (validate_result.stderr or "").strip()
            raise RuntimeError(
                "Postgres dump validation failed: pg_restore could not read "
                f"archive. {stderr}"
            )
    finally:
        cleanup_cmd = [
            *compose_cmd,
            "exec",
            "-T",
            "postgres",
            "rm",
            "-f",
            container_dump_path,
        ]
        subprocess.run(cleanup_cmd, cwd=root_dir)


def _pg_dump_command(
    *,
    use_prod: bool,
    db_name: str,
    db_user: str,
    db_password: str,
    data_source: Optional[str],
) -> List[str]:
    """The pg_dump command, run inside the postgres container, as a list."""
    table_flags: List[str] = []
    if data_source:
        table_flags = ["-t", f"docs_{data_source}", "-t", f"chunks_{data_source}"]
    return [
        *_compose_base_command(use_prod),
        "exec",
        "-T",
        "-e",
        f"PGPASSWORD={db_password}",
        "postgres",
        "pg_dump",
        "-U",
        db_user,
        "-d",
        db_name,
        "-F",
        "c",
        *table_flags,
    ]


def dump_postgres(
    *,
    root_dir: Path,
    output_dir: Path,
    db_name: str,
    db_user: str,
    db_password: str,
    use_prod: bool,
    prefix: str = "",
    data_source: Optional[str] = None,
) -> Path:
    output_dir = _resolve_output_dir(output_dir, root_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{data_source}" if data_source else ""
    dir_name = f"postgres_dump_{db_name}{suffix}_{timestamp}"
    if prefix:
        dir_name = f"{prefix}{dir_name}"

    backup_dir = output_dir / dir_name
    backup_dir.mkdir(parents=True, exist_ok=True)
    dump_path = backup_dir / "postgres.dump"

    if data_source:
        logger.info("Dumping tables for data source '%s'...", data_source)
    else:
        logger.info("Dumping full Postgres database...")

    cmd = _pg_dump_command(
        use_prod=use_prod,
        db_name=db_name,
        db_user=db_user,
        db_password=db_password,
        data_source=data_source,
    )
    with open(dump_path, "wb") as handle:
        result = subprocess.run(cmd, cwd=root_dir, stdout=handle)
    if result.returncode != 0:
        raise RuntimeError("Postgres dump failed.")

    if dump_path.stat().st_size == 0:
        raise RuntimeError("Postgres dump is empty.")

    logger.info("Validating dump archive readability with pg_restore...")
    _validate_dump_archive(
        root_dir=root_dir,
        use_prod=use_prod,
        dump_path=dump_path,
    )

    logger.info("Backup location: %s", backup_dir)
    return backup_dir


def main() -> int:
    root_dir = _load_env()
    parser = argparse.ArgumentParser(description="Dump Postgres database to backup.")
    parser.add_argument(
        "--output",
        "-o",
        default="backups",
        help="Output directory (default: db/backups)",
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
        "--prod",
        action="store_true",
        help="Use docker-compose.prod.yml (or COMPOSE_FILE) instead of docker-compose.yml.",
    )
    parser.add_argument(
        "--prefix",
        default="",
        help="Prefix to add to backup directory name.",
    )
    parser.add_argument(
        "--data-source",
        default=None,
        help="Dump only tables for this data source (e.g. wfp, uneg, worldbank).",
    )
    args = parser.parse_args()

    try:
        if args.data_source:
            valid = _get_valid_data_sources(root_dir)
            if args.data_source not in valid:
                raise RuntimeError(
                    f"Unknown data source '{args.data_source}'. "
                    f"Valid sources: {', '.join(sorted(valid))}"
                )

        db_name = _require_value(args.db_name, "POSTGRES_DB")
        db_user = _require_value(args.db_user, "POSTGRES_USER")
        db_password = _require_value(args.db_password, "POSTGRES_PASSWORD")
        dump_postgres(
            root_dir=root_dir,
            output_dir=Path(args.output),
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            use_prod=args.prod,
            prefix=args.prefix,
            data_source=args.data_source,
        )
    except (RuntimeError, OSError) as exc:
        # OSError: docker itself could not be started (for example not
        # installed). With a shell this showed up as exit code 127.
        logger.error(str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
