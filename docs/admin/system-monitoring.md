## System Monitoring

Evidence Lab provides built-in monitoring tools to track pipeline performance, document processing, corpus statistics, and user activity. Access them from the **Monitor** dropdown in the top navigation bar.

---

### Pipeline View

The Pipeline view gives you a high-level overview of your document processing status.

![Pipeline view with Sankey diagram](../images/monitor/pipeline-view.png)

**Key Metrics Cards** — four summary cards at the top show:
- **Total Reports** — total document count in the corpus
- **Indexed Reports** — successfully processed and searchable
- **Agencies** — number of publishing organizations
- **Success Rate** — percentage of documents that made it through the full pipeline

**Sankey Diagram** — the flow chart below shows how documents move through each processing stage: Organizations → Downloaded → Parsed → Summarized → Tagged → Indexed. Error branches (Parse Failed, Summarize Failed, etc.) are shown as side flows so you can quickly spot where documents are dropping out.

Hover over any node or link in the diagram to see detailed counts and tooltips.

---

### Stats View

The Stats view shows interactive bar charts breaking down your document corpus by different attributes.

![Stats view with bar charts](../images/monitor/stats-view.png)

Toggle between seven breakdown views using the buttons at the top:

| View | Shows |
|------|-------|
| **Year** | Documents by publication year |
| **Type** | By document type |
| **Organization** | By publishing organization |
| **Language** | By document language |
| **Format** | By file format |
| **Country** | By country covered |
| **Status** | By processing status (indexed, parsed, error, etc.) |

Each bar is color-coded by processing status. Click any bar to jump to the Documents view pre-filtered to that category.

---

### Processing View

The Processing view shows real-time performance metrics for your pipeline.

![Processing performance charts](../images/monitor/processing-view.png)

Toggle the time range: **Last 24 hours**, **Last 48 hours**, or **All Time**.

Three charts are shown:

1. **Throughput** — dual-axis bar chart showing indexed documents and pages indexed per time bucket
2. **Phase Distribution** — 100% stacked bar chart showing how processing time is split between Parsing, Summarizing, Tagging, and Indexing
3. **Error Chart** — stacked bar chart showing error counts by type (parse failed, summarization failed, indexing failed)

---

### Documents View

The Documents view is a full document library with detailed inspection tools.

![Documents library](../images/monitor/documents-view.png)

Features include:

- **Sortable, filterable table** — columns for title, organization, year, type, status, and more
- **Free-text search** — find documents by title or metadata
- **Export to Excel** — downloads the page currently on screen as a spreadsheet, the same rows in the same order after sorting and filtering, so the **Per page** setting decides how many rows you get. Three columns carry more than the table shows: the whole AI summary rather than the preview, the document's table of contents from the **Contents** link, and the full document record from the **Metadata** link as JSON. Each AI tag taxonomy (SDG and any others configured) gets its own column holding the complete tags as JSON — code, name and the model's reason — not just the codes. The status logs, the processing timeline and the chunks are not exported; they are per-document detail rather than properties of the row.
- **Column filter popovers** — click any column header to filter by specific values
- **Server-side pagination** — efficiently browse large corpora; **Per page** beside the page buttons shows 5, 10 (the default), 50 or 100 documents a page, and is kept in the link (`page_size`)

Click any document row to access detailed inspection modals:

| Modal | What It Shows |
|-------|---------------|
| **Summary** | The AI-generated summary, with how, when and by whom it was made; administrators can edit or regenerate it (see [Document Summaries](document-summaries.md)) |
| **TOC** | Table of contents with section classification; administrators can correct the classification, approve it or run it again |
| **Metadata** | Full document metadata including source fields |
| **Processing Timeline** | Stage-by-stage processing history with timestamps |
| **Processing Logs** | Raw processing output and error messages (administrators only) |
| **Chunks** | Vector chunks with PDF viewer overlay |
| **PDF Preview** | Inline PDF viewer |
| **Taxonomy** | AI-assigned taxonomy tags with confidence |
| **Reprocess** | Re-trigger the processing pipeline for this document (administrators only) |

Administrators can also tick documents and **Regenerate summaries** for all of them in a queue; see [Document Summaries](document-summaries.md).

Correcting or re-running a table of contents, reprocessing a document, the processing queue and the processing logs are for signed-in administrators. Other users do not see these controls, and the API refuses them, so a deployment without sign-in cannot use them from the app; run the pipeline from the command line instead (see [Pipeline Configuration](pipeline-configuration.md)).

---

### User Activity (Admin)

Administrators can track all search activity from the **Admin Panel → Activity** tab.

![Admin Activity panel](../images/admin/activity-panel.png)

The Activity panel shows:

- **Searchable, sortable table** — columns for Date, User, Query, number of Results, Search time, Summary time, and Heatmap time
- **Filter by user** — narrow down to a specific user's activity
- **Expandable rows** — click any row to see the complete detail:
  - **URL** where the search was performed
  - **Filters applied** — every search parameter the user set
  - **Timing breakdown** — search, summary, and heatmap durations
  - **AI Summary** — the full generated summary with citations
  - **Research Tree** — if the user explored sub-topics, the full drilldown tree is shown
  - **Search Results** — snapshot of the results the user saw
  - **Heatmap Data** — for heatmap searches, the full cell count cross-tabulation
- **Export to Excel** — click **"Download Activity"** to export all activity as an XLSX file

The export includes: Date, User Email, User Name, Query, Results count, Search/Summary/Heatmap timing, AI Summary text, URL, Has Ratings flag, and Search ID.

Semantic highlighting is not listed or exported. It asks a model once for every passage a person looks at, so it is not logged as activity. Its tokens and cost are still counted on the [LLM Usage](#llm-usage-admin) tab.

> **Privacy note:** Activity logging works for both authenticated and anonymous users (anonymous users are tracked by session ID). All activity data is automatically anonymized when a user deletes their account.

### LLM Usage (Admin)

The **Admin Panel → LLM Usage** tab rolls up LLM token consumption and cost
from the activity log, bucketed by day / week / month and grouped by user or
user group, with an optional activity-type filter and XLSX export.

Token usage is recorded **server-side at the source**: the backend writes (or
accumulates onto) the activity row the moment an LLM call finishes, so every
token-consuming part of the system is covered — not just calls made from a
browser tab. Tracked activity types:

| Type | What it covers | Attributed to |
|------|----------------|---------------|
| `search` | Search AI summaries, including drill-down summaries (accumulated onto the search's row) | The searching user / session |
| `assistant-basic` / `assistant-deep-research` | Research assistant turns (all internal agent steps summed) | The chatting user / session |
| `brief` | One row per brief, accumulating outline generation, per-section deep research, and section edits | The brief's author |
| `highlight` | Semantic highlighting LLM calls, added up into one total per person per day. A highlight call is not logged as activity of its own, and these totals are not shown in the Activity tab | The viewing user / session |
| `evaluation` | One row per evaluation run (AI-summary + LLM-judge calls, also visible per run in the Evaluation tab) | The admin who clicked **Run** |
| `a2a-assistant` | Research assistant calls made through the A2A protocol server (the MCP server directs research to A2A; `mcp-assistant` is reserved for a future MCP research tool) | Anonymous; the caller's API identity is kept in the row's filters |
| `translation` | Translations made with the deployment's LLM (`TRANSLATION_PROVIDER=llm`) | The signed-in reader who asked for the translation; anonymous when no one is signed in |
| `pipeline` | Ingestion stages (summarization, TOC classification, taxonomy tagging) — one row per document per stage | Anonymous; stage, data source, and document id are kept in the row's filters |

Cost (USD) is computed server-side per call from the pricing table in
`ui/backend/utils/llm_costs.py`, keyed by the `supported_llms` model key.
Models without a configured rate (e.g. self-hosted HuggingFace models) show
token counts with a "—" cost.

> **Not metered:** embedding and reranker calls. Rerankers report no token
> counts, and the embedding client does not currently expose the provider's
> usage envelope — both are candidates for a follow-up.

Document ingestion (`pipeline`) has no user or group, so it gets its own
**(pipeline)** line when grouping by user and when grouping by group.

#### Environmental footprint

The tab also estimates the **energy**, **greenhouse gas emissions** and
**water** behind the AI's writing, with [EcoLogits](https://ecologits.ai), an
open-source tool from the CodeCarbon non-profit. Each figure is shown as a
range from low to high, in watt-hours (Wh), grams of CO₂ equivalent (g CO₂e)
and millilitres (mL). The XLSX export has the same figures in kWh, kg CO₂e and
litres.

**How it is worked out.** Each AI call is estimated when it is recorded. EcoLogits
works out the call's footprint from five things: how many output tokens the
model wrote, how big the model is, how fast it writes, the hardware such
models usually run on, and the data centre's efficiency and electricity. Each
call uses its own model, so a line that adds up calls to several models is
still right.

**Figures can change a little when Evidence Lab is upgraded.** EcoLogits
updates the figures it holds for each model, and a new Evidence Lab release
may bring a newer EcoLogits. From then on, the same call can get a slightly
different estimate. Calls recorded before the upgrade keep the figures they
were given at the time. The pop-up described below always shows the EcoLogits
version in use now.

The figures are ranges because some of these inputs are uncertain. Most model
makers don't publish how big their models are. EcoLogits estimates their size
as a range, and warns that these figures are less precise.

**Where each figure comes from.** The **Basis** column shows a badge for each
model a row's figures rest on. A badge marked **Assumed** (amber) means
EcoLogits doesn't cover that model itself, so its figures rest on other
models', and the note under the table says how for each one.

**Click a badge** to see how that model's figures are worked out. The pop-up
shows:

- the assumption, if one was made, and links to its sources;
- the models the estimate uses. For each one it gives the model's size, and
  says whether its maker published that size or EcoLogits estimated it. It
  also gives the data-centre figures EcoLogits uses for the model's maker, and
  the electricity where the model runs;
- the calculation for an example call that writes 1,000 output tokens: each
  model's result, then the range recorded, which runs from the lowest of their
  low figures to the highest of their high figures. Every call is worked out
  this way with its own number of output tokens, and each line of the table
  adds up its calls;
- what is counted: every AI call that writes text, including document
  processing (document summaries, section classification and taxonomy tags),
  but not embedding or reranking;
- how EcoLogits works, with links to its website, its method, its paper and
  its code, and the EcoLogits version used.

The assumptions are:

- **Amazon Nova 2 Lite and Nova Pro.** Amazon doesn't publish how big Nova is,
  and EcoLogits has no figures for it, so we estimate it from similar models.
  SAEF, a published dataset of AI emission factors, puts Nova Lite in its
  small-model class and Nova Pro in its mid-size class, going by how Amazon
  describes the models (G. Llopis-Garcia, *Sustainable Production and
  Consumption* 70 (2026) 320–347,
  [doi:10.1016/j.spc.2026.11.003](https://doi.org/10.1016/j.spc.2026.11.003)).
  For each Nova call, we run EcoLogits several times, as if each of a few
  models from the same class had written the same output tokens. The figure
  shown runs from the lowest of those results to the highest.
  - Nova 2 Lite uses four small models: Haiku 4.5, GPT-4.1 mini, Gemini 2.5
    Flash and Gemini 3.8 Flash.
  - Nova Pro uses two mid-size models: Llama 3.1 70B and Sonnet 4.6.

  EcoLogits covers many more models in both classes, so these are a choice,
  not the whole class. Some mid-size models it covers, such as Gemini 2.5 Pro,
  have much higher estimates.
- **Llama 3.3 70B.** EcoLogits has no figures for it, so we run EcoLogits as if
  Llama 3.1 70B had written the same output tokens. The two models have the
  same design and exactly the same number of parameters, which is mainly what
  EcoLogits' estimate depends on.

**What is not counted.**

- **Models with no estimate.** Some models aren't in EcoLogits' list and have
  no stand-in set, for example Qwen3-Next 80B, the stock Hugging Face model.
  Their calls get no estimate rather than a guessed one. To estimate such a
  model, name an EcoLogits model to stand in for it, with the reason, in the
  model's `ecologits` setting in `config.json` (see
  [LLM Models](pipeline-configuration.md#llm-models-supported_llms)).
- **Embedding and reranking calls.** Embedding turns document text and each
  search query into numbers so they can be searched, when documents are
  processed and on every search. Reranking puts search results in order.
  Evidence Lab doesn't record these calls, and EcoLogits only estimates models
  that write text, so they have no tokens, cost or footprint on this tab.
- **The prompt.** EcoLogits counts the tokens a model writes, not the ones it
  reads.
- **Usage recorded before the estimates began.** Older rows don't record how
  many output tokens each model wrote, so they can't be estimated afterwards.
  They show "—".

The note under the table says how many of the period's output tokens have no
estimate, so you can see how much of the AI use the figures cover.

**Where the models run matters.** The same call has very different emissions on
different grids. In EcoLogits' data, a kilowatt-hour emits about 0.035 kg CO₂e
in Sweden, 0.26 kg in Ireland, 0.38 kg in the USA and 0.46 kg on the world
average. EcoLogits assumes the USA for Anthropic, OpenAI and Google models
unless told otherwise, so set `electricity_mix_zone` on each model in
`config.json` to where yours runs (see
[LLM Models](pipeline-configuration.md#llm-models-supported_llms)). The data
centre's efficiency figures come from EcoLogits' figures for the model's maker,
not from your cloud provider.

**Use them for comparisons and trends.** These are estimates from a published
method, not a measured carbon account. They are most useful for comparing
models, periods and activities, and for seeing which uses account for most of
the footprint. For how EcoLogits works, see its
[methodology](https://ecologits.ai/latest/methodology/llm_inference/) and its
paper: S. Rincé and A. Banse, *EcoLogits: Evaluating the Environmental Impacts
of Generative AI*, Journal of Open Source Software 10(111), 7471 (2025),
[doi:10.21105/joss.07471](https://doi.org/10.21105/joss.07471).

### Daily AI limit

`AI_DAILY_COST_LIMIT_USD` is the most the site's AI features may cost in one
UTC day, in US dollars, priced as the LLM Usage tab prices them. Set it on
the api and the MCP server (they share the day's total). Unset means no limit;
`0` turns the AI features off.

- **What stops.** Once the day's total reaches the limit, every AI request is
  refused until 00:00 UTC with *"Today's AI allowance for this site has been
  used. Search still works; AI features return at 00:00 UTC."* (HTTP 429 with
  `Retry-After`). That covers search summaries, the research assistant and
  brief sections, brief outlines and edits, document summaries, LLM
  translation, the admin evaluation runs and brief checks, and the MCP and A2A
  assistant. Semantic highlighting is left out and keyword highlighting carries
  on. Search, browsing and the heatmap keep working.
- **What counts.** The cost of every AI call the api and the MCP server make,
  added to that UTC day's total (`ai_daily_spend`) as each call is recorded.
  Pipeline runs are neither counted nor stopped, because stopping one midway
  would mark its documents failed; watch them with your cloud's usage alarms.
  Embedding and reranker calls add nothing. A call is priced by the model's
  `supported_llms` key, whether the request names the model by that key, by
  the provider's model id (such as `us.amazon.nova-2-lite-v1:0`) or not at
  all, which means the default model.
- **Nobody is exempt**, administrators included: raise the limit instead.
- **It can run a little over.** A request is checked when it starts, and its
  cost is added when it finishes, so requests already running when the limit
  is reached, including long deep-research questions and evaluation runs,
  carry on. Each copy of the api reads the total at most every 30 seconds.
- **When it is reached**, the first refused request of the day logs a warning
  starting `AI daily limit reached`, with the day's total and the limit. On AWS,
  the template turns that line into an email to `alert_emails`.
- **It stops start-up when it can't be counted.** A value that isn't a number
  of dollars stops the api and the MCP server at start-up. So does a model
  that has no price, because the limit could not count its use: one in
  `supported_llms` (which includes every model a group can choose in Group
  Settings > LLMs), one a model combo names (its judge too), or the default
  model (`LLM_MODEL`, or the `llm` model in config.json's `application`
  section). The error names each such model and where it is set: give it a
  `price_per_million` in its `supported_llms` entry (see [Pipeline
  Configuration](pipeline-configuration.md#llm-models-supported_llms)), add
  its price to `ui/backend/utils/llm_costs.py` under its `supported_llms` key,
  or stop using it there. A `price_per_million` in config.json takes
  precedence over that file, so a deployment can price its own region. The Hugging Face models in the stock config.json have no
  price.
- **A call that still has no price is logged.** While the limit is set, any AI
  call the api or the MCP server can't price logs an error starting
  `AI call not counted towards the daily AI limit`, naming the model.

---

### Is the site working?

Two addresses say whether a deployment can do its job. They need no sign-in, so an uptime monitor can ask them.

| Address | What it checks |
|---|---|
| `/api/health/ready` | The API can open a new database connection, and Qdrant, the search database, answers it. |
| `/mcp/health/ready` | The same, from the MCP and A2A server. |

```bash
curl -i https://your-instance.example.com/api/health/ready
```

When everything works, the answer is HTTP 200:

```json
{"status": "ready", "checks": {"database": "ok", "search": "ok"}}
```

When something fails, the answer is HTTP 503, and `checks` names the part that `failed`. The reason is in the log of the API or the MCP server, on the line that starts `Readiness check failed`. It is left out of the page because anyone can read the page.

- **Use these addresses to watch a site**, not `/api/health` and `/mcp/health`. Those only say that the server is running, and they answer normally while the database refuses every new connection.
- **An answer is reused for 10 seconds**, so asking often doesn't put load on the database.
- **On AWS**, the template watches both addresses and emails when they fail: see [Alerts on AWS](cloud-deployment.md#alerts-on-aws).
