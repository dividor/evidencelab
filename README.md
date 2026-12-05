# Evidence Lab

[![CI](https://github.com/dividor/evidencelab/actions/workflows/ci.yml/badge.svg)](https://github.com/dividor/evidencelab/actions/workflows/ci.yml)
[![Python Version](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/12335/badge)](https://www.bestpractices.dev/projects/12335)

> 📖 **Comprehensive documentation** is available at [evidencelab.ai/docs](https://evidencelab.ai/docs), sourced from the [`docs/`](docs/) folder in this repository.
>
> 📰 **More about the project**, a walkthrough video and news of each release are at [astrobagel.com/projects/evidence-lab](https://www.astrobagel.com/projects/evidence-lab/).

## Introduction

![Evidence Lab](docs/images/evidence-lab.png)

Evidence Lab is a free open source platform that provides a document pipeline, search, and AI-powered information discovery tools. The aim is to provide a quick start for those looking to use AI with their documents and a place where new ideas can be tested.

You can run the code yourself, or explore the online version at [evidencelab.ai](https://evidencelab.ai) which has so far been populated with about 20,000 United Nations humanitarian evaluation reports sourced from the [United Nations Evaluation Group](https://www.un.org/evaluations). See [Data](ui/frontend/public/docs/data.md) for more information on these amazing documents.

If you would like to have your public documents added to Evidence Lab, or would like to contribute to the project, please reach out to [evidencelab@astrobagel.com](mailto:evidencelab@astrobagel.com).

Also, for the latest news check out the [AstroBagel Blog](https://medium.com/@astrobagel).

## Philosophy

Evidence Lab grew out of research work for the [AstroBagel Blog](https://medium.com/@astrobagel). The core design principles are:

* **Runs on a desktop** — the full pipeline can process 20,000 30-page documents in a week on an Apple M4 Pro mini, for less than $50
* **Configurable** — point it at a folder of PDFs and configure via a single `config.json`
* **Progressive complexity** — start with simple parsing and layer on richer features (image annotation, reranking) later without re-processing
* **Model-agnostic** — supports both open-source and proprietary embedding and LLM models
* **Observable** — built-in tools for monitoring pipeline progress and exploring AI retrieval quality

Some lofty, often conflicting, goals! Always a work in progress, and low-cost high-speed processing which runs on a desktop computer, does come with a few shortcuts. To run on a modest server, the user interface might not be the fastest out there (but can be if you add more processing power), and in not using expensive LLMs for parsing (only cheap ones!), the ingestion had to be tuned to the document data styles. That said, the design has tried to allow for future improvements.

## Features

<a href="https://www.astrobagel.com/projects/evidence-lab/#walkthrough"><img src="docs/images/demo/evidence-lab-cover.jpg" alt="Watch the Evidence Lab walkthrough" width="600"></a>

[▶ Watch the walkthrough](https://www.astrobagel.com/projects/evidence-lab/#walkthrough) (5 minutes)

### Document pipeline

- Parses PDF and Word files with Docling, keeping the document's structure
- Detects footnotes, references, images and tables
- Extracts tables, with more thorough (and more expensive) processing when needed
- Summarizes each document with AI, by map-reduce or in a single prompt (`summarize.mode`)
- Tags documents with AI
- Indexes with open models (Hugging Face) or hosted ones (Azure Foundry, Google Vertex, Amazon Bedrock, any OpenAI-compatible endpoint), and can be extended to others

### User interface

<table>
  <tr>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/search.gif" alt="Search results with an AI summary, then a result opening at the cited page with the passage highlighted" width="280"><br><b>Search</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/research-assistant.gif" alt="The Research Assistant answering how UNICEF helped children return to school after the 2021 earthquake in Haiti, with citations" width="280"><br><b>Research Assistant</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/brief.gif" alt="A brief on keeping displaced children in school, with AI researching each section of its outline" width="280"><br><b>Brief</b></td>
  </tr>
  <tr>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/heatmapper.gif" alt="Heatmapper counting documents by organization and year, then opening one cell's documents with their AI summaries" width="280"><br><b>Heatmapper</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/environment.gif" alt="LLM usage by user, and the estimated electricity, emissions and water behind it" width="280"><br><b>Environmental impact</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/pipeline.gif" alt="The document pipeline status page: totals, and documents flowing through each processing stage" width="280"><br><b>Pipeline</b></td>
  </tr>
  <tr>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/evaluation.gif" alt="AI evaluation of a brief: each section's check, then each passage's verdict against its sources" width="280"><br><b>Evaluation</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/documents.gif" alt="The document library, opening a report's AI-generated summary" width="280"><br><b>Manage your docs</b></td>
    <td align="center" width="33%"><img src="https://astrobagelmedia.blob.core.windows.net/media/evidence-lab/2026-11-29-2/readme/admin.gif" alt="Search settings in Admin, such as the balance of keyword and semantic search and the reranker" width="280"><br><b>Admin</b></td>
  </tr>
</table>

#### Search

- Hybrid search with AI summaries and reranking
- Semantic highlighting in results
- Filters by metadata and by section type within documents
  - `config.json` chooses which metadata fields appear in the filter panel
- Field boosting: countries and organizations named in the query promote matching results
  - At full weight, results that don't match are left out
- Automatic minimum score that drops the bottom 30% of results
- Search and reranking settings for comparing models
- PDF preview with search inside the document
- Basic translation
- Drilldown: highlight text or click "Find out more" to explore sub-topics
  - Builds a research tree, with query inheritance and PDF export

#### Research Assistant

- Chat agent that searches, analyzes and summarizes findings, with inline citations
- Multi-turn conversations, with thread history
- Deep Research mode for thorough, multi-step investigations
  - A coordinator agent directs researcher sub-agents, built with [deepagents](https://github.com/krrome/deepagents)
  - Progress streams in real time

#### Brief

Turns a topic into a structured research brief backed by evidence. See [Brief](docs/using-evidence-lab/brief.md).

- Generates an outline grounded in the document library
- Add, move, remove and rename headings in a drag-and-drop table of contents
- Researches each heading into cited prose with AI
- Exports a branded Word document, with a clickable contents page and citations linked to the source documents
- Shares briefs (view only) with people or groups
- Comment threads anchored to the text, for review
- Starts from reusable templates and voice and tone profiles

#### Also in the interface

- Star ratings (1–5, with optional comments) for search results, AI summaries, assistant responses, documents and taxonomy
- Heatmapper (experimental) for tracking trends in content
- Searchable documentation, with sidebar navigation

### Administration

- Views of the pipeline, documents, performance and errors
- Document summaries. See [Document Summaries](docs/admin/document-summaries.md).
  - Edit a summary, regenerate it with AI (choosing the mode, sections and prompt), or regenerate many in a queue
  - Each summary records how, when and by whom it was made
  - Groups can set defaults
- LLM usage in Admin → LLM Usage, by user, group and document pipeline, per day, week or month. See [System Monitoring](docs/admin/system-monitoring.md#llm-usage-admin).
  - Tokens and cost for every AI call
  - Estimated energy, greenhouse gas emissions and water for each call, worked out with [EcoLogits](https://ecologits.ai) and shown as ranges
  - Each estimate shows what it rests on. Click a model to see its sources, any assumption made, and the calculation
- Evaluation harness, for superusers in Admin → Testing. See [Evaluation Harness](docs/admin/evaluation.md).
  - Reusable datasets and experiments with assertions, run against the live Search and AI summary pipelines, with pass/fail review for each case
  - One-step CSV upload that creates a dataset and a paired LLM-judge experiment (one expected answer per row)
  - Brief citation check, which judges every cited passage against the exact source excerpts it cites, with a filterable review table and Excel export

### AI platform integrations

- **REST API** for programmatic access to search, documents and admin functions. See [API docs](docs/admin/api-keys.md).
  - Protected by API keys
  - Interactive docs at `/api/docs` (Swagger UI)
- **MCP server** ([Model Context Protocol](https://modelcontextprotocol.io/)), so Claude, ChatGPT and other AI assistants can search Evidence Lab documents
  - Connect via `+ > Connectors` in Claude or `+ > More Add Sources` in ChatGPT
  - Tools: `search` (semantic search with filters, facets and citations) and `get_document` (full document metadata)
- **A2A agent** ([Agent-to-Agent protocol](https://google.github.io/A2A/)) for agent frameworks such as Google ADK, CrewAI and LangGraph
  - Skills: `research` (full assistant answers, streamed) and `search`
  - Runs on the same service as MCP, with its Agent Card at `/.well-known/agent.json`
- Both protocols share OAuth 2.0 authentication (or an `X-API-Key` header), rate limiting and audit logging
- API keys are managed in Admin → API Keys
  - A new key can take up to 60 seconds to work with MCP or A2A, because key hashes are cached per process for 60 seconds
  - The `API_SECRET_KEY` environment variable takes effect immediately

### Sign-in and permissions (optional)

- Three modes, set by `USER_MODULE` in `.env`: `off` (default), `on_passive` (sign-in optional) and `on_active` (sign-in required)
- Email and password registration with email verification, or single sign-on with Google or Microsoft
- Cookie-based sessions with CSRF protection, so no tokens are kept in localStorage
- Account lockout, rate limiting and audit logging
- Groups control which data sources each user can see
- Admin panel for users, groups and permissions
- Activity log of searches, with admin views and XLSX export
- Users manage their own profile and can delete their account
- Built on [fastapi-users](https://fastapi-users.github.io/fastapi-users/), designed with future multi-factor sign-in in mind

See the [CHANGELOG](CHANGELOG.md) for the full list of recent additions.

## Getting started

You can explore the hosted version at [evidencelab.ai](https://evidencelab.ai).

### Demo (quickest way to try it)

Run Evidence Lab from the published Docker Hub image
([`astrobagel/evidencelab`](https://hub.docker.com/r/astrobagel/evidencelab)),
with nothing to build. You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose,
[Python 3](https://www.python.org/downloads/) and git, plus an
API key for one model provider (Azure Foundry, Hugging Face or Google Vertex), or AWS credentials for Amazon Bedrock.

```bash
git clone https://github.com/dividor/evidencelab.git
cd evidencelab
python3 scripts/demo/run_demo.py --mode hub
```

The script asks which provider to use and for its key, then writes `.env`
(generating every password and secret), adds a demo data source to
`config.json`, downloads three World Bank reports, processes them inside the
published image and starts Evidence Lab. When it finishes, open
http://localhost:8080 and select the **Demo Data from World Bank** data source.
It runs the newest release, `latest`; add `--version` with a tag to pin a
specific release. See
[Running from the Published Image](docs/admin/docker-images.md) for the details.

**Running on host instead** (faster parsing, because it can use hardware
acceleration such as Apple MPS or NVIDIA CUDA, but it needs the Python
dependencies and may require some adjustments to suit your environment):

```bash
# Create and activate a virtual environment
python3 -m venv ~/.venvs/evidencelab-ai
source ~/.venvs/evidencelab-ai/bin/activate
pip install -r requirements.txt

# Start infrastructure services (Qdrant, PostgreSQL)
docker compose up -d qdrant postgres

# Run the demo — interactive setup will prompt for provider and API keys
python scripts/demo/run_demo.py --mode host
```

**Running with the development Docker stack** (builds the images from source):

```bash
# Start all services
docker compose up -d --build

# Run the demo
python scripts/demo/run_demo.py --mode docker
```

With the host or development stack, open http://localhost:3000 and select the
**Demo Data from World Bank** data source.

**Options** (any mode):

```bash
python3 scripts/demo/run_demo.py --mode hub --num-docs 10    # Download more documents
python3 scripts/demo/run_demo.py --mode hub --skip-download  # Re-run pipeline only
python3 scripts/demo/run_demo.py --mode hub --skip-pipeline  # Download only
```

### Quick Start

1. **Configure data sources**
   - Edit [`config.json`](config.json) in the repo root to define `datasources`, `data_subdir`, `field_mapping`, and `taxonomies`.
   - The UI reads the same `config.json` via Docker Compose.

2. **Set environment variables**
   - Copy [`.env.example`](.env.example) to `.env`.
   - Fill in the API keys and service URLs required by the pipeline and UI.

3. **Add documents + metadata**
   - Save documents under `data/<data_subdir>/pdfs/<organization>/<year>/`.
   - For each document, include a JSON metadata file with the same base name.
   - If a download failed, add a `.error` file with the same base name (scanner records these).

   Example layout:
   ```
   data/
     uneg/
       pdfs/
         UNDP/
           2024/
             report_123.pdf
             report_123.json
             report_124.error (if there was an error downloading the file)
   ```

4. **Run the pipeline (Docker)**
   ```bash
   # Start services
   docker compose up -d --build

   # Run the orchestrator (example: UNEG)
   docker compose exec pipeline \
     python -m pipeline.orchestrator --data-source uneg --skip-download --num-records 10
   ```

   > **Tip:** To quickly ingest a single test document and verify the full stack,
   > run the integration test script instead:
   > ```bash
   > ./tests/integration/run_integration_host_pipeline.sh
   > ```
   > This ingests a sample report, rebuilds the containers, and runs the
   > integration test suite end-to-end.

5. **Access the Evidence Lab UI**
   - Open http://localhost:3000
   - Select your data source and search the indexed documents

6. **Next steps**
   - To add user authentication see [User authentication](#user-authentication) below
   - See the technical deep dive for pipeline commands, downloaders, and architecture details:
     [`ui/frontend/public/docs/tech.md`](ui/frontend/public/docs/tech.md)
   - See [`CONTRIBUTING.md`](CONTRIBUTING.md) for development setup, pre-commit hooks,
     testing, and contribution guidelines

## Configuration Reference

All configuration lives in a single [`config.json`](config.json) at the repo root. The file is shared between the pipeline and the UI via Docker Compose volumes.

### `application`

Global application settings.

| Key | Type | Description |
|-----|------|-------------|
| `ai_summary.enabled` | `bool` | Enable AI-generated summaries in search results |
| `features.semantic_highlights` | `bool` | Enable semantic highlighting of relevant passages |
| `features.pdf_highlights` | `bool` | Enable highlighting within the PDF preview |
| `features.anonymous_ratings` | `bool` | Let visitors who are not signed in rate content (needs `USER_MODULE` `on_passive`); one rating per item per browser. Off when absent |
| `search.dense_weight` | `float` | Default weight for the dense (semantic) component in hybrid search (0–1) |
| `search.short_query_dense_weight` | `float` | Dense weight override for short queries |
| `search.highlight_threshold` | `float` | Minimum score for semantic highlights |
| `search.page_size` | `int` | Default number of search results per page |
| `search.heatmap_cell_limit` | `int` | Results one Heatmap cell asks for (at most `SEARCH_MAX_LIMIT`). Baked into the web app at build time. See [Performance & Scaling](docs/admin/performance-and-scaling.md#search-response-size) |
| `search.rerank_model` | `string` | Default reranker model ID (must exist in `supported_rerank_models`) |
| `search.default_dense_model` | `string` | Default dense embedding model key (must exist in `supported_embedding_models`) |

### `assistant`

Research Assistant configuration.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `enabled` | `bool` | `true` | Enable the Research Assistant tab |
| `max_search_results` | `int` | `20` | Maximum search results per tool call |
| `max_iterations` | `int` | `3` | Maximum agent iterations |
| `max_queries` | `int` | `4` | Maximum search queries per session |
| `recursion_limit` | `int` | `12` | LangGraph recursion limit |
| `deep_research.max_queries` | `int` | `10` | Maximum queries for deep research |
| `deep_research.recursion_limit` | `int` | `100` | Recursion limit for deep research |

### `supported_embedding_models`

A dictionary of embedding models available to the pipeline and search engine.

```jsonc
"model_key": {
  "model_id": "namespace/model-name",   // Model identifier (HuggingFace repo, Azure deployment, etc.)
  "size": 1024,                          // Embedding vector dimensionality
  "source": "huggingface",              // Provider: "huggingface", "azure_foundry", "google_vertex", "aws_bedrock", "openai", "qdrant", "opensearch"
  "type": "dense"                        // "dense" or "sparse"
}
```

### `supported_llms`

A dictionary of LLM configurations used for summarization and tagging.

```jsonc
"llm_key": {
  "model": "namespace/model-name",       // Model identifier
  "provider": "huggingface",            // Provider: "huggingface", "azure_foundry"
  "inference_provider": "together"      // Optional: specific inference endpoint
}
```

### `supported_rerank_models`

A dictionary of reranker models available for result reranking.

```jsonc
"model_key": {
  "model_id": "namespace/model-name",
  "provider": "azure_foundry",          // or "source": "huggingface"
}
```

### `ui_model_combos`

Named model combinations selectable in the UI search settings. Each combo bundles an embedding model, sparse model, summarization model, highlighting model, and reranker.

```jsonc
"Combo Name": {
  "default": true,                      // Optional: the combo users start on
                                        // (unset = the first combo in the file)
  "embedding_model": "model_key",       // Key from supported_embedding_models
  "sparse_model": "model_key",          // Key from supported_embedding_models (type: sparse)
  "summarization_model": {              // Inline LLM config for AI summaries
    "model": "model-name",
    "max_tokens": 2000,
    "temperature": 0.2,
    "chunk_overlap": 800,
    "chunk_tokens_ratio": 0.5
  },
  "semantic_highlighting_model": { ... },  // Inline LLM config for highlights
  "reranker_model": "model_key",        // Key from supported_rerank_models
  "rerank_model_page_size": 10          // Optional: top candidates the reranker scores per search (all when unset)
}
```

### `datasources`

Per-datasource configuration. Each key is the datasource display name, and the value configures everything from field mapping to pipeline processing.

#### `data_subdir`

Directory name under `data/` for this datasource's files (e.g. `"uneg"` maps to `data/uneg/`).

#### `field_mapping`

Maps logical field names used by the application to actual field names in the source metadata. The mapping controls how metadata JSON fields are stored in PostgreSQL and Qdrant.

```jsonc
"field_mapping": {
  "organization": "agency",           // Core field → source metadata field
  "language": "sys_language",         // sys_ prefix: system-generated field
  "region": "region",                 // Additional metadata field
  "pdf_url": "pdf_url"               // URL fields for document access
}
```

**Field name prefixes** (used across the system, not just in `field_mapping`):

| Prefix | Meaning | Storage | Example |
|--------|---------|---------|---------|
| *(none)* | Core mapped field — stored with a `map_` prefix in Qdrant | Qdrant `map_*` payload, PostgreSQL | `"organization": "agency"` |
| `src_` | Raw source metadata — passed through to Qdrant as-is | Qdrant payload (verbatim) | `src_geographic_scope` |
| `sys_` | System-generated field (e.g. detected language) | Qdrant `sys_*` payload, PostgreSQL | `"language": "sys_language"` |
| `tag_` | AI-generated taxonomy tag — stored per chunk | Qdrant chunks collection | `tag_sdg`, `tag_cross_cutting_theme` |

#### `filter_fields`

Defines which fields appear in the UI filter panel and their display labels. The **key order controls UI display order**. This is the single source of truth for the filter panel.

```jsonc
"filter_fields": {
  "organization": "Organization",                    // Core mapped field
  "title": "Document Title",
  "published_year": "Year Published",
  "document_type": "Document Type",
  "country": "Country",
  "src_geographic_scope": "Geographic Scope",        // Source metadata field
  "tag_sdg": "United Nations Sustainable Development Goals",  // AI taxonomy tag
  "tag_cross_cutting_theme": "Cross-cutting Themes", // AI taxonomy tag
  "language": "Language"
}
```

All three field types work as filter fields:
- **Core fields** (e.g. `organization`) — facet values are read from PostgreSQL via the field mapping
- **`src_*` fields** (e.g. `src_geographic_scope`) — facet values are read from Qdrant document payloads
- **`tag_*` fields** (e.g. `tag_sdg`) — facet values are read from Qdrant chunks collection; taxonomy keys under `pipeline.tag.taxonomies` become `tag_<key>` fields

#### `pipeline`

Pipeline processing configuration with the following sub-sections:

| Sub-section | Description |
|-------------|-------------|
| `processing_timeout` | Maximum seconds for a single document to be processed |
| `download` | Download command and arguments (supports `{data_dir}`, `{num_records}`, `{year}`, etc. placeholders) |
| `parse` | PDF/Word parsing settings (`use_subprocess`, `table_mode`, `no_ocr`, `images_scale`, `enable_superscripts`) |
| `chunk` | Text chunking settings (`max_tokens`, `min_substantive_size`, `dense_model` for token counting) |
| `summarize` | AI summarization settings (`enabled`, `llm_model`, `llm_workers`, `context_window`, `mode`, `single_prompt_context_window`, `section_types`) |
| `tag` | AI tagging settings (`enabled`, `dense_model`, `llm_model`, `taxonomies`) |
| `index` | Indexing settings (`batch_size`, `embedding_workers`, `dense_models`, `sparse_models`) |

#### `pipeline.tag.taxonomies`

Defines taxonomy classifications applied to documents by the AI tagger. Each taxonomy key (e.g. `sdg`) becomes a `tag_<key>` field in Qdrant chunk payloads.

```jsonc
"taxonomies": {
  "sdg": {                                // Becomes tag_sdg in Qdrant
    "name": "United Nations Sustainable Development Goals",
    "level": "document",                  // "document" or "chunk"
    "input": "summary",                   // Input text: "summary" or "content"
    "type": "multi",                      // "multi" (multiple tags) or "single"
    "values": {
      "sdg1": {
        "name": "SDG1 - No Poverty",
        "definition": "...",              // Human-readable definition
        "llm_prompt": "..."              // Prompt used by the LLM tagger
      }
    }
  }
}
```

To make a taxonomy filterable in the UI, add `tag_<key>` to `filter_fields` (see above).

## User authentication

User authentication is **opt-in** and disabled by default. When enabled it adds email/password registration, OAuth single sign-on, group-based data-source access control, and an admin panel.

### 1. Enable the module

`USER_MODULE` supports three modes:

| Mode | Description |
|------|-------------|
| `off` | No authentication (default) |
| `on_passive` | Auth UI available but optional — anonymous users can browse freely, registered users get profiles and permissions |
| `on_active` | All access requires login — unauthenticated users cannot see datasources |

Set these in your `.env`:

```env
USER_MODULE=on_active
REACT_APP_USER_MODULE=on_active
AUTH_SECRET_KEY=<generate-a-random-secret-at-least-32-characters>
```

> Legacy values `true`/`false` are still supported (`true` → `on_active`, `false` → `off`).

> **Tip:** Generate a secret with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

### 2. Configure email (SMTP)

Email is used for account verification and password resets. For **production**, configure a real SMTP provider (SendGrid, AWS SES, Gmail, etc.):

```env
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=apikey
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=noreply@yourdomain.com
SMTP_USE_TLS=true
```

For **local development**, use [Mailpit](https://mailpit.axllent.org/) — a lightweight SMTP server that catches all outgoing emails:

```bash
# Start Mailpit alongside the other services
docker compose --profile mail up -d mailpit

# Open the Mailpit web UI to view caught emails
open http://localhost:8025
```

Then set these values in your `.env`:

```env
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_USE_TLS=false
```

Restart the API container to pick up the new settings:

```bash
docker compose up -d api
```

All verification and password-reset emails will now appear in the Mailpit inbox at http://localhost:8025.

### 3. Configure OAuth (optional)

To enable Google and/or Microsoft single sign-on, add the relevant credentials to `.env`:

```env
# Google OAuth
OAUTH_GOOGLE_CLIENT_ID=your-client-id
OAUTH_GOOGLE_CLIENT_SECRET=your-client-secret

# Microsoft OAuth
OAUTH_MICROSOFT_CLIENT_ID=your-client-id
OAUTH_MICROSOFT_CLIENT_SECRET=your-client-secret
OAUTH_MICROSOFT_TENANT_ID=common
```

Leave these blank to disable OAuth and use email/password registration only.

### 4. Create the first admin user

There is no default admin account. To bootstrap the first administrator:

1. Add the admin email to `.env`:

   ```env
   FIRST_SUPERUSER_EMAIL=you@example.com
   ```

2. Register that account through the UI (or via OAuth) and verify the email
3. Restart the API — the user is automatically promoted to superuser on startup

Once you have an admin account, you can promote other users from the **Admin → Users** tab in the UI.

### 5. Configure groups and data-source access

Evidence Lab uses groups to control which data sources users can see:

- A **Default** group is created automatically and grants access to **all** data sources. New users are added to this group on registration.
- To **restrict access**, create additional groups from the **Admin → Groups** panel, assign specific data-source keys to each group, and move users into the appropriate groups.
- Users who are only in non-default groups will see only the data sources assigned to their groups.

### Additional settings

See [`.env.example`](.env.example) for the full list of auth-related settings including:

| Setting | Default | Description |
|---------|---------|-------------|
| `FIRST_SUPERUSER_EMAIL` | *(empty)* | Email of the account to make an admin on startup, once it has verified its address |
| `AUTH_SESSION_MAX_AGE` | `43200` (12 hours) | The longest one sign-in lasts, however active the person is; `0` turns the limit off |
| `AUTH_ALLOWED_EMAIL_DOMAINS` | *(empty — open)* | Comma-separated list of the email domains allowed to have an account, for password registration and Google or Microsoft sign-in |
| `AUTH_MIN_PASSWORD_LENGTH` | `8` | Minimum password length |
| `AUTH_COOKIE_SECURE` | `true` | Set to `false` for non-HTTPS local dev |
| `AUTH_RATE_LIMIT_MAX` | `10` | Max login attempts per IP per window |
| `AUTH_RATE_LIMIT_WINDOW` | `60` | Rate limit window in seconds |
| `AUTH_LOCKOUT_THRESHOLD` | `5` | Failed logins before account lockout |
| `AUTH_LOCKOUT_DURATION_MINUTES` | `15` | Lockout duration |

## Deployment settings

To run Evidence Lab on a cloud's container service rather than one machine, see [Deploying to Cloud Platforms](docs/admin/cloud-deployment.md). It has tested example deployments for AWS (ECS on Fargate), Azure (Container Apps) and Google Cloud (Cloud Run), each with a Terraform template, deploy and teardown scripts, and step-by-step instructions.

Four groups of settings every deployment should review before going live; each has a page in the in-app docs (Admin section):

| Topic | Settings | Docs |
|-------|----------|------|
| Deployment facts: who operates the instance, where it is hosted, public address, contact (legal pages, About, Connecting to AI Platforms, Contact dialog, Word export links) | `REACT_APP_OPERATOR_NAME`, `REACT_APP_OPERATOR_ADDRESS`, `REACT_APP_HOSTING_REGION`, `REACT_APP_SITE_URL`, `REACT_APP_CONTACT_EMAIL` (default to the evidencelab.ai values; baked into the UI at build time) | [Customization & Branding](docs/admin/customization.md) |
| Optional third-party services: translation, LLM tracing, web analytics | `TRANSLATION_PROVIDER`, `TRACING_PROVIDER`, `REACT_APP_GA_MEASUREMENT_ID` and their companions | [Optional Third-Party Services](docs/admin/third-party-services.md) |
| Performance & scaling: how much work the API does at once, connection pools, reranker preload | `MAX_CONCURRENT_SEARCHES`, `MAX_CONCURRENT_RERANKS`, `MAX_CONCURRENT_REMOTE_RERANKS`, `POSTGRES_POOL_MIN`/`MAX`/`TIMEOUT`, `AUTH_DB_POOL_SIZE`/`MAX_OVERFLOW`, `PRELOAD_RERANK_MODEL` (all optional; unset uses the application's default) | [Performance & Scaling](docs/admin/performance-and-scaling.md) |
| Content moderation: reports, hiding a document, audit trail | Superuser action in the Documents Library, `POST /moderation/documents/{id}/hidden`, `scripts/pipeline/hide_document.py` | [Content Moderation](docs/admin/content-moderation.md) |
