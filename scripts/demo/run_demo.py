#!/usr/bin/env python3
"""
run_demo.py - Interactive demo that guides you through provider setup,
downloads a few documents, and runs the full Evidence Lab pipeline.

Usage:
    python scripts/demo/run_demo.py --mode host
    python scripts/demo/run_demo.py --mode docker
    python scripts/demo/run_demo.py --mode hub        # published image (docker-compose.hub.yml)
    python scripts/demo/run_demo.py --mode host --setup   # Re-run setup
    python scripts/demo/run_demo.py --ci --setup-only     # CI: write .env + config only
    python scripts/demo/run_demo.py --ci --setup-only --provider huggingface

What it does:
    0. Interactive setup: choose provider, enter API keys, write .env
    1. Adds a "demo" datasource entry to config.json with your chosen models.
    2. Downloads documents from the World Bank API.
    3. Runs the full pipeline (on host or in Docker).
    4. Restarts the API so it picks up the new datasource.
"""

import argparse
import base64
import copy
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config.json"
ENV_EXAMPLE = PROJECT_ROOT / ".env.example"
ENV_PATH = PROJECT_ROOT / ".env"
DOWNLOAD_SCRIPT = PROJECT_ROOT / "scripts" / "demo" / "download.py"
HOST_PIPELINE_SCRIPT = PROJECT_ROOT / "scripts" / "pipeline" / "run_pipeline_host.sh"
HUB_COMPOSE_FILE = "docker-compose.hub.yml"
HUB_DEFAULT_PORT = "8080"
HUB_DEFAULT_VERSION = "latest"
HUB_READY_ATTEMPTS = 150  # x 2 s: the API waits for the embedding model first
# The services the API and pipeline wait for. The embedding server is slow on
# first start because it downloads and loads its model.
HUB_DEPENDENCIES = ("postgres", "qdrant", "embedding-server")
HUB_LOGGED_DEPENDENCY = "embedding-server"
# Longer than the embedding server's 15-minute start_period in the compose file.
HUB_DEPENDENCY_TIMEOUT_SECONDS = 20 * 60
DOCKER_INSTALL_URL = "https://docs.docker.com/get-started/get-docker/"
DOCKER_CHECK_TIMEOUT_SECONDS = 30
# Converting one document printed nothing for 185 s on a Mac CPU, so the
# pipeline step says it is still working after this long without output.
QUIET_NOTICE_SECONDS = 60

DEMO_DATASOURCE_KEY = "Demo Data from World Bank"
DEMO_DATA_SUBDIR = "demo"

# ---------------------------------------------------------------------------
# Provider combo definitions
# ---------------------------------------------------------------------------
# Standard AWS settings the Bedrock combo needs, and what to ask for each.
_AWS_ENV = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION")
_AWS_ENV_PROMPTS = (
    "AWS access key ID (IAM user with Amazon Bedrock access)",
    "The matching AWS secret access key",
    "AWS region for Bedrock, for example us-east-2",
)

PROVIDER_COMBOS = [
    {
        "name": "Azure Foundry",
        "description": "Embedding: azure_small, LLM: gpt-4.1-mini, Reranker: Cohere",
        "embedding_model": "azure_small",
        "dense_models": ["azure_small"],
        "summarize_dense": "azure_small",
        "llm_model_id": "gpt-4.1-mini",
        "llm_provider": "azure_foundry",
        "reranker": "Cohere-rerank-v4.0-fast",
        "required_env": ["AZURE_FOUNDRY_KEY", "AZURE_FOUNDRY_ENDPOINT"],
        "env_prompts": {
            "AZURE_FOUNDRY_KEY": "Azure Foundry API key",
            "AZURE_FOUNDRY_ENDPOINT": "Azure Foundry endpoint URL",
        },
    },
    {
        "name": "Huggingface",
        "description": (
            "Embedding: e5_large (local), LLM: Qwen3-Next 80B (deepinfra), Reranker: Jina"
        ),
        "embedding_model": "e5_large",
        "dense_models": ["e5_large"],
        "summarize_dense": "e5_large",
        "llm_model_id": "Qwen/Qwen3-Next-80B-A3B-Instruct",
        "llm_provider": "huggingface",
        "reranker": "jinaai/jina-reranker-v2-base-multilingual",
        "required_env": ["HUGGINGFACE_API_KEY"],
        "env_prompts": {
            "HUGGINGFACE_API_KEY": (
                "Huggingface API token (needs Inference Provider access)"
            ),
        },
    },
    {
        "name": "Google Vertex",
        "description": (
            "Embedding: google_gemini_1536, LLM: Gemini 3.8 Flash, "
            "Reranker: Vertex AI"
        ),
        "embedding_model": "google_gemini_1536",
        "dense_models": ["google_gemini_1536"],
        "summarize_dense": "google_gemini_1536",
        "llm_model_id": "gemini-3.8-flash",
        "llm_provider": "google_vertex",
        "reranker": "vertex-ai-ranker",
        "required_env": [],
        "env_prompts": {},
        "setup_instructions": ("Run: gcloud auth application-default login"),
    },
    {
        "name": "AWS Bedrock",
        "description": (
            "Embedding: Titan Text Embeddings V2, LLM: Amazon Nova 2 Lite, "
            "Reranker: Amazon Rerank 1.0"
        ),
        "embedding_model": "aws_titan_v2",
        "dense_models": ["aws_titan_v2"],
        "summarize_dense": "aws_titan_v2",
        "llm_model_id": "nova-2-lite",
        "llm_provider": "aws_bedrock",
        "reranker": "amazon-rerank-1.0-bedrock",
        "required_env": list(_AWS_ENV),
        "env_prompts": dict(zip(_AWS_ENV, _AWS_ENV_PROMPTS)),
    },
]


# ---------------------------------------------------------------------------
# Interactive setup
# ---------------------------------------------------------------------------
def _generate_fernet_key():
    """Generate a Fernet-compatible 32-byte base64url key (no extra dependencies)."""
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def _ci_select_provider(provider=None):
    """For CI: pick the combo for ``provider``, or else the first whose env is set.

    ``provider`` is a combo's ``llm_provider`` (e.g. "huggingface"). Naming
    one lets CI test each combo even when several providers' keys are set.
    """
    if provider:
        for combo in PROVIDER_COMBOS:
            if combo["llm_provider"] == provider:
                return combo
        known = ", ".join(c["llm_provider"] for c in PROVIDER_COMBOS)
        print(f"ERROR: unknown --provider '{provider}'. Choose one of: {known}")
        sys.exit(1)
    for combo in PROVIDER_COMBOS:
        if all(os.environ.get(k) for k in combo["required_env"]):
            return combo
    return PROVIDER_COMBOS[0]


def _ci_collect_keys(combo):
    """For CI: read provider-specific keys from the environment. Fail loudly if missing."""
    collected = {}
    for env_var in combo["required_env"]:
        value = os.environ.get(env_var, "")
        if not value:
            print(f"ERROR: --ci mode requires {env_var} to be set in the environment.")
            sys.exit(1)
        collected[env_var] = value
    return collected


def _env_file_value(key):
    """Return the last non-commented ``key=`` value in .env, unquoted, or ''."""
    if not ENV_PATH.exists():
        return ""
    value = ""
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
    return value


def prompt_provider():
    """Ask user to choose a provider combo."""
    print("Which provider would you like to use?\n")
    for i, combo in enumerate(PROVIDER_COMBOS, 1):
        rec = " (Recommended)" if i == 1 else ""
        print(f"  [{i}] {combo['name']}{rec}")
        print(f"      {combo['description']}")
        if combo["required_env"]:
            print(f"      Requires: {', '.join(combo['required_env'])}")
        if combo.get("setup_instructions"):
            print(f"      Setup: {combo['setup_instructions']}")
        print()

    while True:
        choice = input("Choice [1]: ").strip() or "1"
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(PROVIDER_COMBOS):
                return PROVIDER_COMBOS[idx]
        except ValueError:
            pass
        print(f"  Please enter 1-{len(PROVIDER_COMBOS)}")


def prompt_api_keys(combo):
    """Prompt for the provider-specific API keys. Returns a dict."""
    collected = {}

    if combo.get("setup_instructions"):
        print(f"\n  Note: {combo['setup_instructions']}")
        input("  Press Enter when ready...")

    for env_var, description in combo["env_prompts"].items():
        while True:
            value = input(f"\n  {description}\n  {env_var}: ").strip()
            if value:
                collected[env_var] = value
                break
            print("  (required)")

    return collected


def prompt_qdrant_key():
    """Prompt for Qdrant API key, or auto-generate one."""
    value = input("\nQdrant API key (leave blank to auto-generate): ").strip()
    if not value:
        value = secrets.token_hex(32)
        print("  Generated a random key")
    return value


# The settings the setup fills in itself, in the order the summary lists them.
_AUTO_GENERATED = (
    "API_SECRET_KEY",
    "AUTH_SECRET_KEY",
    "REACT_APP_API_KEY",
    "KEY_ENCRYPTION_KEY",
    "POSTGRES_PASSWORD",
)


def _summary_lines(combo, kept, qdrant_source):
    """The configuration summary: each setting's name and where its value came
    from. No part of a value is shown, because terminal output stays in the
    scrollback and ends up in screen shares, recordings and logs."""
    sources = [(name, "entered") for name in combo["env_prompts"]]
    sources.append(("QDRANT_API_KEY", qdrant_source))
    sources += [
        (name, "kept from .env" if name in kept else "auto-generated")
        for name in _AUTO_GENERATED
    ]
    lines = [f"  Provider:        {combo['name']}"]
    return lines + [f"  {name + ':':23s} [{source}]" for name, source in sources]


def interactive_setup(ci_mode=False, provider=None):
    """Run the full interactive setup flow. Returns (combo, env_vars).

    In CI mode (--ci), all prompts are skipped: the provider is ``provider``
    when given, otherwise auto-selected from available environment variables;
    provider-specific keys are read from the environment, and all generated
    secrets are written to .env without asking for confirmation.
    """
    print()
    print("=" * 60)
    print("  Evidence Lab - Interactive Setup")
    print("=" * 60)
    print()

    if ci_mode:
        # 1. Auto-select provider
        combo = _ci_select_provider(provider)
        how = "chosen with --provider" if provider else "auto-selected"
        print(f"  Provider: {combo['name']} ({how})\n")

        # 2. Provider-specific keys from environment
        env_vars = _ci_collect_keys(combo)

        # 3. Qdrant key — re-use env if set, otherwise generate
        env_vars["QDRANT_API_KEY"] = os.environ.get(
            "QDRANT_API_KEY"
        ) or secrets.token_hex(32)

        # 4. Docker service hostname — inside containers postgres is reachable
        #    via the service name "postgres", not "localhost".  Writing this to
        #    .env ensures docker-compose expands ${POSTGRES_HOST:-postgres}
        #    correctly even when .env.example has POSTGRES_HOST=localhost.
        env_vars["POSTGRES_HOST"] = "postgres"
    else:
        # 1. Provider selection
        combo = prompt_provider()
        print(f"\n  Selected: {combo['name']}\n")

        # 2. Provider-specific API keys
        env_vars = prompt_api_keys(combo)

        # 3. Qdrant API key
        env_vars["QDRANT_API_KEY"] = prompt_qdrant_key()

    # 4. Auto-generate application secrets
    #    In CI mode, re-use env var if already set (so callers can pin values).
    #    A secret already in .env is kept: Postgres stores its password when the
    #    database is first created, so a new one would lock out existing data.
    kept = set()

    def _gen_or_env(key, generator):
        if ci_mode and os.environ.get(key):
            return os.environ[key]
        existing = _env_file_value(key)
        if existing:
            kept.add(key)
            return existing
        return generator()

    env_vars["API_SECRET_KEY"] = _gen_or_env(
        "API_SECRET_KEY", lambda: secrets.token_hex(32)
    )
    env_vars["AUTH_SECRET_KEY"] = _gen_or_env(
        "AUTH_SECRET_KEY", lambda: secrets.token_hex(32)
    )
    # The web interface's key is built into the page, so anyone who opens it
    # can read it. Keep it separate from API_SECRET_KEY: the API accepts both,
    # while MCP and A2A refuse the public one.
    env_vars["REACT_APP_API_KEY"] = _gen_or_env(
        "REACT_APP_API_KEY", lambda: secrets.token_hex(32)
    )
    env_vars["KEY_ENCRYPTION_KEY"] = _gen_or_env(
        "KEY_ENCRYPTION_KEY", _generate_fernet_key
    )
    env_vars["POSTGRES_PASSWORD"] = _gen_or_env(
        "POSTGRES_PASSWORD", lambda: secrets.token_hex(16)
    )

    if not ci_mode:
        # 5. Confirmation
        print(
            "  API_SECRET_KEY, AUTH_SECRET_KEY, KEY_ENCRYPTION_KEY and "
            "POSTGRES_PASSWORD: kept from .env when set, otherwise generated"
        )
        print()
        print("-" * 60)
        print("  Configuration summary:")
        generated_qdrant = len(env_vars["QDRANT_API_KEY"]) == 64
        qdrant_source = "auto-generated" if generated_qdrant else "entered"
        for line in _summary_lines(combo, kept, qdrant_source):
            print(line)
        print("-" * 60)

        if ENV_PATH.exists():
            confirm = (
                input("\n  .env already exists. Update the above variables? [Y/n]: ")
                .strip()
                .lower()
            )
            if confirm in ("n", "no"):
                print("  Keeping existing .env unchanged")
                return combo, env_vars
        else:
            confirm = input("\n  Write to .env? [Y/n]: ").strip().lower()
            if confirm in ("n", "no"):
                print("  Skipped writing .env")
                return combo, env_vars

    # 6. Write .env
    write_env_file(env_vars)
    print(f"  Wrote {ENV_PATH}")
    return combo, env_vars


def write_env_file(env_vars):
    """Update .env with the provided values.

    If .env exists, only the specified keys are updated in-place (all other
    content is preserved). If .env does not exist, it is created from
    .env.example with the keys filled in.
    """
    if ENV_PATH.exists():
        content = ENV_PATH.read_text(encoding="utf-8")
    else:
        content = ENV_EXAMPLE.read_text(encoding="utf-8")

    for key, value in env_vars.items():
        # Match lines like KEY= or KEY=existing_value (not commented out)
        pattern = rf"^({re.escape(key)}\s*=)(.*)$"
        replacement = rf"\g<1>{value}"
        content, count = re.subn(pattern, replacement, content, flags=re.MULTILINE)
        if count == 0:
            # Key not found in file, append it
            content += f"\n{key}={value}\n"

    ENV_PATH.write_text(content, encoding="utf-8")


# ---------------------------------------------------------------------------
# Config management
# ---------------------------------------------------------------------------
def load_config():
    """Load the project config.json."""
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(config):
    """Write config.json back to disk."""
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")


def make_combo_default(config, combo):
    """Use the selected provider for the demo's reranker and citation checker.

    The UI, MCP and A2A use the default combo. Set its reranker to the one
    declared by the demo provider so it works with the credentials that the
    demo asks for. Return True if config.json changed.
    """
    provider_name = combo["name"]
    combos = config.get("ui_model_combos", {})
    if provider_name not in combos:
        print(f"ERROR: config.json has no '{provider_name}' entry in ui_model_combos.")
        sys.exit(1)
    changed = False
    for name, combo_config in combos.items():
        wanted = name == provider_name
        if bool(combo_config.get("default")) == wanted:
            continue
        if wanted:
            combo_config["default"] = True
        else:
            del combo_config["default"]
        changed = True
    if changed:
        print(f"  Default model combo set to '{provider_name}'")

    selected_combo = combos[provider_name]
    reranker = combo["reranker"]
    if selected_combo.get("reranker_model") != reranker:
        selected_combo["reranker_model"] = reranker
        print(f"  Demo reranker set to '{reranker}'")
        changed = True

    assistant = config.setdefault("application", {}).setdefault("assistant", {})
    brief_model = (
        selected_combo.get("assistant_model") or selected_combo["summarization_model"]
    )
    citation_checker = brief_model["model"]
    if assistant.get("citation_check_model") != citation_checker:
        assistant["citation_check_model"] = citation_checker
        print(f"  Demo citation checker set to '{citation_checker}'")
        changed = True
    return changed


def ensure_demo_datasource(config, combo):
    """Add the demo datasource to config.json using the selected provider.

    Clones the World Bank datasource config and adjusts models, data_subdir,
    and download settings for demo use.
    """
    datasources = config.get("datasources", {})

    if DEMO_DATASOURCE_KEY in datasources:
        print(f"  '{DEMO_DATASOURCE_KEY}' datasource already exists in config.json")
        return False

    # Find World Bank config to clone
    wb_key = None
    for key in datasources:
        if datasources[key].get("data_subdir") == "worldbank":
            wb_key = key
            break

    if wb_key is None:
        print("ERROR: Could not find a World Bank datasource in config.json to clone.")
        sys.exit(1)

    demo_config = copy.deepcopy(datasources[wb_key])

    # Override data directory and queries
    demo_config["data_subdir"] = DEMO_DATA_SUBDIR
    demo_config["example_queries"] = [
        "What types of fraud are most commonly reported?",
        "How does the World Bank investigate allegations of corruption?",
    ]

    # Point download at the demo downloader
    demo_config["pipeline"]["download"] = {
        "command": "scripts/demo/download.py",
        "args": ["--data-dir", "{data_dir}", "--limit", "{num_records}"],
    }

    # Apply provider-specific model config
    pipeline = demo_config["pipeline"]

    # Index: dense models
    pipeline["index"]["dense_models"] = combo["dense_models"]

    # Summarize: LLM and dense model
    pipeline["summarize"]["dense_model"] = combo["summarize_dense"]
    pipeline["summarize"]["llm_model"] = {
        "model": combo["llm_model_id"],
        "provider": combo["llm_provider"],
        "temperature": 0.2,
        "max_tokens": 2000,
    }

    # Tag: LLM and dense model
    pipeline["tag"]["dense_model"] = combo["summarize_dense"]
    pipeline["tag"]["llm_model"] = {
        "model": combo["llm_model_id"],
        "provider": combo["llm_provider"],
        "temperature": 0.0,
        "max_tokens": 4000,
    }

    datasources[DEMO_DATASOURCE_KEY] = demo_config
    config["datasources"] = datasources
    print(f"  Added '{DEMO_DATASOURCE_KEY}' datasource to config.json")
    print(
        f"  Models: embedding={combo['embedding_model']}, "
        f"llm={combo['llm_model_id']}"
    )
    return True


# ---------------------------------------------------------------------------
# Pipeline execution
# ---------------------------------------------------------------------------
def download_documents(num_docs):
    """Run the demo downloader to fetch documents."""
    data_dir = PROJECT_ROOT / "data" / DEMO_DATA_SUBDIR
    cmd = [
        sys.executable,
        str(DOWNLOAD_SCRIPT),
        "--limit",
        str(num_docs),
        "--data-dir",
        str(data_dir),
    ]
    print(f"  Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if result.returncode != 0:
        print("ERROR: Download failed.")
        sys.exit(1)


def run_pipeline_docker(num_docs):
    """Run the full pipeline inside the Docker pipeline container."""
    cmd = [
        "docker",
        "compose",
        "exec",
        "pipeline",
        "python",
        "-m",
        "pipeline.orchestrator",
        "--data-source",
        DEMO_DATA_SUBDIR,
        "--num-records",
        str(num_docs),
        "--skip-download",
    ]
    print(f"  Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if result.returncode != 0:
        print("ERROR: Pipeline failed. Are Docker services running?")
        print("       Try: docker compose up -d --build")
        sys.exit(1)


def run_pipeline_host(num_docs):
    """Run the full pipeline on the host using the local .venv."""
    cmd = [
        str(HOST_PIPELINE_SCRIPT),
        "--data-source",
        DEMO_DATA_SUBDIR,
        "--num-records",
        str(num_docs),
        "--skip-download",
    ]
    print(f"  Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if result.returncode != 0:
        print("ERROR: Pipeline failed.")
        print("       Check that infrastructure services are running:")
        print("       docker compose up -d qdrant postgres")
        sys.exit(1)


def http_get_status(url, headers=None, timeout=3):
    """Send a GET to an http or https URL and return the HTTP status code.

    Uses http.client so the script needs nothing beyond the standard
    library, and so only http and https URLs can be opened. Redirects are
    not followed. Raises OSError or http.client.HTTPException when the
    server can't be reached or answers with something that isn't HTTP.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "http":
        connection_class = http.client.HTTPConnection
    elif parts.scheme == "https":
        connection_class = http.client.HTTPSConnection
    else:
        raise ValueError(f"Only http and https URLs can be checked, got {url!r}")
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    connection = connection_class(parts.hostname, parts.port, timeout=timeout)
    try:
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def start_services():
    """Start embedding server, API, and UI, then wait for the API to be ready."""
    # Ensure the Docker embedding server, API, and UI are running
    print("  Starting embedding-server, API, and UI...")
    subprocess.run(
        ["docker", "compose", "up", "-d", "embedding-server", "api", "ui"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )

    # Read API key from .env for health check
    api_key = ""
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text().splitlines():
            if line.startswith("API_SECRET_KEY="):
                api_key = line.split("=", 1)[1].strip()
                break

    print("  Waiting for API to become ready", end="", flush=True)
    for _ in range(90):
        time.sleep(2)
        print(".", end="", flush=True)
        try:
            status = http_get_status(
                "http://localhost:8000/",
                headers={"X-API-Key": api_key} if api_key else {},
            )
            if status == 200:
                print(" ready!")
                return
        except (http.client.HTTPException, OSError):
            pass
    print(" ready!")


def run_local_demo(args):
    """Download, process and serve the demo on the host or the dev Docker stack."""
    if args.skip_download:
        print("[2/4] Skipping download (--skip-download)")
    else:
        print(f"[2/4] Downloading {args.num_docs} documents from World Bank API...")
        download_documents(args.num_docs)
    print()
    if args.skip_pipeline:
        print("[3/4] Skipping pipeline (--skip-pipeline)")
    else:
        print(f"[3/4] Running pipeline on {args.num_docs} documents ({args.mode})...")
        if args.mode == "host":
            print(
                "       (Ensure infrastructure: docker compose up -d qdrant postgres)"
            )
            run_pipeline_host(args.num_docs)
        else:
            print("       (Ensure Docker: docker compose up -d --build)")
            run_pipeline_docker(args.num_docs)
    print()
    print("[4/4] Starting services...")
    start_services()
    return "http://localhost:3000"


# ---------------------------------------------------------------------------
# Published image (docker-compose.hub.yml)
# ---------------------------------------------------------------------------
def _env_setting(key):
    """Return ``key`` from the environment, else from .env, else ''.

    Compose reads both, with the environment winning, so this mirrors what
    ``docker compose`` will use.
    """
    return os.environ.get(key) or _env_file_value(key)


def resolve_hub_version(requested):
    """Pick the image tag: --version, else EVIDENCELAB_VERSION, else latest."""
    return requested or _env_setting("EVIDENCELAB_VERSION") or HUB_DEFAULT_VERSION


def _hub_compose(*args):
    """Build a docker compose command for the published-image stack."""
    return ["docker", "compose", "-f", HUB_COMPOSE_FILE, *args]


def _run_hub(cmd, failure):
    """Run a hub compose command from the project root; stop on failure."""
    print(f"  Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if result.returncode != 0:
        print(f"ERROR: {failure}")
        sys.exit(1)


def _docker_problem(problem, action):
    """Explain why Docker cannot be used, then stop."""
    print()
    print(f"ERROR: {problem}")
    print(f"       {action}")
    print(f"       Get Docker Desktop: {DOCKER_INSTALL_URL}")
    sys.exit(1)


def _docker_command_works(cmd):
    """Return True if a Docker command exits cleanly within the time limit."""
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=DOCKER_CHECK_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def check_docker():
    """Stop with instructions unless Docker, Compose and the Docker engine work.

    Runs before any questions, so nobody types an API key only to find
    Docker missing.
    """
    if shutil.which("docker") is None:
        _docker_problem(
            "Docker is not installed.",
            "Install Docker Desktop, start it, then run this script again.",
        )
    if not _docker_command_works(["docker", "compose", "version"]):
        _docker_problem(
            "Docker Compose is not available.",
            "Docker Desktop includes it. Install or update Docker Desktop.",
        )
    if not _docker_command_works(["docker", "info"]):
        _docker_problem(
            "Docker is installed but not running.",
            "Start Docker Desktop, wait until it shows Docker is running, "
            "then run this script again.",
        )


def _hub_dependency_states():
    """Return {service: "state health"} for the services the pipeline needs."""
    result = subprocess.run(
        _hub_compose("ps", "--all", "--format", "{{.Service}} {{.State}} {{.Health}}"),
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print("ERROR: Could not read the state of the services.")
        print(result.stderr.strip())
        sys.exit(1)
    states = {}
    for line in result.stdout.splitlines():
        service, _, status = line.strip().partition(" ")
        if service in HUB_DEPENDENCIES:
            states[service] = status
    return states


def _hub_dependency_problem(states):
    """Return a message if a service stopped or failed its health check."""
    for service in HUB_DEPENDENCIES:
        status = states.get(service, "")
        if status.startswith(("exited", "dead")) or status.endswith("unhealthy"):
            return f"The {service} service is {status}."
    return None


def _hub_dependencies_ready(states):
    return all(states.get(service) == "running healthy" for service in HUB_DEPENDENCIES)


def _wait_until_dependencies_ready(timeout, delay):
    """Poll the services until all are healthy; stop on failure or timeout."""
    deadline = time.monotonic() + timeout
    while True:
        states = _hub_dependency_states()
        if _hub_dependencies_ready(states):
            return
        problem = _hub_dependency_problem(states)
        if problem is None and time.monotonic() >= deadline:
            problem = f"The services were not ready after {timeout // 60} minutes."
        if problem:
            print()
            print(f"ERROR: {problem}")
            print(
                f"       Check the log: docker compose -f {HUB_COMPOSE_FILE} "
                f"logs {HUB_LOGGED_DEPENDENCY}"
            )
            sys.exit(1)
        time.sleep(delay)


def wait_for_hub_dependencies(timeout=HUB_DEPENDENCY_TIMEOUT_SECONDS, delay=5.0):
    """Start the database, vector store and embedding server and wait for them.

    The pipeline and API wait for these too, but silently: on a first run the
    embedding server takes minutes to download and load its model, and the
    script looked hung. Its log is shown until everything is healthy.
    """
    _run_hub(
        _hub_compose("up", "-d", *HUB_DEPENDENCIES),
        "Could not start the database, vector store and embedding server.",
    )
    if _hub_dependencies_ready(_hub_dependency_states()):
        print("  Database, vector store and embedding server are ready.")
        return
    print(
        "  Waiting for the embedding server to load its model. The first start "
        "downloads it, which can take several minutes. Its log follows."
    )
    follower = subprocess.Popen(
        _hub_compose("logs", "--follow", "--tail", "20", HUB_LOGGED_DEPENDENCY),
        cwd=str(PROJECT_ROOT),
    )
    try:
        _wait_until_dependencies_ready(timeout, delay)
    finally:
        follower.terminate()
        follower.wait()
    print("  Database, vector store and embedding server are ready.")


def _pump_output(stream, last_output):
    """Copy raw bytes to the terminal, so progress bars still redraw in place."""
    while True:
        chunk = os.read(stream.fileno(), 4096)
        if not chunk:
            return
        sys.stdout.flush()
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        last_output[0] = time.monotonic()


def _quiet_notice(quiet_seconds):
    minutes = int(quiet_seconds // 60)
    unit = "minute" if minutes == 1 else "minutes"
    print(
        f"  Still working: no new output for {minutes} {unit}. Converting a "
        "long document can take several minutes.",
        flush=True,
    )


def run_streaming(cmd, quiet_after=QUIET_NOTICE_SECONDS, check_every=5.0):
    """Run ``cmd``, show its output as it arrives, and say when it goes quiet.

    Returns the exit code.
    """
    proc = subprocess.Popen(
        cmd, cwd=str(PROJECT_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    last_output = [time.monotonic()]
    pump = threading.Thread(target=_pump_output, args=(proc.stdout, last_output))
    pump.start()
    last_notice = 0.0
    while True:
        try:
            returncode = proc.wait(timeout=check_every)
            break
        except subprocess.TimeoutExpired:
            now = time.monotonic()
            quiet = now - last_output[0]
            if quiet >= quiet_after and now - last_notice >= quiet_after:
                _quiet_notice(quiet)
                last_notice = now
    pump.join()
    proc.stdout.close()
    return returncode


def migrate_hub_database():
    """Create or update the database tables before the pipeline writes to them.

    The API does this when it starts, but the demo runs the pipeline before
    the API has ever started, and the pipeline then logged a traceback for
    every document when it recorded LLM usage in the missing user_activity
    table.
    """
    _run_hub(
        _hub_compose(
            "--profile",
            "pipeline",
            "run",
            "--rm",
            "--no-deps",
            "pipeline",
            "alembic",
            "upgrade",
            "head",
        ),
        "Database migrations failed.",
    )


def download_documents_hub(num_docs):
    """Download the demo documents inside the published image.

    The image already has the downloader's dependencies, so the host needs
    nothing beyond Docker. Files land in DATA_MOUNT_PATH (default ./data).
    """
    _run_hub(
        _hub_compose(
            "--profile",
            "pipeline",
            "run",
            "--rm",
            "--no-deps",
            "pipeline",
            "python",
            "scripts/demo/download.py",
            "--limit",
            str(num_docs),
            "--data-dir",
            f"/app/data/{DEMO_DATA_SUBDIR}",
        ),
        "Download failed.",
    )


def run_pipeline_hub(num_docs):
    """Run the pipeline in the published image, showing its log as it runs."""
    print("  The pipeline log follows. Parsing a document can take several minutes.")
    cmd = _hub_compose(
        "--profile",
        "pipeline",
        "run",
        "--rm",
        # No pseudo-terminal: the output goes through run_streaming.
        "--no-TTY",
        "pipeline",
        "python",
        "-m",
        "pipeline.orchestrator",
        "--data-source",
        DEMO_DATA_SUBDIR,
        "--num-records",
        str(num_docs),
        "--skip-download",
    )
    print(f"  Running: {' '.join(cmd)}")
    if run_streaming(cmd) != 0:
        print(
            "ERROR: Pipeline failed. Check the services with: "
            f"docker compose -f {HUB_COMPOSE_FILE} ps"
        )
        sys.exit(1)


def wait_for_hub_api(port, attempts=HUB_READY_ATTEMPTS, delay=2.0):
    """Wait until the API answers through the web interface; stop if it never does."""
    url = f"http://localhost:{port}/api/health"
    print(f"  Waiting for {url}", end="", flush=True)
    for _ in range(attempts):
        try:
            if http_get_status(url) == 200:
                print(" ready!")
                return
        except (http.client.HTTPException, OSError):
            pass
        print(".", end="", flush=True)
        time.sleep(delay)
    print()
    print(f"ERROR: The API did not answer at {url}.")
    print(f"       Check its log: docker compose -f {HUB_COMPOSE_FILE} logs api")
    sys.exit(1)


def start_services_hub():
    """Rebuild the web interface and restart the API so both see config.json.

    The demo data source was just added to config.json. The API, MCP server
    and pipeline read it at start-up; the web interface bakes it in at build
    time, so it is rebuilt.
    """
    _run_hub(
        _hub_compose("up", "-d", "--build", "ui"),
        "Could not build or start the web interface.",
    )
    _run_hub(
        _hub_compose("up", "-d", "--force-recreate", "api", "mcp"),
        "Could not restart the API and MCP server.",
    )
    port = _env_setting("EVIDENCELAB_PORT") or HUB_DEFAULT_PORT
    wait_for_hub_api(port)
    return port


def run_hub_demo(args):
    """Download, process and serve the demo with the published image."""
    if args.skip_download:
        print("[2/4] Skipping download (--skip-download)")
    else:
        print(f"[2/4] Downloading {args.num_docs} documents from World Bank API...")
        download_documents_hub(args.num_docs)
    print()
    print("Starting the database, vector store and embedding server...")
    wait_for_hub_dependencies()
    print("Preparing the database...")
    migrate_hub_database()
    print()
    if args.skip_pipeline:
        print("[3/4] Skipping pipeline (--skip-pipeline)")
    else:
        print(f"[3/4] Running pipeline on {args.num_docs} documents (hub)...")
        run_pipeline_hub(args.num_docs)
    print()
    print("[4/4] Starting services...")
    return f"http://localhost:{start_services_hub()}"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Run the Evidence Lab demo: interactive setup, download "
        "documents, and process them through the pipeline.",
    )
    parser.add_argument(
        "--mode",
        choices=["host", "docker", "hub"],
        default="host",
        help=(
            "Run pipeline on host (.venv), in the development Docker stack, "
            "or with the published image via docker-compose.hub.yml "
            "(default: host)"
        ),
    )
    parser.add_argument(
        "--num-docs",
        type=int,
        default=3,
        help="Number of documents to download and process (default: 3)",
    )
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip downloading documents (use previously downloaded files)",
    )
    parser.add_argument(
        "--skip-pipeline",
        action="store_true",
        help="Skip running the pipeline (only download documents and add config)",
    )
    parser.add_argument(
        "--ci",
        action="store_true",
        help=(
            "Non-interactive CI mode: auto-select provider from env vars, "
            "skip all prompts, write .env without confirmation"
        ),
    )
    parser.add_argument(
        "--setup-only",
        action="store_true",
        help="Write .env and configure config.json then exit (no download, pipeline, or services)",
    )
    parser.add_argument(
        "--version",
        help=(
            "With --mode hub: the published image tag to run, for example "
            "1.6.5, 1.6.6-rc.1 or main (default: EVIDENCELAB_VERSION, else latest)"
        ),
    )
    parser.add_argument(
        "--provider",
        choices=[c["llm_provider"] for c in PROVIDER_COMBOS],
        help="With --ci: use this provider's combo instead of auto-selecting",
    )
    args = parser.parse_args()
    if args.provider and not args.ci:
        parser.error("--provider is only used with --ci")
    if args.version and args.mode != "hub":
        parser.error("--version is only used with --mode hub")

    if args.mode in ("hub", "docker") and not args.setup_only:
        check_docker()

    # Step 0: Interactive setup (always runs)
    combo, _ = interactive_setup(ci_mode=args.ci, provider=args.provider)
    if args.mode == "hub":
        # Saved so later `docker compose -f docker-compose.hub.yml ...`
        # commands need no EVIDENCELAB_VERSION prefix.
        version = resolve_hub_version(args.version)
        write_env_file({"EVIDENCELAB_VERSION": version})
        print(f"  Published image tag: {version} (EVIDENCELAB_VERSION in .env)")

    print()
    print("=" * 60)
    print(f"  Evidence Lab Demo (mode: {args.mode})")
    print("=" * 60)
    print()

    # Step 1: Ensure demo datasource in config.json
    print("[1/4] Configuring demo datasource...")
    config = load_config()
    added = ensure_demo_datasource(config, combo)
    combo_changed = make_combo_default(config, combo)
    if added or combo_changed:
        save_config(config)
    print()

    if args.setup_only:
        print(
            "Setup complete (--setup-only). Skipping download, pipeline, and services."
        )
        sys.exit(0)

    # Steps 2-4: download, pipeline, services
    url = run_hub_demo(args) if args.mode == "hub" else run_local_demo(args)
    print()

    print("=" * 60)
    print("  Demo complete!")
    print()
    print(f"  Open {url} to explore the results.")
    print(f"  Select the '{DEMO_DATASOURCE_KEY}' data source in the UI.")
    print("=" * 60)


if __name__ == "__main__":
    main()
