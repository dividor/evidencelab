## Pipeline Configuration

Evidence Lab's document processing pipeline is driven by a single configuration file — [`config.json`](https://github.com/dividor/evidencelab/blob/main/config.json) in the repository root. This file controls everything from which AI models are used for embeddings and summarization, to how your source metadata fields map to Evidence Lab's internal schema.

---

### Config File Structure

The `config.json` file has six top-level sections:

| Section | Purpose |
|---------|---------|
| `application` | Global application settings (search tuning, feature toggles) |
| `supported_embedding_models` | Registry of available embedding models |
| `supported_llms` | Registry of available LLM models |
| `supported_rerank_models` | Registry of available reranking models |
| `ui_model_combos` | Named presets that bundle models together for the UI |
| `datasources` | Per-datasource configuration (field mappings, pipeline stages, filters) |

---

### Application Settings

The `application` section controls global behavior:

```json
{
  "application": {
    "ai_summary": { "enabled": true },
    "features": {
      "semantic_highlights": true,
      "pdf_highlights": true,
      "anonymous_ratings": false
    },
    "search": {
      "dense_weight": 0.5,
      "short_query_dense_weight": 0.25,
      "highlight_threshold": 0.6,
      "page_size": 50,
      "heatmap_cell_limit": 1000,
      "default_dense_model": "e5_large"
    }
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| `ai_summary.enabled` | boolean | Enable or disable AI-generated summaries in search results |
| `features.semantic_highlights` | boolean | Highlight semantically relevant phrases in search results |
| `features.pdf_highlights` | boolean | Show bounding-box highlights in the PDF viewer |
| `features.anonymous_ratings` | boolean | Let visitors who are not signed in rate content. Needs sign-in to be enabled (`USER_MODULE` `on_passive`). Each browser keeps one rating per item, tracked with the `evidencelab_rater` cookie. Off when absent. See [Ratings & Feedback](../using-evidence-lab/ratings-feedback.md) |
| `search.dense_weight` | float (0–1) | Balance between semantic (1.0) and keyword (0.0) search. Default: 0.5 |
| `search.short_query_dense_weight` | float | Override dense weight for very short queries (1–2 words) |
| `search.highlight_threshold` | float | Minimum similarity score for a phrase to be highlighted |
| `search.page_size` | int | Default number of results per page |
| `search.heatmap_cell_limit` | int | Results one Heatmap cell asks for, at most the API's `SEARCH_MAX_LIMIT`. Baked into the web app at build time, so rebuild the ui after changing it. See [Search response size](performance-and-scaling.md#search-response-size) |
| `search.default_dense_model` | string | Fallback embedding model name if no datasource specifies one |
| `translation.model` | string | The `supported_llms` key of the model that translates search results, AI summaries and documents, when `TRANSLATION_PROVIDER=llm` (see [Optional Third-Party Services](third-party-services.md#translation)). Without it, the default model combo's `summarization_model` translates. A group can choose another model on Group Settings > **LLMs** ([User Administration](user-administration.md#llms)) |
| `judge.max_tokens` | int | The most output tokens one judge answer may use, in experiments and Brief checks (see [Evaluation](evaluation.md)). An answer stops when it is complete, so this only limits a judge that writes at length; one cut off by the limit is recorded as an error. Default: 4000. Any value other than a positive whole number stops the check with an error |

---

### Model Registries

Evidence Lab maintains three model registries. Each entry uses a short nickname as its key.

The registry defines each embedding model and vector size. A datasource's `pipeline.index.dense_models` selects which models the pipeline indexes and which named vector fields it creates for new collections.

On Qdrant 1.18 or later, you can add a named vector to existing chunk and document collections in place. Add the field, embed the existing text with the new model, and write the results to that field with Qdrant’s update-vectors operation. Keep indexing new records with both models while you populate the field. Once you verify coverage, you can select the new model for search. [Qdrant migration guide](https://qdrant.tech/documentation/tutorials-operations/embedding-model-migration/)

#### Embedding Models (`supported_embedding_models`)

Each entry defines a model that can be used for vector embeddings:

| Field | Type | Description |
|-------|------|-------------|
| `model_id` | string | Full model identifier (e.g., `"intfloat/multilingual-e5-large"`) |
| `size` | int | Vector dimensionality (e.g., 1024) |
| `source` | string | Provider: `"huggingface"`, `"azure_foundry"`, `"google_vertex"`, `"aws_bedrock"`, `"openai"`, `"fastembed"` |
| `type` | string | `"dense"` or `"sparse"` |
| `max_tokens` | int | Maximum input token length |
| `base_url_env` | string | `openai` only: name of the environment variable holding the base URL (default `OPENAI_BASE_URL`) |
| `api_key_env` | string | `openai` only: name of the environment variable holding the API key (default `OPENAI_API_KEY`) |

The `source` field determines how the model is loaded:
- **`huggingface`** / **`fastembed`** — runs locally via an embedding server (requires GPU or MPS for best performance)
- **`azure_foundry`** / **`google_vertex`** / **`aws_bedrock`** — accessed via remote API (requires credentials in `.env`, see [Amazon Bedrock](#amazon-bedrock) for AWS)
- **`openai`** — any OpenAI-compatible `/embeddings` endpoint (OpenAI, vLLM, Ollama, LiteLLM, hosted providers), see [OpenAI-compatible embedding endpoint](#openai-compatible-embedding-endpoint)

#### OpenAI-compatible embedding endpoint

Any service that implements the OpenAI embeddings API can be used with `"source": "openai"`. Set its base URL, without the `/embeddings` path, and its key in `.env`. For OpenAI itself:

```bash
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=your-key
```

Leave `OPENAI_API_KEY` empty for a local server that needs no key; no `Authorization` header is then sent.

The stock `config.json` includes one such model:

| Key | Kind | Model |
|---|---|---|
| `openai_small` | Embedding | OpenAI `text-embedding-3-small` through OpenAI's own API, 1536 dimensions: the same model as the stock `azure_small`, but vectors from the two are separate slots, so a data source indexed with one is searched with that one |

For another service, add an entry with that service's model name and vector size:

```json
"my_embed": {
  "model_id": "Qwen/Qwen3-Embedding-8B",
  "size": 4096,
  "source": "openai",
  "type": "dense",
  "max_tokens": 8192
}
```

To use a model, list its key in the data source's `dense_models` before the first pipeline run (see the note above), and in the `embedding_model` of a model combo. Requests are sent in batches of 16, and transient errors (HTTP 429 or 5xx, network errors, timeouts) are retried with backoff. To use other environment variable names, for example to keep two services apart, set `base_url_env` and `api_key_env` on the model.

#### LLM Models (`supported_llms`)

| Field | Type | Description |
|-------|------|-------------|
| `model` | string | Full model identifier (e.g., `"gpt-4.1-mini"`, `"gemini-3.8-flash"`) |
| `provider` | string | `"huggingface"`, `"azure_foundry"`, `"google_vertex"`, `"aws_bedrock"` or `"anthropic"` (Claude through Anthropic's Messages API, for example on [Microsoft Foundry](#claude-on-microsoft-foundry)) |
| `inference_provider` | string | Hugging Face only: the provider the router must use (e.g., `"deepinfra"`, `"groq"`). Evidence Lab calls the router's OpenAI-compatible API with the model as `<model>:<provider>`. If the provider stops serving the model, calls fail with an error rather than moving to another provider. Leave it out to let Hugging Face choose. |
| `max_tokens` | int | Maximum output tokens |
| `price_per_million` | object | Optional. US dollars per million tokens, `{"input": 0.8, "output": 3.2}`. Used to price the model's calls instead of Evidence Lab's built-in table (`ui/backend/utils/llm_costs.py`), so you can set the prices of your region or contract. |
| `electricity_mix_zone` | string | Optional. Where the model runs, for its [estimated footprint](system-monitoring.md#environmental-footprint): an EcoLogits zone code, usually a country's three-letter ISO code (`"IRL"` for Ireland, `"DEU"` for Germany), or `"WOR"` for the world average. Without it, EcoLogits assumes the provider's own default, which is the USA for Anthropic, OpenAI and Google. An unknown code stops the api at start-up. |
| `ecologits` | object | Optional. The EcoLogits model to estimate this model's footprint as, `{"provider": "anthropic", "model": "claude-haiku-4-5"}`, instead of Evidence Lab's built-in table (`ui/backend/utils/llm_footprint.py`). `provider` is EcoLogits' name for whoever serves the model: `anthropic`, `cohere`, `google_genai`, `huggingface_hub`, `mistralai` or `openai`. `model` is the model's name in EcoLogits' list for that provider. When it is a different model rather than the same one under another name, add `"assumption"`: a sentence saying why, which the LLM Usage tab shows with an **Assumed** badge. A provider or model EcoLogits doesn't know stops the api at start-up. EcoLogits removes old models from its list from time to time, so check this setting when you upgrade. |
| `supports_temperature` | bool | Optional. `false` for a model that refuses a temperature (on Bedrock, Claude Sonnet 5.5 answers "`temperature` is deprecated for this model"): it is then called without one, and the **Response variability** setting doesn't apply to it. Default: `true`. |
| `supports_forced_tool_choice` | bool | Optional. `false` for a model that refuses a request naming the tool it must call (Claude Sonnet 5.5 and Claude Opus 5.5 answer "`tool_choice: type "tool" and "any" are not supported for this model`"). The Assistant and the Brief writer ask for their search plans and citation checks as a tool call, which is a reply in a fixed shape that Evidence Lab can read. They tell such a model to make that call without forcing it, and send a reply that lacks the call back to the model to correct. Without this setting the Assistant and the Brief writer fail with that error. Default: `true`. |
| `planning_instructions` | string | Optional. Instructions that tell the Assistant how to plan its searches when it runs with this model. They replace the built-in planning instructions. See [A model's own planning prompt](#a-models-own-planning-prompt). |

Every model a group can choose in Group Settings > LLMs, and every model a combo names, needs a price when the [daily AI limit](system-monitoring.md#daily-ai-limit) is set: a `price_per_million`, or an entry in the built-in table.

```json
"nova-pro": {
  "model": "us.amazon.nova-pro-v1:0",
  "provider": "aws_bedrock",
  "price_per_million": {"input": 0.8, "output": 3.2}
}
```

#### A model's own planning prompt

Before it searches, the Assistant plans what to look for. Its planning instructions tell it how to write each search and when to stop. Models respond differently to the same instructions: one model may write long searches that pile up keywords and stop after two, where another writes short, focused ones. So you can give a model its own planning instructions with `planning_instructions` in its `supported_llms` entry. That way they live in `config.json`, beside the model, rather than in a group's settings in the database.

```json
"gpt-5.4-mini": {
  "model": "gpt-5.4-mini",
  "provider": "azure_foundry",
  "planning_instructions": "Plan searches of a library of evaluation reports.\n\nWriting a search\n- 3 to 8 words, one idea, in the words a report would use."
}
```

Write the instructions as one JSON string, with `\n` for each line break. They can be up to 12,000 characters long, the same limit as the Planning prompt in Group Settings. A value that isn't text, is blank or is longer stops the API at start-up with an error naming the model.

For each research run, the Assistant uses the first planning instructions that are set, in this order:

1. The group's **Planning prompt** in [Group Settings → Assistant](user-administration.md#assistant). Group Settings apply to the Assistant only, not to Brief sections.
2. The `planning_instructions` of the model the run uses.
3. The built-in instructions in `prompts/assistant_planning_instructions.j2`.

The model's instructions apply wherever research runs with that model: the Assistant, Brief sections and the A2A server. They replace only the part of the planner's prompt that says how to choose searches. The reply format and the extra steps for Deep Research stay as they are. If you mention Brief sections in them, as the built-in instructions do, the Brief writer follows that too.

In Group Settings → Assistant, the Planning prompt editor shows the model's instructions as the default. It uses the group's chosen model, or the default model combination's Assistant model when the group hasn't chosen one.

#### Rerank Models (`supported_rerank_models`)

| Field | Type | Description |
|-------|------|-------------|
| `model_id` | string | Model identifier |
| `source` or `provider` | string | `"huggingface"` for local, `"azure_foundry"` / `"google_vertex"` / `"aws_bedrock"` / `"cohere_compatible"` for API |
| `region` | string | `aws_bedrock` only: the AWS region to call the reranker in, when it differs from `AWS_REGION` (rerank models are offered in only some regions) |
| `base_url_env` | string | `cohere_compatible` only: name of the environment variable holding the rerank base URL (default `COHERE_BASE_URL`) |
| `api_key_env` | string | `cohere_compatible` only: name of the environment variable holding the API key (default `COHERE_API_KEY`) |
| `endpoint_url` | string | `cohere_compatible` only: full HTTPS endpoint; overrides `base_url_env` |
| `timeout` | number | `cohere_compatible` only: request timeout in seconds (default 30) |

#### Cohere-compatible rerank endpoint

Any service that implements Cohere's `/rerank` API can be used with `"provider": "cohere_compatible"`. Set the HTTPS base URL and API key in `.env`. For Cohere's own API:

```bash
COHERE_BASE_URL=https://api.cohere.com/v2
COHERE_API_KEY=your-key
```

The stock `config.json` includes one such model:

| Key | Kind | Model |
|---|---|---|
| `cohere-api-rerank-v4.0-fast` | Reranker | Cohere Rerank 4.0 Fast (`rerank-v4.0-fast`) through Cohere's own API: the same model as the stock Azure Foundry reranker. Cohere also offers newer models, such as `rerank-v5.0-pro`; change `model_id` to use one. |

To use it, set the reranker of a model combo to its key. For another service, add an entry with that service's model name:

```json
"my_reranker": {
  "model_id": "provider/model-name",
  "provider": "cohere_compatible"
}
```

`/rerank` is appended to the base URL if missing. If the service is temporarily unavailable (HTTP 429 or 5xx, network error or timeout), search returns the results without reranking and logs a warning. To use other environment variable names, for example to keep two providers apart, set `base_url_env` and `api_key_env` on the model.

#### Amazon Bedrock

The stock `config.json` includes Bedrock models and an **AWS Bedrock** model combo:

| Key | Kind | Bedrock model |
|---|---|---|
| `aws_titan_v2` | Embedding | Amazon Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`), 1024 dimensions |
| `nova-2-lite` | LLM | Amazon Nova 2 Lite, through the US inference profile `us.amazon.nova-2-lite-v1:0`; the **AWS Bedrock** combo's summary, highlighting and assistant model |
| `nova-pro` | LLM | Amazon Nova Pro, `us.amazon.nova-pro-v1:0` |
| `haiku-4.5` | LLM | Claude Haiku 4.5, `us.anthropic.claude-haiku-4-5-20251001-v1:0`; the **AWS Bedrock** combo's evaluation judge (`judge_model`) |
| `sonnet-4.6` | LLM | Claude Sonnet 4.6, `us.anthropic.claude-sonnet-4-6` |
| `amazon-rerank-1.0-bedrock` | Reranker | Amazon Rerank 1.0 (`amazon.rerank-v1:0`), called in `us-west-2`; the **AWS Bedrock** combo's reranker |
| `cohere-rerank-3.5-bedrock` | Reranker | Cohere Rerank 3.5 (`cohere.rerank-v3-5:0`), called in `us-west-2` |

Evidence Lab calls Bedrock with the standard AWS credentials: `AWS_REGION` plus `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` (and `AWS_SESSION_TOKEN` for temporary credentials) in `.env`, or the task role when running on Amazon ECS. The credentials need permission for `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream`.

The registry also defines six Cohere slots for Bedrock. Embed v4 uses `aws_cohere_embed_v4` for 1024 dimensions and the suffixes `_256`, `_512` and `_1536` for its other sizes. Embed English v3 and Embed Multilingual v3 each use 1024 dimensions. The Bedrock client uses the document input type for indexing and the query input type for search.

Model availability differs by region. Check what your region offers with `aws bedrock list-foundation-models --region <region>`, then adjust the entries:

- **Embedding:** Titan Text Embeddings V2 is offered in most regions.
- **LLM:** Nova 2 Lite is called through an inference profile whose prefix matches your region's geography: `us.` in the United States, `eu.` in Europe, `apac.` in Asia Pacific. Other Bedrock chat models work the same way: add them to `supported_llms` with `"provider": "aws_bedrock"` and their model or inference profile ID, and give each a `price_per_million` for your region (the stock entries carry Ohio, `us-east-2`, list prices from November 2026). A model with no price shows no cost, and the daily AI limit can't count it. Anthropic models need the account's one-time Anthropic use-case form, in the Bedrock console, before the first call; until then Bedrock refuses them with "Model use case details have not been submitted for this account".
- **Reranker:** rerank models are offered in only a few regions, so set `region` to one near you. Amazon Rerank 1.0 is offered in `us-west-2`, `ca-central-1`, `eu-central-1` and `ap-northeast-1`; Cohere Rerank 3.5 in those and `us-east-1` ([AWS's list](https://docs.aws.amazon.com/bedrock/latest/userguide/rerank-supported.html)). Amazon Rerank is Amazon's own model. Cohere Rerank is sold through AWS Marketplace, so your account must accept Cohere's terms before the first call; to use it instead, name `cohere-rerank-3.5-bedrock` as the combo's `reranker_model`.

#### Google Vertex AI

The stock `config.json` includes these Gemini chat models. Prices are Google's list prices per million tokens from November 2026.

| Key | Model | Input / output price |
|---|---|---|
| `gemini-3.8-flash` | Gemini 3.8 Flash; the **Google Vertex** combo's summary, highlighting and assistant model | $0.75 / $3.75 |
| `gemini-3.1-flash-lite` | Gemini 3.1 Flash-Lite | $0.25 / $1.50 |
| `gemini-4-argon` | Gemini 4 Argon | $4.00 / $20.00 |

Evidence Lab calls Vertex AI with Google's standard credentials: a service account key named by `GOOGLE_APPLICATION_CREDENTIALS`, or the service account the container runs as. These settings in `.env` control the calls:

- **`GOOGLE_CLOUD_PROJECT`**: the project to bill. Without it, Evidence Lab uses the project of the service account key.
- **`GOOGLE_CLOUD_LOCATION`**: where the models are called. Default: `global`, the only location that served the Gemini 3 and 4 models in testing.
- **`VERTEX_AI_RPM`**: how many requests a minute Evidence Lab sends to each Gemini model. Default: 5. A Brief section makes dozens of model requests, so raise it as far as your project's quota allows.

Some Gemini models think before they answer, and the thinking counts against the request's `max_tokens`. Evidence Lab turns thinking off for the Flash models only. In testing, Gemini 3.1 Pro Preview stopped after 17 words at 500 tokens, and Gemini 4 Hydrogen returned an empty answer at 2,000 tokens, the size the stock combos give the AI summary. That is why they are not in the stock file. Before you add another Gemini model, check that it answers in full at the smallest `max_tokens` your combos use.

#### Claude on Microsoft Foundry

The stock `config.json` includes three Claude models served by a Microsoft Foundry (Azure AI) resource. Foundry bills Claude at Anthropic's standard prices, shown here per million tokens from November 2026.

| Key | Deployment name (`model`) | Input / output price | Temperature |
|---|---|---|---|
| `azure-claude-haiku-4.5` | `claude-haiku-4-5` | $1.00 / $5.00 | Sent |
| `azure-claude-haiku-5.5` | `claude-haiku-5-5` | $0.10 / $0.50 for prompts up to 100,000 tokens; $0.50 / $2.50 above | Not sent |
| `azure-claude-opus-5.5-fast` | `claude-opus-5-5-fast` | $8.00 / $40.00 | Not sent |

To use them:

1. Deploy each model on your Foundry resource, with the deployment name shown above. For example:

   ```bash
   az cognitiveservices account deployment create -g <resource-group> -n <resource> \
     --deployment-name claude-haiku-5-5 --model-name claude-haiku-5-5 --model-version 2 \
     --model-format Anthropic --sku-name GlobalStandard --sku-capacity 200
   ```

2. In `.env`, set the resource's Claude address and its key:

   ```bash
   ANTHROPIC_BASE_URL=https://<resource>.services.ai.azure.com/anthropic
   ANTHROPIC_API_KEY=<the resource's key>
   ```

   This is the same key as `AZURE_FOUNDRY_KEY` when the GPT models use the same resource. On AWS, add both names to `provider_secret_names` (see [Cloud Deployment](cloud-deployment.md)).

How these entries work:

- **One address for all Claude entries.** Every model with `"provider": "anthropic"` is sent to `ANTHROPIC_BASE_URL`. Without it, the calls go to Anthropic's own API, where the `-fast` deployment name does not exist. So a deployment uses either Foundry or Anthropic's API for these models, not both.
- **The deployment name is the model.** A model that isn't deployed under that name fails with HTTP 404.
- **Temperature.** Claude Haiku 5.5 and Claude Opus 5.5 refuse a temperature ("`temperature` is deprecated for this model"), so their entries set `"supports_temperature": false`, and the **Response variability** setting doesn't apply to them.
- **Forced tool calls.** Claude Opus 5.5 refuses a request that names the tool it must call ("`tool_choice: type "tool" and "any" are not supported for this model`"), so its entry sets `"supports_forced_tool_choice": false`. Claude Haiku 4.5 and Claude Haiku 5.5 accept such a request.
- **Spending.** The [daily AI limit](system-monitoring.md#daily-ai-limit) counts these calls at the prices above. A Haiku 5.5 call with a prompt over 100,000 tokens costs more than the entry's price, so the limit undercounts it. Azure itself sends budget alerts but does not stop calls.

---

### UI Model Combos

Model combos are named presets that bundle embedding, LLM, and reranking models together. Users select these from the **Models** dropdown in the top bar.

```json
{
  "ui_model_combos": {
    "Azure Foundry": {
      "default": true,
      "embedding_model": "azure_small",
      "sparse_model": "bm25",
      "summarization_model": {
        "model": "gpt-4.1-mini",
        "max_tokens": 4096,
        "temperature": 0.1
      },
      "semantic_highlighting_model": {
        "model": "gpt-4.1-mini",
        "max_tokens": 4096,
        "temperature": 0.0
      },
      "reranker_model": "Cohere-rerank-v4.0-fast"
    }
  }
}
```

### Choosing which combo users start on

`"default": true` marks the combo a visitor starts on. It is optional: with no
combo flagged, the first one in the file is used, so the order of
`ui_model_combos` decides it. Flagging one explicitly means reordering the file
no longer changes which models people get by default.

Flag at most one. If several are flagged the first of them wins, and if the
flagged combo's embedding model is not indexed for the datasource being viewed
— so it does not appear in the **Models** dropdown for that datasource — the
first combo that *is* available is used instead.

The same flag decides the combo used by the evaluation harness and the A2A
server when a request does not name one, so the whole system starts from the
same place.

> **Hiding the picker.** Removing the **Models** dropdown is a branding change,
> not a setting: a deployment that offers one combo can hide it with CSS in its
> `CUSTOMIZE_ASSETS` overlay (see [Customization & Branding](customization.md)).
> Hiding it does not restrict the combos — the API still accepts any of them —
> so a single-combo deployment should also list only that combo here.

| Field | Type | Description |
|-------|------|-------------|
| `embedding_model` | string | Key from `supported_embedding_models` for dense search |
| `sparse_model` | string | Sparse model name (typically `"bm25"`) |
| `summarization_model` | object | LLM settings for AI summaries (model, max_tokens, temperature) |
| `semantic_highlighting_model` | object | LLM settings for semantic phrase highlighting |
| `assistant_model` | object | Optional. LLM settings for the research assistant and Briefs; without it they use `summarization_model` |
| `judge_model` | object | Optional. `{"model": "<supported_llms key>"}`: the model that judges evaluation runs and the Brief citation check. Without it the summary model judges itself, which tends to favour its own answers, so set a different model. |
| `reranker_model` | string | Key from `supported_rerank_models` |

> **Validation:** At startup, Evidence Lab validates that every model reference in your combos exists in the corresponding registry. Invalid references prevent the application from starting.

A group can override the combo's summary, Brief and judge models in Group Settings > LLMs (see [User Administration](user-administration.md#llms)).

---

### Datasource Configuration

Each datasource is a named entry under `datasources`. The key is a human-readable name (e.g., `"UN Humanitarian Evaluation Reports"`), and the value contains all configuration for that data source.

#### Top-Level Datasource Fields

| Field | Type | Description |
|-------|------|-------------|
| `data_subdir` | string | Directory name under `data/` (e.g., `"uneg"`). Also used as the internal identifier for collections. |
| `field_mapping` | object | Maps your metadata fields to Evidence Lab's internal fields |
| `example_queries` | string[] | Suggested queries shown on the homepage |
| `default_filter_fields` | object | Filters shown in the search sidebar (field name → display label). A brief's filters use the same fields, plus the taxonomy filters (see [Filters and settings](../using-evidence-lab/brief.md#filters-and-settings) in the Brief guide). If you remove a field that saved briefs use, those briefs show it as no longer available, and they can't be researched until it is removed from them. |
| `metadata_panel_fields` | object | Fields shown in the document metadata panel |
| `heatmap` | object | Optional. The Heatmapper's menus and the view it opens on (see [Heatmapper menus and opening view](#heatmapper-menus-and-opening-view)) |
| `pipeline` | object | Processing pipeline configuration (see below) |

#### Heatmapper menus and opening view

By default, the [Heatmapper](../using-evidence-lab/heatmapper.md) lists its fields in the order of `default_filter_fields`, then the AI-generated tags, and opens on Document Type by Year Published. Add a `heatmap` block to a data source to change this for the Heatmapper only. The filters on the Search page and beside the Heatmapper keep their own order.

```json
"heatmap": {
  "rows": ["queries", "region", "country", "published_year", "document_type"],
  "columns": ["region", "country", "published_year", "document_type"],
  "default_row": "region",
  "default_column": "published_year",
  "default_latest_years": 5
}
```

Every key is optional.

| Field | Type | Description |
|-------|------|-------------|
| `rows` | string[] | The fields in the Rows menu, in order. Use the field names from `default_filter_fields`, `tag_<taxonomy>` for an AI-generated tag, `queries` for Search query and `title` for Report Title. A field you leave out is not in the menu. AI-generated tags always come last, under their own heading. |
| `columns` | string[] | The fields in the Columns menu, in order. `queries` and `title` can only be rows. Without this list, a field with more than 20 values is left out of the Columns menu. A field you list here always appears, however many values it has. Each value is one column, and each cell is one search, so a field with many values makes a wide grid that takes longer to fill. |
| `default_row` | string | The field the rows open on. It must be in the Rows menu. Default: `document_type`. |
| `default_column` | string | The field the columns open on. It must be in the Columns menu. Default: `published_year`. |
| `default_latest_years` | int | Opens the Heatmapper filtered to this many of the most recent years that have documents. Readers can pick other years, or choose **Clear filters** to see them all. Without it, every year is shown. |

A shared Heatmapper link opens exactly as it was shared, even on a field the menus leave out. If the block names a field the data source doesn't have, the Heatmapper shows a message that names it. The web app reads the block from the API when the page loads, so changing it needs no rebuild of the web app. It doesn't change the Heatmapper inside Claude, where people name the rows and columns themselves.

#### Which data source a request uses when it names none

Most requests name their data source. When one doesn't, such as an MCP or A2A client that leaves it out, Evidence Lab uses the deployment's only data source. With several data sources, set `DEFAULT_DATA_SOURCE` in `.env` to the `data_subdir` of the one to use (for example `DEFAULT_DATA_SOURCE=uneg`). Without it, such a request is refused with a 400 that lists the valid sources. The setting does not give anyone access: a signed-in user still needs a group that grants the source.

#### Field Mapping

The `field_mapping` object is how you tell Evidence Lab which fields in your source metadata correspond to its internal schema. The left side is Evidence Lab's field name, the right side is your metadata's field name.

```json
{
  "field_mapping": {
    "title": "display_title",
    "organization": "agency",
    "published_year": "YEAR(docdt)",
    "country": "country_name",
    "document_type": "fixed_value:Evaluation Report",
    "pdf_url": "pdf_url",
    "report_url": "report_url"
  }
}
```

**Core fields you can map:**

| Evidence Lab Field | Description |
|-------------------|-------------|
| `title` | Document title |
| `organization` | Publishing organization |
| `published_year` | Year of publication |
| `document_type` | Type of document |
| `country` | Country or countries covered |
| `region` | Geographic region |
| `language` | Document language |
| `abstract` | Document abstract or description |
| `pdf_url` | URL to the PDF file |
| `report_url` | URL to the report landing page |

**Three types of mapping values:**

1. **Direct field reference** — `"title": "display_title"` maps directly to the `display_title` field in your metadata JSON.

2. **Fixed value** — `"organization": "fixed_value:World Bank"` sets the field to a constant value for every document. Useful when all documents in a datasource come from the same organization.

3. **Transform function** — `"published_year": "YEAR(docdt)"` applies a function to extract a value from a source field.

#### The YEAR() Macro

The `YEAR()` macro extracts a four-digit year from an ISO 8601 date string. This is useful when your metadata stores full dates but Evidence Lab needs just the year.

**Syntax:** `YEAR(field_name)`

**Example:** If your metadata contains `"docdt": "2023-06-15T00:00:00Z"`, the mapping `"published_year": "YEAR(docdt)"` produces `"2023"`.

The macro handles various date formats including ISO 8601 with timezone indicators. If the date cannot be parsed, the field is set to `null` and a warning is logged.

#### Multi-Value Fields

Fields like `country`, `region`, and `theme` support multiple values. If the source metadata contains semicolon-separated values (e.g., `"Kenya; Tanzania; Uganda"`), Evidence Lab automatically splits them into a list. Scalar fields like `title`, `published_year`, and `organization` are always stored as single values.

---

### Pipeline Stages

The `pipeline` object within each datasource configures each processing stage:

#### Download

```json
{
  "pipeline": {
    "download": {
      "command": "pipeline/integration/my-integration/download.py",
      "args": ["--data-dir", "{data_dir}", "--num-records", "{num_records}"]
    }
  }
}
```

The `args` array supports placeholders that are resolved from orchestrator CLI arguments:

| Placeholder | CLI Argument | Description |
|-------------|-------------|-------------|
| `{data_dir}` | (automatic) | Target download directory |
| `{num_records}` | `--max-results` | Maximum documents to download |
| `{year}` | `--year` | Filter by specific year |
| `{from_year}` | `--from-year` | Start of year range |
| `{to_year}` | `--to-year` | End of year range |
| `{agency}` | `--agency` | Filter by organization |

When a placeholder resolves to `null`, both it and its preceding flag are cleanly omitted from the command line.

#### Parse

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `table_mode` | string | `"fast"` | Docling table extraction: `"fast"` or `"accurate"` |
| `no_ocr` | boolean | `true` | Disable OCR for faster processing |
| `images_scale` | float | `1.0` | Image resolution scale factor |
| `enable_superscripts` | boolean | `true` | Enable superscript/footnote detection |
| `use_subprocess` | boolean | `false` | Run parsing in a subprocess for OOM protection |
| `subprocess_timeout` | int | `1200` | Timeout in seconds for subprocess parsing (20 minutes) |
| `ocr_fallback` | boolean | `false` | Retry with OCR when the first parse is thin: fewer than 10 words in total, or fewer than `ocr_fallback_min_words_per_page` words per page on average (scanned image PDFs). Also available as the `--ocr-fallback` CLI flag — note the flag additionally re-queues *every* `summarize_failed` and `parse_failed` document for re-parsing, whereas the config setting only changes how documents that are parsed anyway are handled. When OCR is applied, `sys_ocr_applied` is set to `true` in the document record. |
| `ocr_fallback_min_words_per_page` | int | `25` | With `ocr_fallback`, the per-page average below which a parse is retried with OCR. A scanned report with a text cover page parses to a few hundred words across many pages and would otherwise slip past the absolute 10-word floor (measured: 80 pages → 208 words, 93 → 194, 20 → 119), then summarise to nothing. Real documents run to hundreds of words per page. `0` turns the per-page rule off and keeps the absolute floor. |

#### Chunk

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `max_tokens` | int | **Yes** | Maximum token count per chunk |
| `min_substantive_size` | int | No (default: 100) | Minimum number of characters a chunk needs to be kept. A shorter chunk is dropped unless it holds a list item, a heading, a caption or footnotes. The stock `config.json` sets 50. A change applies to documents processed after it |
| `tokenizer` | string | **Yes** | Tokenizer model ID for counting tokens |
| `tokenizer_revision` | string | **Yes** | The commit hash of the `tokenizer` model on Hugging Face. The pipeline downloads that exact version, so every run counts tokens the same way. The stock `config.json` sets `3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3` for `intfloat/multilingual-e5-large`. Find a model's commit hashes on its Hugging Face page, under Files and versions |

#### Summarize

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `enabled` | boolean | `true` | Enable document summarization |
| `dense_model` | string | Required | Embedding model for extractive summarization |
| `llm_model` | object | Required | LLM configuration (model, temperature, max_tokens) |
| `llm_workers` | int | `1` | Concurrent LLM inference workers |
| `context_window` | int | `29000` | Max characters for LLM context (larger documents use map-reduce) |
| `mode` | string | `map_reduce` | How summaries are written: `map_reduce` or `single_prompt` (see below) |
| `single_prompt_context_window` | int | `1048576` | Tokens a single prompt may use, counted by the model; the default is Gemini 2.5 Flash's input limit |
| `section_types` | list | every section type | Sections whose text is summarised when a summary is regenerated in the app |

**Summary modes.** In `map_reduce` mode a document that fits in `context_window` is summarised in one call; a larger one is split into parts, each part is summarised, and the part summaries are combined. In `single_prompt` mode all the text goes to the model in one call. Before sending, the prompt is counted in tokens by the model that will read it; if those tokens plus the summary's `max_tokens` are more than `single_prompt_context_window`, it stops with an error naming both numbers rather than switching to map reduce. A model that cannot count its tokens exactly (Hugging Face models) cannot be used for a single prompt. The window defaults to 1,048,576 tokens, Gemini 2.5 Flash's input limit; set it lower for data sources whose summaries are written by a smaller model, whether the pipeline's `llm_model` or, for summaries regenerated in the app, the summarization models of the [UI model combos](#ui-model-combos). The map-reduce `context_window` counts one character as one token, which is cautious for English text.

**Summary prompt.** What a summary must contain is set by `prompts/summary_instructions.j2`. Administrators can use a different prompt when they regenerate summaries in the app, and groups can set a default one (see [Document Summaries](document-summaries.md)). The pipeline always uses the file.

**Summaries set in the app.** A summary written, edited or regenerated in the app is kept when the document is reprocessed, unless the person reprocessing chooses to replace it.

#### Tag

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `enabled` | boolean | `true` | Enable document tagging |
| `dense_model` | string | Required | Embedding model for semantic tagging |
| `llm_model` | object | — | LLM configuration for taxonomy classification |
| `taxonomies` | object | — | Taxonomy definitions (see below) |

#### Index

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `batch_size` | int | `10` | Chunks to embed and upsert per batch |
| `embedding_workers` | int | `4` | Concurrent embedding threads |
| `dense_models` | string[] | `[]` | Embedding models to generate vectors for |
| `sparse_models` | string[] | `["bm25"]` | Sparse models for keyword search |
| `oversize_chunks_strategy` | string | `"truncate"` | Handle oversized chunks: `"truncate"` or `"stop"` |

> **Important:** The `dense_models` list determines which embedding vectors are stored in Qdrant. Only UI model combos whose `embedding_model` appears in this list will be available in the UI.

---

### Taxonomies

Taxonomies let you classify documents into categories using AI. Each taxonomy defines a set of values with LLM prompts that guide the classification.

```json
{
  "taxonomies": {
    "sdg": {
      "name": "United Nations Sustainable Development Goals",
      "level": "document",
      "input": "summary",
      "type": "multi",
      "values": {
        "sdg1": {
          "name": "SDG1 - No Poverty",
          "definition": "End poverty in all its forms everywhere",
          "llm_prompt": "Assign this tag if the document discusses..."
        }
      }
    }
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Display name for the taxonomy |
| `level` | string | Classification scope: `"document"` |
| `input` | string | Input to the LLM: `"summary"` (uses the document summary) |
| `type` | string | `"multi"` allows multiple values per document |
| `values` | object | Dictionary of taxonomy values, each with `name`, `definition`, and `llm_prompt` |

Taxonomy results are stored as `tag_{taxonomy_key}` fields (e.g., `tag_sdg`) and automatically appear as filter facets in the search sidebar.

Each taxonomy requires corresponding Jinja2 prompt templates in the `prompts/` directory: `taxonomy_{key}_system.j2` and `taxonomy_{key}_user.j2`.

---

### Running the Pipeline

```bash
# Process documents from a specific data source
docker compose exec pipeline \
  python -m pipeline.orchestrator --data-source uneg --skip-download --num-records 10

# Download and process
docker compose exec pipeline \
  python -m pipeline.orchestrator --data-source uneg --num-records 50

# Process a specific year range
docker compose exec pipeline \
  python -m pipeline.orchestrator --data-source uneg --from-year 2020 --to-year 2024

# Reprocess a single document
docker compose exec pipeline \
  python -m pipeline.orchestrator --data-source uneg --file-id doc_123
```

| Flag | Description |
|------|-------------|
| `--data-source` | Datasource `data_subdir` to process |
| `--skip-download` | Skip the download stage (process existing files only) |
| `--skip-scan` | Skip the scan that compares the metadata and document files with what is stored (see below) |
| `--num-records` | Limit number of documents to process |
| `--year` | Process documents from a specific year |
| `--from-year` / `--to-year` | Process a year range |
| `--agency` | Filter by organization |
| `--file` | Process a specific file path |
| `--file-id` | Process a specific document by ID |

#### When a document's metadata or file changes

Every run without `--skip-scan` compares each document's metadata file and document file with what it stored last time. Editing the source metadata and running the pipeline again updates the documents already in the library.

- **Only the metadata changed.** The new values replace the old ones in the database, in the document's search entry and in every passage of the document. A field that had a value and is now empty in the metadata is removed, so search filters stop matching the old value. Fixed values from `field_mapping` (`fixed_value:...`) stay. The document keeps its summary, tags, table of contents, page count and its record of each stage, and it isn't processed again.
- **The file changed.** The document's passages are deleted and its status goes back to `downloaded`, so the pipeline parses, summarizes, tags and indexes it again, as it does a new document. Until then, it doesn't appear in search results. Its old summary and tags stay until the new ones replace them.

---

#### Stopping when the data disk fills

Parsed output is large — one data source held 17k source documents but 352 GB of parsed output — so the data disk can fill mid-run. When it does, every remaining document fails *individually* with `OSError: [Errno 28] No space left on device` and is marked `parse_failed` as if the document itself were bad, and a long run churns through its whole queue producing nothing but failures.

The pipeline therefore stops itself when the disk is full:

- **Before starting workers** and **after every completed document**, it checks free space at the data directory and stops if it is below `PIPELINE_MIN_FREE_DISK_MB` (default **5120**, i.e. 5 GB).
- If any worker reports a `No space left on device` error, the run stops immediately regardless of that figure.

The run exits with a clear message and a non-zero status. Documents that were in flight are left in their stage status (`parsing`, `summarizing`, …); after freeing space, put them back in the queue with:

```bash
python scripts/pipeline/reset_failed_statuses.py --data-source <name> --include-stuck
```

Documents that already failed with the ENOSPC error are in `parse_failed` and are reset by the same command — they are not corrupt, they simply ran out of disk.

Set `PIPELINE_MIN_FREE_DISK_MB=0` to turn off the free-space floor; the reaction to an actual ENOSPC error stays on. The variable is optional and a stock deployment needs no setting.

#### Capping a worker's memory

A single pathological document can make the parser's memory grow without bound — measured on one 237-page PDF: a worker went from ~5 GB to **42 GB** inside Docling's convert, with no log output, while an ordinary 190-page document peaked at 5.8 GB. Several such workers at once exhaust the machine's memory, and on a laptop that ends in a kernel panic rather than a failed document.

The orchestrator therefore watches every worker's memory and, when one exceeds `PIPELINE_MAX_WORKER_MEMORY_MB` (default **12288**, i.e. 12 GB — about twice the normal footprint), it marks that document `parse_failed` with the measured figure in the reason, kills the worker, and continues with the rest of the queue. The pool replaces the worker automatically.

The figure measured is the one the operating system attributes to the process: `phys_footprint` on macOS (what Activity Monitor and `top` show — resident size alone understates a ballooning worker by more than ten times there) and RSS on Linux.

Each worker's process title shows the document it is on, so `ps` tells you what a large worker is doing:

```
EvLab-Pipeline-37080 e6e47267-68e5-5779-8112-9c2f56fe5768
```

Set `PIPELINE_MAX_WORKER_MEMORY_MB=0` to turn the cap off. It applies to parallel runs (`--workers` > 1); a sequential run processes documents in the orchestrator's own process, which cannot be killed without ending the run, and says so at startup.

### Running on the Host (Hardware Acceleration)

Docker doesn't always provide GPU or MPS acceleration for computationally intensive pipeline stages like document parsing and embedding. For large corpora, running the pipeline directly on the host machine can be significantly faster.

Evidence Lab includes a host execution script at `scripts/pipeline/run_pipeline_host.sh` that automates the setup.

#### What the Script Does

1. **Creates a virtual environment** at `~/.venvs/evidencelab-ai` with all pipeline dependencies
2. **Detects the operating system** (macOS or Linux) and patches dependencies accordingly
3. **Stops the Docker embedding server** to free GPU/MPS resources
4. **Starts a native embedding server** for direct hardware acceleration
5. **Remaps service hostnames** — Docker service names like `qdrant` and `postgres` are automatically switched to `localhost`
6. **Waits for Qdrant** to become reachable before starting processing

#### Prerequisites

- **Docker services running** — Qdrant and Postgres must be running (via `docker compose up -d qdrant postgres`)
- **LibreOffice** — required for document format conversion
- **Data directory** — if `DATA_MOUNT_PATH` is set in `.env`, create a symlink: `ln -s "$DATA_MOUNT_PATH" ./data`

#### macOS (Apple Silicon)

On macOS, the script enables **MPS (Metal Performance Shaders) acceleration** for Docling parsing and embedding inference.

Install LibreOffice:

```bash
brew install --cask libreoffice
```

The script automatically:
- Upgrades `transformers` for Docling rt_detr_v2 model support
- Removes `optimum` to avoid BetterTransformer/MPS incompatibilities
- Installs `infinity-emb` for native embedding serving
- Sets `OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES` for multiprocessing compatibility

#### Linux (CUDA GPU)

On Linux, the script enables **CUDA GPU acceleration** for parsing and embedding.

Install LibreOffice:

```bash
sudo apt install libreoffice
```

The script installs:
- `infinity-emb==0.0.77` with version pinning for stability
- `sentence-transformers>=3.0` for embedding support
- CLI monitoring tools

#### Usage

```bash
# Default: process 'uneg' datasource with 7 workers, skip download/scan
./scripts/pipeline/run_pipeline_host.sh

# Process a specific document by ID
./scripts/pipeline/run_pipeline_host.sh --data-source uneg --file-id doc_123

# Custom worker count
./scripts/pipeline/run_pipeline_host.sh --workers 14

# Pass any orchestrator arguments directly
./scripts/pipeline/run_pipeline_host.sh --data-source my_source --num-records 100
```

When run without arguments, the script defaults to `--data-source uneg --workers 7 --skip-download --skip-scan --recent-first`.

#### Environment Variables

| Variable | Description |
|----------|-------------|
| `QDRANT_HOST` | Auto-remapped from `qdrant` to `localhost` |
| `POSTGRES_HOST` | Auto-remapped from `postgres` to `localhost` |
| `QDRANT_API_KEY` | Passed through for authenticated Qdrant connections |
| `DATA_MOUNT_PATH` | Validated against `./data` symlink target |
| `QDRANT_WAIT_SECS` | Timeout for Qdrant health check (default: 60) |
| `INTEGRATION_FILE_ID` | Process a specific file in integration test mode |

---

### Validation

Evidence Lab validates your configuration at startup:

- **Model references** — every model referenced in `ui_model_combos` and `pipeline` sections must exist in the corresponding registry
- **Required fields** — `chunk.max_tokens`, `chunk.tokenizer`, `summarize.llm_model.model`, and `tag.dense_model` are validated in processor constructors
- **Taxonomy templates** — each configured taxonomy must have matching Jinja2 prompt templates in the `prompts/` directory

Invalid configuration raises a `ValueError` and prevents the application from starting, so you'll catch errors early rather than encountering them mid-pipeline.

### Add Cohere vectors to an existing index

From the pipeline image, count the chunks missing multilingual Embed v4 vectors at 1536 dimensions:

```sh
python -m scripts.pipeline.prepare_reindex --data-source wfp --add-model aws_cohere_embed_v4_1536 --dry-run
```

When ready, run the same command with `--add-model` and omit `--dry-run`. Keep `--add-model` on every invocation for this operation. The command adds the named field to both existing collections and embeds the saved PostgreSQL text for each missing chunk. Document points hold metadata. A retry skips chunks that already have the field. The final count must show zero missing chunks before switching a group. Include the chosen model alongside Titan in the datasource’s `pipeline.index.dense_models` for subsequent ingestion.
