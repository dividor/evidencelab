# Changelog

All notable changes to Evidence Lab will be documented in this file.

## [Unreleased]

Changes merged to `main` since the last release. Each pull request adds its own lines here, and anything people running Evidence Lab must do when they upgrade goes under Upgrade Notes. At release, this section becomes the version's entry, and a release can't be tagged while this section still lists changes.

## [1.7.3] - 2027-01-01

Evidence Lab 1.7.3 makes cloud deployments safer and steadier. On AWS, the site keeps working when the database password changes, instead of losing its database for about five minutes. On Azure, generated passwords are kept only in Key Vault and no longer in Terraform's files. The release also updates the packages that read PDFs and removes one that nothing used, and the tests that run before each release no longer skip any checks. Read the Upgrade Notes before upgrading an Azure deployment.

### Security

- The Azure template no longer leaves passwords in plain files. The passwords Terraform generates are only in Key Vault, and no longer in Terraform's state. The state still holds keys that Azure makes, so `deploy.sh` now refuses to keep it on your computer, and a new script, `create-state-storage.sh`, makes private Azure storage for it. `deploy.sh` also refuses keys written in `terraform.tfvars`. `generated_secrets_version` replaces every generated password, and restarts Qdrant so that it uses its new one (#937).

### Fixed

- **AWS deployments:** the site keeps working when RDS changes the database password. Until now, running services were refused by the database for about five minutes after each change, until they had restarted. They now read the new password from Secrets Manager as soon as the old one is refused. Deploy with this version's template to get the permission and the setting this needs (#942).

### Release tests

- The integration tests that run before a release no longer skip themselves. The MCP and A2A tests for search, facets, document lookup and research citations ran before the test report was loaded, so they found nothing and skipped their checks; the report is now loaded before the first test that needs it. The highlighting test called an address that doesn't exist, with no API key and no model, so it skipped on every run; it now calls the highlighter as the web app does. A missing result, browser or web app now fails the test (#941). The research test also asks a question the test report answers, and shows the assistant's reply when it has no sources: its earlier, more general question got a reply with no sources in 3 of 24 tries, which failed the first release candidate (#944).

### Dependencies

- TypeScript 7.1.2 checks the web app's types, in the production build and in CI. The lint tools don't run on TypeScript 7 yet, so they keep using TypeScript 6 through Microsoft's `@typescript/typescript6` package, installed beside it. The pages people load don't change (#939).
- docling-hierarchical-pdf 0.2.0, which sets the levels of PDF headings. Since 0.1.6 it also turned numbered paragraphs and list items into headings, so Evidence Lab stayed on 0.1.2; it now uses the new version with that step turned off, and numbered lists stay lists (#940). Parsed before and after, two of four evaluation reports gave exactly the same headings and passages. In the other two, the same headings were found at different levels, because the new version also counts headings that appear several times. In one, chapters moved from the top level to just under the report's title, so search passages now show the title above the chapter. No text was lost. Documents already processed keep their headings until they are processed again.
- Removed pdfplumber, and pdfminer.six with it. Nothing in Evidence Lab used it: Docling reads the PDFs. Its newer releases need pypdfium2 5 and Evidence Lab keeps pypdfium2 4.30.0, so every Dependabot update to it failed to install (#893). No other package version changed (#938).
- Dependabot updates. Document parsing: docling 2.159.2, docling-core 2.110.0 and docling-parse 7.29.1 (#933, #934, #936). Web app: axios 1.23.0, plotly.js 4.4.0, @vitejs/plugin-react 6.4.0 and minimatch 11.0.31 (#927, #929, #928, #920). Base images: Python 3.12 for the API and the embedding server, and Go for the Postgres image (#925, #930, #931). Notebooks: openai 3.76.1 (#932).

### Upgrade Notes

**Breaking changes: check these before you upgrade.**

- **Azure deployments:** use Terraform 1.11 or later. Before the next deploy, move Terraform's state into private storage: run `deploy/azure/scripts/create-state-storage.sh` and follow what it prints. Then run `deploy/azure/scripts/deploy.sh`, not `terraform apply`, so that the existing passwords are kept. If `terraform.tfvars` sets `provider_secrets` or `qdrant_api_key`, take them out and set `TF_VAR_provider_secrets` or `TF_VAR_qdrant_api_key` instead. The `api_secret_key` Terraform output is gone: read `api-secret-key` from Key Vault (#937).

**Other changes you may notice**

- **AWS deployments:** apply this version's Terraform template as well as its image. The template gives the services permission to read the new database password (#942).
- **Documents processed from now on** can have some headings at a different level than before. Documents already processed don't change until they are processed again (#940).

**Migrations, settings and dependencies**

- New optional environment variable `POSTGRES_PASSWORD_SECRET_ARN`, which the AWS template sets by itself (#942). New Azure template setting `generated_secrets_version` (#937). There are no new database migrations.

## [1.7.2] - 2026-12-30

Evidence Lab 1.7.2 lets administrators choose which AI model translates, for the whole site in `config.json` and for each group in Group Settings. A brief can now show, under each reference, the passage it cites, with the same highlights as the citation's hover card, on screen and in the Word export. When the pipeline scans a document again, the document keeps its tags and other processed results, and a document whose file changed is parsed again instead of dropping out of search. The release also fixes a high-severity advisory in transformers. Read the Upgrade Notes before upgrading a site that translates with an AI model.

### Brief

- A new checkbox above a brief's References list, **Include excerpt with reference**, shows under each reference the passage it cites, with the same highlights as the citation's hover card. When one number stands for a whole document, each passage cited from that document is shown with its page. The setting is saved with the brief, and the Word export follows it: each reference is followed by its passage in a shaded box, with the highlighted parts shaded. The API now lists, for each reference, every passage its number covers (`references[].passages`) (#922).
- The Brief guide no longer says the Word export has a **Reference Excerpts** section with embedded tables and figures. The Brief's export has had a compact References list instead for some time (#922).

### Translation

- Administrators can choose which AI model translates, when the site translates with an AI model (`TRANSLATION_PROVIDER=llm`). `config.json` names it as `application.translation.model`. Without it, the default model combo's summary model translates. A group can choose another model on Group Settings > **LLMs**, in the new **Translation** list. The model is chosen once per request, so translating a long document still reads the group's choice only once (#919).
- An AI translation is recorded in the usage log against the reader who asked for it. Before, it was recorded with no reader (#919).
- On a phone, the model lists on Group Settings > **LLMs** fit inside their panel. They were at least 18rem wide and spilled past its right edge (#919).
- A translated search result shows its footnote markers as small raised numbers, as the original passage does. The translation showed them as raw text, such as `[^110]` (#921).

### Pipeline

- A document whose metadata changes keeps its processed results when the pipeline scans it again. The scan used to replace the whole database row, so the document lost its tags, its record of the parse, summarize, tag and index stages, and the fields stored with them, such as the table of contents and page count. The scan now replaces only the fields it brings. This doesn't restore what an earlier scan already removed (#923).
- A field that a document's metadata no longer has is removed from the database, from the document's search entry and from each of its passages. The old value used to stay, so a country deleted from the source still matched the search filter (#923).
- A document whose file changes is parsed again. The scan deleted its passages and set it back to `downloaded`, then saved its old status (such as `indexed`) over that. The document was never parsed again and dropped out of search (#923).

### Security

- transformers moves from 5.24.1 to 5.27.1, which fixes a high-severity advisory (GHSA-p9cj-vqc4-6qf6). Before 5.25.0, transformers' `serve` command let anyone who could reach it load any model. Evidence Lab never runs that command, but the security scan fails on the old version. transformers 5.25.0 and later need huggingface-hub 2.x, so fastembed moves from 0.9.1 to 0.10.0, its first release that allows it. Search is unchanged: BM25 and the dense models give exactly the same embeddings with fastembed 0.10.0, so documents don't need to be indexed again (#917).
- The Python dependency check (pip-audit) fails only on high and critical advisories, like npm audit, the image scans and CodeQL. It used to fail on every advisory. From 22 December 2026 a moderate one in Pillow, which has no fixed version yet, failed every pull request and every daily scan. Moderate and low advisories are still listed in the job's log and in GitHub's Dependabot alerts. An advisory whose rating can't be found still fails the check, because it could be critical. `scripts/ci/pip_audit_gate.py` runs pip-audit and looks up each advisory's rating in the OSV database (#917).
- Dependabot updates a package pinned in both `requirements.txt` and `ui/backend/requirements.txt` in one pull request that changes both files, and moves CodeQL's init and analyze actions together. Its pull requests for these used to fail CI every time and were never merged. uvicorn moves to 0.56.0, slowapi to 0.1.10 and CodeQL to 4.39.6. SQLAlchemy stays on 2.0, because fastapi-users-db-sqlalchemy 7.0.0 requires a version below 2.1 (#882).
- Dependabot's updates to the embedding server's packages can pass CI. Dependabot regenerates `docker/embedding/requirements.txt` with pip-compile, which pins PyTorch as `torch==X+cpu`; pip-audit can't look that version up on PyPI, so every such pull request failed. The list now keeps the `+cpu` version, and CI audits it as the same release without `+cpu`. torch moves to 2.16.0, transformers to 5.27.0, FastAPI to 0.166.0 and uvicorn to 0.56.0 in the embedding server (#883).

### Tests

- Two Feedback dialog tests no longer fail now and then in CI. They checked that the dialog had focus as soon as it appeared. The dialog takes focus a moment later, so the tests now wait for it (#916).
- A Fact Checker test no longer fails now and then in CI. It answered the page's first request for the check's progress before the page had sent it. The test now waits for that request (#918).

### Dependencies

- The document parser, Docling, moves from 2.158.0 to 2.159.1, with its layout and table models (docling-ibm-models) from 4.0.5 to 4.0.6. Docling 2.159.1 needs the newer models, so Dependabot's update to Docling alone could not install. Docling's own fixes in these releases are for table cell positions, nested section headings and formats Evidence Lab doesn't ingest, such as LaTeX and MediaWiki (#917).
- Dependabot updates. Embedding server: FastAPI 0.168.4, uvicorn 0.58.0, transformers 5.27.1 and huggingface-hub 2.8.0 (#909, #913, #912, #890). Web app: the Node and nginx base images, @types/node 26.6.12, @types/react 19.3.4, typescript-eslint 8.77.0, ESLint 10.17.0, jsdom 31.3.0 and Vite 8.4.5 (#897, #898, #888, #903, #901, #905, #904, #906). Python packages: qdrant-client 1.20.0 or later, boto3 1.44.23, langchain-huggingface 1.3.0, types-requests, openpyxl, selenium, webdriver-manager, soupsieve and docling (#845, #851, #849, #846, #886, #887, #889, #908, #894). MCP server's heatmap app: @modelcontextprotocol/ext-apps 2.2.0 and @fontsource/poppins 5.3.1 (#907, #877). Notebooks: openai 3.74.1 (#911). Workflows: the CodeQL actions and claude-code-action 1.0.298 (#900, #868, #902). The Node image that builds the heatmap app inside the API image (#899).

### Upgrade Notes

**Breaking changes: check these before you upgrade.**

- **Sites that set `TRANSLATION_LLM_MODEL`:** it is no longer read. Move the model to `config.json` as `"application": {"translation": {"model": "<supported_llms key>"}}` and remove the variable. While it is still set, translation requests answer 501 with a message saying so (#919).
- **Sites with `TRANSLATION_PROVIDER=llm` that named no model:** translation used the site's default model (`LLM_MODEL`, or the model in `config.json`'s `application` section). It now uses the default model combo's summary model, unless `application.translation.model` names another (#919).

**Migrations, settings and dependencies**

- New optional `config.json` key `application.translation.model`, and a **Translation** model per group in Group Settings > LLMs (#919). A brief's **Include excerpt with reference** setting is saved with the brief (#922). There are no new database migrations.

## [1.7.1] - 2026-12-17

Evidence Lab 1.7.1 makes AWS deployments tell their administrators when something goes wrong, and stops the database password change that broke sign-in on a production deployment. With `alert_emails` set, the template now emails when the site is down, failing, slow or running out of room. The database password now changes once a quarter, and the services that use it restart by themselves afterwards. New readiness pages say whether a server can reach its database and search. The release also fixes the high security findings from GitHub's code analysis, keeps sign-up and password-reset links out of the logs, and publishes the `main` image only after its tests pass. Read the Upgrade Notes before upgrading an AWS deployment.

### Security

- CodeQL, GitHub's code analysis, checks the Python code, the JavaScript and TypeScript code and the GitHub workflows on every pull request, every release and every day. A high or critical finding fails the build (#842).
- Reading footnote numbers during document processing no longer slows down sharply on text that starts with many `[^`. A crafted document could stall a pipeline worker for minutes (#842).
- zizmor checks the GitHub workflows on every pull request, release and daily scan, and any finding fails the build. To pass it, no checkout keeps the GitHub token, nothing is cached between runs, every permission is documented, and only jobs in the `ENV1` environment read secrets. Dependabot waits 7 days after a release before it proposes a version update; security updates are not delayed (#842).
- The Caddy and Mailpit images no longer carry the high advisories published on 17 December 2026 in Go 1.27.4, golang.org/x/net v0.63.0 and klauspost/compress v1.20.1. Caddy is rebuilt with Go 1.27.5, x/net v0.64.0 and compress v1.20.2, and Mailpit moves to v1.35.1, which is built with the fixed versions.
- The high and critical CodeQL findings in the code are fixed, and no query was switched off. Three findings are accepted instead, each with its reason: the lines that check a key made in Admin > API Keys against its SHA-256 fingerprint. A slow hash would stop every key already issued from working, and these keys are random enough for a fast one. Any other high finding still fails the build, and so does an accepted one whose line changes. Checking a brief's reference lines no longer slows down sharply on unusually long lines. Files are served from the data folder by a check that CodeQL can follow (#884).
- The logs keep less about the people who use Evidence Lab. With no mail server set, the API no longer writes the content of sign-up and password-reset emails to its log, because the link in them gives access to the account: it names only the address and subject. The MCP server logs whether a caller used an API key or a sign-in, not their details. An A2A request for another caller's task is written to the audit log instead of the server log. The global key (`API_SECRET_KEY`) is recorded in the audit log by name only, with no fingerprint of its value. `run_demo.py` no longer prints the last characters of a key you type. When the API refuses a file request, it logs the requested path with its line breaks escaped, so the path can't add a fake entry to the log (#884).
- CodeQL checks all the code on a pull request, not only the changed lines. From 6 to 16 December pull requests passed while the same check failed on `main` (#884).
- A merged commit's images (`main` and `sha-<commit>`) are published only after that commit's CI run on `main` has passed, so a deployment that follows `main` never receives a change that failed a test or a security scan. Before, the images were published whatever CI said, and seven merges whose CI failed were published (#884).

### Heatmapper

- A data source can set the Heatmapper's menus and opening view in `config.json`: which fields are in the Rows and Columns menus and in what order, the rows and columns it opens on, and how many of the latest years it starts with. The filter panels keep their own order. A field listed for columns appears even when it has more than 20 values (#861).
- **Clear filters** in the Heatmapper now also takes the filters out of the page address. Before, reloading the page brought them back (#861).

### AWS deployment

- With `alert_emails` set, the template now emails when the site or the MCP server is down, when a service stops or crashes, when the site answers with errors or slowly, when the database refuses connections, when Bedrock calls fail, when a deployment or backup fails, when a certificate is about to expire, and when a service, the database, Redis or the Qdrant server runs short of processor, memory or disk. Before, only Bedrock use and the database's memory and connections were watched, so a site nobody could sign in to sent no email. Each level is a setting, and `health_alerts = false` turns the new alerts off (#863).
- RDS changes the database password on the first Saturday of each quarter instead of every 7 days (`db_credentials_rotation_schedule`), and the `api` and `mcp` services restart by themselves after each change, with an email to `alert_emails` if that fails. The containers receive the password when they start, so each change used to refuse every new database connection until someone restarted them; on a production deployment that broke sign-in for two days. Setting the schedule doesn't change the password (#862).
- `restore-data.sh restore` and `load-dump` drop the database they replace once the new one is in. They used to keep it, renamed `evidencelab_before_<time>`, which took space on the database server and was never used again. Back the deployment up first if you may need the old data (#857).

### Monitoring and sign-in

- `/api/health/ready` and `/mcp/health/ready` say whether a server can open a database connection and reach search: HTTP 200 when it can, 503 when it can't. They need no key or sign-in. `/api/health` and `/mcp/health` still only say that the server is running (#863, #864).
- When a Google or Microsoft sign-in fails because the site itself failed, for example because the database refused the connection, the answer is now a server error that says so. Before, it said that the account already existed (#863).

### Upgrade Notes

- **AWS deployments with `alert_emails`:** the next deploy adds about 25 alarms. Outside us-east-1, each address must confirm a second email from AWS, for the alarms on the site's address. The Qdrant server stops and starts once, so search is unavailable for a few minutes. See "Upgrading to the release with alerts on the whole site" in the cloud deployment guide.
- **AWS deployments:** the database password now changes on the first Saturday of January, April, July and October, between 01:00 and 02:00 UTC, and the `api` and `mcp` services restart automatically after each change. Set `db_credentials_rotation_schedule` for another time. Applying the update sets the schedule only, without changing the password.
- **AWS deployments:** a restore or load no longer keeps the database it replaces. Databases named `evidencelab_before_<time>` that earlier restores left behind stay until you drop them.
- **Repository maintainers:** move the repository secrets the CI jobs read (`API_SECRET_KEY`, `AUTH_SECRET_KEY`, `KEY_ENCRYPTION_KEY`, `POSTGRES_PASSWORD`, `AZURE_FOUNDRY_KEY`, `HUGGINGFACE_API_KEY`, `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`) into the `ENV1` environment, then delete the repository-level copies. Until then the jobs still read them, but any job can.
- **Sites with no mail server (`SMTP_HOST` empty):** sign-up and password-reset emails are no longer written to the API's log, so their links can't be read there. To receive them during development, use Mailpit (see Testing Emails with Mailpit in the user administration guide). Links already in older logs stop working when they expire.
- **Deployments that follow the `main` image:** a merge now reaches the image once its CI run on `main` has passed, about 15 minutes after the merge, and a merge whose CI fails is not published at all.

## [1.7.0] - 2026-12-06

Evidence Lab 1.7.0 is mostly about security. Every service it runs is now built from this repository, pinned to an exact version and scanned every day, and every security check must pass before a change can merge or a release can be published. A group's Dataset Access now applies to every API route and every MCP and A2A tool, a sign-in lasts at most 12 hours, and the database keeps only a fingerprint of each API key. Briefs keep their own search settings and follow their writing rules more closely. Document processing uses a much newer version of the Docling parser and keeps footnotes and tables in the right passages. The web app runs on React 19, built with Vite. Read the Upgrade Notes before you upgrade: several changes need a setting, a command or a decision from people already running Evidence Lab.

### Brief

- A brief keeps its own search filters and search settings. Its outline and every section's research use them, so the same brief no longer researches with whatever the Search page held at the time (#758). Regenerate All lets you change them for the whole brief in one step (#768), and Year Published takes several years, as on the Search page (#772).
- The Brief writer, its revision tools and the evaluator follow the author's document and section instructions, chosen voice and word target (#742). A section with its own research guidance answers its own question even when it has sub-headings (#739).
- Group Settings → Brief lists the 22 rules the Brief writer follows, each with an on/off switch (#755).
- A brief's voice & tone profiles go with it when it is shared or copied. A section is never written without the profile it names (#762).
- Administrators can see and copy every user's templates and voice & tone profiles in Brief Central (#767). Saved Briefs can be searched by title (#740).
- Clicking a red citation number opens its quoted claims and the section's source results, which can be searched (#744).
- When a section finishes with no text, the page and the API log say which step produced nothing (#766). After a section fails, its Ask AI menu offers AI Generate to try again (#747).
- A Brief citation check or a test experiment that is still running is no longer marked failed when the API starts another copy of itself, as cloud deployments do under load. A check counts as stopped only after 15 minutes without progress. Reference-list lines written into a section are no longer judged as claims: the check counts them under Reference lines skipped. Download Excel works for a check that stopped early (#610).
- The Brief toolbar stays on one row as the window narrows, with Ask AI, Fact Checker and More Actions always visible (#738, #746).
- Factual claims that cite only unmatched numbers are marked Unsupported. Brief judges retry a technical failure once (#745). Judges can finish long answers, and a section is reported as failed, not as an error, when a check clearly failed (#759).

### Search and Assistant

- Each model in `config.json` can have its own Assistant planning prompt, `planning_instructions` in its `supported_llms` entry. A deployment can then keep a prompt tuned for one model in its config instead of in a group's settings in the database. A group's Planning prompt still takes precedence, and the built-in prompt applies when neither is set. Group Settings → Assistant shows the model's prompt as the default (#831).
- The AI summary on the Search page no longer cites results that don't exist. It now removes the report's own paragraph numbers, footnote markers and bibliography numbers from the passages it sends to the model, as the Assistant already does, because some models cited those numbers as result numbers. The page, the References list and exports still show the report's own text (#696).
- A translation that fails now says so. Before, when the translation service refused a request, the API sent back the original English as if it were the translation, so a reader who asked for French got English without being told. Now the API answers 502 with "Translation failed. Please try again.", and search results, the AI summary and Heatmapper results show that message and keep the original text. (#813)
- The language picker on each search result and on the AI summary is at least 24 px tall, so it is easier to tap on a phone (it was 20 to 21 px) (#808).
- The AI summary's reference list is readable on every screen. Citation numbers are at least 12 px (they came to 11.7 px), and a reference such as "9 p.28" no longer splits across two lines, where it lay under the next reference and couldn't be clicked (#802).
- Administrators can choose the search embedding model per group in Group Settings → LLMs (#743). Cohere's Embed v4 and v3 models were added for Amazon Bedrock, with a way to add a model's vectors to an existing index in place (#741).
- Search results are much smaller. Each result no longer repeats the whole document record, and the Heatmap asks for results without tables, images or page positions, which its cells never show. In one test, a Heatmap cell of 791 results fell from 129 MB to 5 MB, so Heatmap cells on Cloud Run stay under its 32 MiB response limit, where they had failed with errors. The number of results a Heatmap cell asks for is now the `config.json` setting `application.search.heatmap_cell_limit` (#614).
- The Search AI Summary prompt can be edited and reset inline in Group Settings (#736).
- The Assistant's citation check must return a verdict for every sentence it reviews, or the batch is asked again (#735, #737).
- A model chosen in a named group takes precedence over the Default group's choice. A group with no citation checker set uses its evaluation judge (#735).
- Summary citations open the right passage when the reranker gives a passage a negative score (#723).
- Models that refuse a forced tool call, such as Sonnet 5.5 and Opus 5.5, work for the Assistant and the Brief writer (#765). The Assistant and Brief work again with the Hugging Face combo's model, whose provider had refused the reply format (#770).
- Gemini 3.1 Flash-Lite, Gemini 4 Argon, and Haiku 4.5, Haiku 5.5 and Opus 5.5 fast on Microsoft Foundry were added to the stock `config.json` (#756).
- Filter values that contain a comma, such as "SDG16 - Peace, Justice and Strong Institutions" or "Congo, Dem. Rep.", now filter correctly in Search, the Heatmapper and the Documents tab. Before, the value was cut in two at the comma and matched nothing, so their Heatmapper rows and columns were all zeros. When several values are sent in one filter string, a comma inside a value is written `\,` and a backslash `\\` (#677).

### Document processing

- Numbered list items show their number once in passages, not twice as in "1.1. 1.1. Training modules" (#786). Reprocess a document to apply this.
- Every footnote stays in a passage, so search can find it. Before, a footnote whose reference number wasn't recognised, for example one joined to the word before it, ended up in no passage: 17 of 140 in one report. Word passages also keep their own paragraphs instead of being replaced by their tables (#785).
- The minimum passage size set in `config.json` (`min_substantive_size`) now applies. Before, it was read but never used, so passages under 100 characters were always dropped. The stock setting is 50, so short passages such as contact details, addresses and one-line notes reach search when a document is next processed (#799).
- A page's last footnotes reach search even when they end up in a short passage of their own. Before, a passage under 100 characters was dropped before its footnotes were copied into the passage that cites them, so they reached no passage: footnotes 105 and 106 of one synthesis report. A longer passage made only of footnotes had the opposite problem: once its footnotes were copied, it stayed in search as a second copy (#798).
- A table is added to a passage only when the passage holds enough of the table's own wording. Before, sharing a year such as "2021" was enough: one table was copied into 69 of a report's 219 passages, crowding search results, and in Word files the table replaced the passage's own text (#783).
- The document parser, Docling, is upgraded from 2.58 to 2.156. It keeps as much of each document's text as before, or more, and writes words whole that the old version split. Word footnotes and endnotes now reach search: each goes straight after the paragraph that cites it, numbered as Word numbers it. A Word file's contents list comes from its heading styles, so annex items no longer appear as headings (#784).

### Sign-in and access

- Each group's Dataset Access is applied to every API route and every MCP and A2A tool. Before, it only limited the dataset menu, the Research Assistant and the Brief outline (#761).
- The allowed email domains also apply to Google and Microsoft sign-in, not only to password registration (#775).
- A sign-in lasts at most 12 hours, however often it is refreshed. Switching an account off ends its sessions at once. A profile change can no longer change the email address or password (#779).
- Coming back after the inactivity timeout leads to a normal sign-in, not an error page, and one sign-out signs out every tab (#749).
- An API key made in Admin → API Keys is shown once, right after Generate. The database keeps only a fingerprint of the key (a SHA-256 hash), so nobody can read it back later. A signed-in browser's changes (POST, PUT, PATCH, DELETE) always need the CSRF token, which stops other websites from making changes in the user's name. An AI summary or Assistant answer that fails part-way shows a fixed message, and the cause goes to the server log (#782).

### Reliability and admin

- The Docs sidebar opens the folder holding the open article as soon as it appears. Before, the folder showed closed for a moment and then opened (#812).
- Group Settings now waits for a group's saved settings before showing its form. Before, the form showed the site defaults for a moment and then replaced them, so a change made in that moment was lost. Tests caught this when moving to React 19, which loads the saved settings a little later (#812).
- Brief check pages no longer overload the API and database. One open page had taken a deployment down twice (#751). No page asks the API for updates on a fixed timer any more (#752).
- Highlighting no longer adds a row to the Activity tab for every passage. Its cost is still counted in LLM Usage and the daily AI limit (#754).
- The audit log records what administrators do: switching accounts on or off, making someone an administrator, deleting accounts, creating, editing and deleting groups, changing a group's members or Dataset Access, editing or reprocessing documents, and downloading the Activity, Ratings, LLM Usage and Brief check Excel files. Each entry names the administrator, the address the request came from and what changed (#781). The User Administration guide lists every entry under "What the audit log records about administrators".
- Making or deleting an API key in Admin → API Keys is audited with the address the request came from, like the other administrator actions. Before, these two entries named the administrator but not the address (#800).
- A data source can be named in API requests by the name people see (its key in `config.json`) as well as by its `data_subdir`. Both now reach the same documents; before, the display name failed with "Internal server error". A data source that doesn't exist now gets a 400 error that names it, not a 500 "Internal server error" (#796).
- A new script, `scripts/fixes/fix_multivalue_array_literals.py`, repairs fields with several values that were stored as `{"Food systems",Gender}` by documents processed before 17 March 2026. Those values showed up combined in the filter list, and filtering on one of them missed the document. The script rewrites them as `Food systems; Gender` in the database and the search index. It only reports what it would change unless you add `--apply` (#667).
- Reprocessing a document keeps its passages searchable until the new ones are written. Before, they were deleted the moment Reprocess was clicked, so a document whose job never ran, for example on a deployment without a pipeline worker, was left with nothing to search. If the processing queue can't be reached, the document keeps its status and the page says so (#797).
- The estimated energy, emissions and water of AI calls on the LLM Usage tab are worked out with EcoLogits 0.12.0, through its `text_impacts` function. The function used before is deprecated in EcoLogits 0.12. EcoLogits also updated its figures for how fast five models write: Haiku 4.5, Sonnet 4.6, Sonnet 5.5, GPT-4.1 mini and Gemini 3.8 Flash. For a call that writes 1,000 output tokens, with EcoLogits' default electricity zone, their estimates change by less than 3%. Amazon Nova's ranges, which rest on some of those models, move with them. Estimates for Gemini 2.5 Flash, Gemini 2.5 Pro and the Llama models are unchanged (#810).

### AWS deployment

- Redis requires a password, Qdrant's key is kept in Secrets Manager, each kind of container has its own firewall group, and the web image registry never overwrites a tag (#780).
- The template refuses database sizes under 2 GB, closes dead database connections, and can email when the database runs low on memory (#750).
- New optional settings, all off by default: a daily hard stop on Bedrock spending per caller (#777), protection against deletion (#776), security logs for the load balancer, CloudFront, WAF, the network and Postgres (#778), Terraform state in S3 (#774), and a domain whose DNS is outside Route 53 (#787).
- Qdrant and the embedding service run Evidence Lab's own images at the version in `evidencelab_version`. The Qdrant instance installs Amazon Linux's security updates when it starts and every night at 03:00 UTC; before, it installed none (#832).

### Azure deployment

- The Azure template is hardened like the AWS one. App secrets are kept in Key Vault, the AI models are reachable only from inside the network, Postgres and the apps have firewall rules, the web site can be limited to listed addresses (`allowed_ip_ranges`), and Qdrant's key is read from Key Vault, not written on the machine. Key Vault, the AI models, Postgres and the file share send security logs to Log Analytics.
- New optional spending limits, off by default. A monthly budget (`monthly_budget_usd`) emails at 50% and 80% and stops everything at 100%. A daily limit on AI model spending (`ai_daily_limit_usd`) switches off the AI models' key when the day's use reaches it. The limit job runs in a small Python image (`ai_limit_image`). `scripts/stop.sh` and `scripts/start.sh` stop and start the deployment by hand.
- The Azure template gives `gpt-4.1-mini` capacity 1,000 (1 million tokens a minute), up from 100. One Brief needed 147,000 tokens a minute, and its sections failed with "too many requests". Deployments that set `model_deployments` themselves should raise it too, and check they have the quota.
- Microsoft sign-in on Azure is set up by Terraform. With `microsoft_sign_in`, the template registers the site in Microsoft Entra ID, keeps the client secret in Key Vault and replaces it every `microsoft_sign_in_secret_days`. The deploying account must be allowed to register apps.
- Google and Microsoft sign-in send visitors back to the Azure site. The template now sets `OAUTH_CALLBACK_BASE_URL` to the site's `/api`; before, sign-in sent them to `localhost`.
- `scripts/load-data.sh` moves an existing Postgres dump, Qdrant snapshots and documents folder into a deployment. Optional settings: protection against deletion (`deletion_protection`), leaving out the embedding server (`embedding_enabled`), and the Qdrant image and disk type. Newer Qdrant machine sizes need `qdrant_disk_controller_type = "NVMe"`.
- The Azure template takes a branding folder as a setting (`customize_assets_dir`), like the AWS one, so every web app build uses it. Before, a build without the `CUSTOMIZE_ASSETS` environment variable went back to the stock look.
- The Postgres restore replaces tables the site has already created, and runs as one transaction, so a failed restore leaves the database as it was. It needs free space for about twice the size of the tables. The Qdrant restore deletes an empty collection the site has already created, and leaves one that holds points alone.
- A new email alert warns before the database fills up (`db_alert_storage_percent`, 80% by default, 0 turns it off). Azure makes the database read-only at 95% full.
- Daily backups of the Qdrant machine and the file share, kept 35 days (`backups_enabled`, on by default; `backup_retention_days`). Postgres keeps its own point-in-time restore. With `deletion_protection` the backups can't be deleted before they expire. `teardown.sh` removes the lock Azure Backup puts on the storage account, so a teardown still works. With backups on, deleted file shares are kept 14 days, as Azure Backup sets, so a deploy no longer sets it back to 7.
- Email alerts when the site stops working (`health_alerts`, on by default): a health-check job asks the api, mcp, ui and Qdrant every 5 minutes, and Azure Monitor watches Postgres, the Qdrant machine, app restarts, server errors and failed backups.
- Every model names its content filter (`model_content_filter`, Azure's default `Microsoft.DefaultV2`), so a plan shows it and a change to it is visible.
- An Azure site can sleep when nobody uses it and wake when someone opens it (`sleep_after_idle_minutes`, off by default). A small stock nginx "door" takes the site's address and passes visitors on to it. When the site is asleep, the door shows a page saying it is starting, which reloads by itself until the site is ready. Asleep, only storage, the network and backups are billed. A visit never undoes the budget's stop or the daily AI limit, and the health alerts stay quiet while the site sleeps.
- An optional web application firewall (`waf_enabled`, off by default): Azure Front Door Standard in front of the site. Its rules block, each with its own setting: addresses outside the allow list, chosen countries, request methods the app doesn't use, paths scanners try (`/.env`, `/wp-admin`, `.php`), long query strings and headers, too many sign-in requests from one address (20 a minute), and too many requests overall (1,000 a minute). Addresses are the ones Front Door sees, not `X-Forwarded-For`. nginx refuses requests that did not come through Front Door, and still sees each visitor's own address. The ui takes `ORIGIN_SECRET`, and `NGINX_REAL_IP_FROM` accepts a comma-separated list.

### Development and CI

- Publish images waits for a release candidate's tests again. GitHub runs the waiting step with `bash -e`, so the first "still running" answer ended it as a failure, and `v1.7.0-rc.1` was refused while its tests were still running. A test now runs the step's own script the way GitHub does (#840).
- SECURITY.md says what happens when a new advisory is published (who is told, what stops passing, and that a running server is updated only by a new deploy) and lists what the scans don't cover. `docker/README.qdrant.md` and `docker/README.embedding.md` are the Docker Hub overviews of the two service images (#836).
- Dependabot's auto-merge works again. GitHub began blocking `pull_request_target` on public repositories by default, and from 3 December every run failed to start. The workflow now runs on `pull_request`, as GitHub's Dependabot guide shows, and acts only on Dependabot's own pull requests. A guard test fails if any workflow uses `pull_request_target` again (#833).
- CI also runs the security scans on `main` on a schedule, every day at 05:00 UTC, so new advisories show up even when nothing merges (#661, #830).
- The web image installs Alpine's fixed openssl and BusyBox packages before its base image has them (#769, #773). Demo E2E's Azure job is reliable again (#771).
- The README has a walkthrough and a feature gallery (#732, #748, #753).
- Dependencies: mcp 1.30 (#698), setproctitle 1.3.8 (#699), docling-ibm-models 3.15.0 (#700), langchain-openai 1.8.5 (#701), qdrant-client 1.18 (#741), @typescript-eslint/parser 8.74.0 (#763), @types/node 25.9.12 (#764), ecologits 0.12 (#790), python-dotenv 1.2.4 (#791), langchain-aws 1.10 (#794), numpy 2.5.5 (#697), openai 3.62.2 for the notebooks (#807), the actions setup-node 7.2.0 (#803) and code-action 1.0.292 (#804), taken together in #811. This week's updates, in one change: FastAPI 0.165, the OpenTelemetry packages 1.45.3 (they move together), psycopg2-binary 2.9.13, Playwright 1.65.3, mypy-extensions 1.2.0, types-openpyxl, pandas 3.1.2 for the notebooks, and minimum versions of jinja2 3.1.6, cryptography 41.0.7, aiohttp 3.14.5 and pydantic-settings 2.16.3 for the API; @modelcontextprotocol/ext-apps 2.0.4 and esbuild 0.28.2 for the Heatmapper app (#815–#827).
- CI fails a pull request when the Python dependency scan (pip-audit), the Dockerfile check (Hadolint) or the API image scan (Trivy) finds a problem. Every current finding is fixed, and the base images are pinned to exact versions (#784).
- The web app builds with Vite and runs its tests with Vitest, replacing Create React App, which is no longer maintained. Every web app package is up to date, its npm audit finds nothing at any severity, and CI now fails a pull request on a high or critical web app advisory. The web image builds on Node 22. CI also lints the web app and checks that the production build has no inline script, source map, inline font or `eval`, which the pages' Content-Security-Policy would block. The charts load only the chart types the app draws, which halves the page's JavaScript. On AWS, CloudFront caches and compresses the web app's built files under their new `/assets/` folder (it looked for `/static/`, where Create React App put them) (#802).
- The web app runs on React 19 (React and React DOM 19.3.1), up from React 18 (#812).
- The translation integration tests fail the build again. They had been allowed to fail because Google's free translate page refuses GitHub's test servers, and they failed on every run. CI now translates with the project's Azure Foundry model (`TRANSLATION_PROVIDER=llm`, `TRANSLATION_LLM_MODEL=gpt-4.1-mini`). (#813)
- Evidence Lab runs on Python 3.12, up from 3.11. The image, CI and the pre-commit hooks all use it (#808).
- The load test `scripts/performance/test_user_concurrent.py` has no built-in accounts or password. Name the test accounts with `--users` and the data source with `--data-source`, and set their shared password in the environment variable `EVIDENCELAB_TEST_PASSWORD` (#788). Use accounts made for testing, never real people's.
- The Bandit security scan in CI now fails a pull request on any medium or high finding in `pipeline/`, `ui/backend/`, `mcp_server/`, `a2a_server/` and `scripts/`, with every check on. Pre-commit scans every Python file the same way, tests included. Every finding is fixed in the code, with no skipped checks or `# nosec` comments. SQL is built with psycopg2's `sql` module or SQLAlchemy, web calls use `requests` (the demo script uses Python's own `http.client`), and the backup scripts no longer run commands through a shell. (#814)
- Every CI check is now required before a pull request can merge into `main` or a release branch, and none of them only reports. The dependency audits and Dependabot now cover every dependency file, including the Heatmapper app and the notebooks. Dependabot security updates are on, so a new advisory gets a fix pull request. (#814)
- Pull requests and merges to `main` run only the quick checks, in about ten minutes. The big tests now run for a release and block it: the integration tests, the full image scans, the SBOM and Demo E2E. Tagging `vX.Y.Z-rc.N` (or pushing to a `release-X.Y` branch) starts them, and the candidate's name is added to the image only once they pass. A pull request scans the API image only when it changes what goes into it. Before, every pull request waited about 30 minutes for the integration tests, and Demo E2E ran after every merge but blocked nothing. (#814)
- CI's Gitleaks secret scan runs Gitleaks' default rules. Until now its settings file held only an exception list, so the step ran with no rules and could never find a secret. Known non-secrets are recorded one finding at a time in `.gitleaksignore`. (#814)
- The weekly full-history secret scan passes again. It had found one real key committed in early 2026; that key has been revoked and is recorded as a known finding. (#828)
- When the daily security scan of `main` fails, CI opens an issue assigned to the repository's owner, and the next passing scan closes it. Before, the only sign was an email. (#814)
- The security scan of `main` runs every day at 05:00 UTC instead of every Monday, so a new advisory against unchanged code is found within a day. (#830)
- The Python image no longer installs Tesseract or git. Nothing used them: Docling's OCR picks ocrmac, RapidOCR or EasyOCR. That removed 18 high-severity image-scan findings Debian has not fixed yet. (#814)
- Every service Evidence Lab runs is now built from the repository, pinned and scanned every day. Caddy, Postgres, Qdrant and the embedding server had run from upstream images that no scan covered, pulled by names that move, with dozens of critical and high advisories that had fixes. Each now runs Evidence Lab's own build from `docker/<name>/`: the official image pinned to an exact build, with its security updates installed, and Caddy and `gosu` rebuilt with a current Go. Redis and Mailpit, used only in development, are built the same way. CI's new `service-images` job checks and scans all six. Publish images publishes `evidencelab-qdrant` and `evidencelab-embedding` with the same tags as `evidencelab`, and Dependabot updates them all. The web image's nginx base is pinned too. (#832)
- The Mailpit image's build check no longer asks GitHub for Mailpit's latest version. GitHub's rate limit refused it on 6 December, which failed the first daily scan of the six service images (#838).
- The embedding server is Evidence Lab's own small server in place of Infinity, which can't run on the library versions that fix its advisories. It answers the same requests with the same vectors and takes the same settings, so deployments run it unchanged. (#832)
- The production compose file runs Qdrant in Docker, so it is scanned and updated like everything else. Postgres and the embedding server listen only on the server's own address. Qdrant's web dashboard is removed. `docker-compose.prod.override.yml` and the Caddyfile's unused `/db/` route are removed. (#832)
- The UI layout test names the control a too-small button is too close to, with its size and the distance between them. Before, a failure said only "too close to others" (#841).

### Upgrade Notes

**Breaking changes: check these before you upgrade.**

- **If you keep your own `config.json`, add `application.search.heatmap_cell_limit` before you build the web app.** Without it the web app's build stops with a type error that names `heatmap_cell_limit`. Set it to `1000`, the stock value and the old default, and keep it at or below `SEARCH_MAX_LIMIT`. The build setting `REACT_APP_HEATMAP_LIMIT` is no longer read, so remove it from `.env` (#614).
- **API clients that read a search result's `metadata`:** it no longer includes `sys_data`, `sys_toc`, `toc`, `sys_taxonomies`, `src_doc_raw_metadata`, `sys_full_summary` or `sys_toc_classified`. The source document's fields are still there as `src_*` fields, and the summary and links as the result's own fields. `/search` also takes `lean=true`, which leaves out tables, images and page positions. The MCP search tool is unchanged (#614).
- **Everyone signs in once more.** Sessions issued before this release don't record when the person signed in, so they are refused. Sign-ins now last at most 12 hours. Set `AUTH_SESSION_MAX_AGE` (in seconds, `0` for no limit) to change it (#779).
- **Signed-in users only reach the datasets their groups have.** A signed-in user asking for any other dataset gets a 403, in the API, MCP and A2A. Before upgrading, check in Admin → Groups → Dataset Access that each group lists every dataset its members use. Visitors who aren't signed in, requests made with an API key alone, and superusers are not affected (#761).
- **`AUTH_ALLOWED_EMAIL_DOMAINS` now applies to Google and Microsoft sign-in.** People whose email address is outside the listed domains can no longer sign in that way, including people who already have an account (#775).
- **`FIRST_SUPERUSER_EMAIL` only promotes an account whose email address is verified,** and no longer marks it verified itself (#779).
- **API clients:** `PATCH /users/me` refuses a request that includes an email address or a password, with a 422. The web app only sends names, so it isn't affected (#779).
- **Running the pipeline on your own machine needs Python 3.12.** `scripts/pipeline/run_pipeline_host.sh` stops if its environment at `~/.venvs/evidencelab-ai` was made with an older Python. Delete that folder and run the script again to rebuild it. The pre-commit hooks also need `python3.12` (#808).
- **AWS:** a `db_instance_class` with less than 2 GB of memory (the micro and nano classes) is refused at plan. Choose `db.t4g.small` or larger before upgrading. Resizing takes the database offline for a while (#750).
- **AWS:** the first deploy stops and starts the Qdrant instance once, so search is down for a few minutes. It also replaces the ui and embedding tasks, so the site can fail for a minute or two. Afterwards, run the one command that makes the Redis password required. Use `deploy.sh` for this upgrade, not `terraform apply` alone. The steps are under Upgrading in the cloud deployment guide, `docs/admin/cloud-deployment.md` (#780).
- **AWS:** after the first deploy, restart the database once, so it uses its new parameter group. The command is under Database size, settings and alerts in `docs/admin/cloud-deployment.md` (#750).
- **AWS:** the template now declares the variables `bedrock_daily_stop`, `deletion_protection`, `security_logs`, `security_log_retention_days`, `domain_certificate_validated`, `db_idle_in_transaction_timeout_minutes`, `db_alarm_free_memory_mb`, `db_alarm_swap_mb` and `db_alarm_connections`. If your deployment adds its own `.tf` files to `deploy/aws` that declare a variable or resource with one of these names, the plan stops with a duplicate declaration. Remove your copy and set the template's variable in your `.tfvars` instead (#750, #776, #777, #778, #787).
- **Azure:** the first deploy replaces the Qdrant machine, because it now uses Trusted Launch (secure boot) and reads its key from Key Vault. The search index on it is lost. Snapshot each Qdrant collection before upgrading, set `qdrant_image = "qdrant/qdrant:v1.18.3"` (the version the snapshots come from), restore them with `scripts/load-data.sh restore-qdrant`, then remove the setting and deploy again to move to Evidence Lab's Qdrant build. The deploy also moves the apps' secrets into Key Vault and switches off public access to the AI models, so anything outside the deployment that used the models' key stops working. The steps are under Upgrading in the Azure section of `docs/admin/cloud-deployment.md`.
- **Azure:** the template now gives `gpt-4.1-mini` capacity 1,000 (1 million tokens a minute), up from 100, so a Brief doesn't fail with "too many requests". The deploy needs 1,000 free units of Global Standard `gpt-4.1-mini` quota in your region, or it stops with a quota error. Check with `az cognitiveservices usage list --location <region>`. To keep less, set `model_deployments` in `terraform.tfvars` with a lower `capacity`.
- **Azure:** the next deploy adds daily backups (about $15 a month plus storage) and health alerts, both on by default; set `backups_enabled = false` or `health_alerts = false` to leave them out. It registers `Microsoft.AlertsManagement` and `Microsoft.Cdn` with the subscription. The setting `ai_limit_image` is renamed `job_image`: rename it in `terraform.tfvars` if you set it.
- **If you build the web image yourself:** it now takes the API key as a build secret, not a build argument, so the key no longer stays in the image's history. A build that still passes `--build-arg REACT_APP_API_KEY` gets a page with no key, and its requests are refused with a 401. Pass `--secret id=react_app_api_key,env=REACT_APP_API_KEY` with `REACT_APP_API_KEY` set in the environment. `docker-compose.prod.yml`, `docker-compose.hub.yml` and the three cloud `build-ui-image.sh` scripts already do this. Deployments where sign-in is required build without a key and aren't affected (#784).
- **Admin-made API keys can't be read back.** Migration `0051_drop_stored_api_key_values` deletes the stored copies of these keys and keeps only their fingerprints. The keys keep working. Before you upgrade, make sure everyone who uses a key has its value, because Admin → API Keys can't show it afterwards. This can't be undone (#782).
- **API clients:** `GET /api-keys/legacy`, which showed administrators the server's `API_SECRET_KEY`, is removed. A program that signs in with the session cookie, not an API key, must send the `evidencelab_csrf` cookie and a matching `X-CSRF-Token` header with every POST, PUT, PATCH and DELETE; before, it could leave both out. `/docsearch` refuses a `limit` below 1 or above `DOCSEARCH_MAX_RESULTS` (50,000 by default) with a 422 (#782).
- **MCP and A2A agents:** a filter given as one string is now one value, even if it contains commas. Before, `"Kenya,Uganda"` meant two countries. To filter on several values, give a list, such as `["Kenya", "Uganda"]` (#677).
- **API clients:** in a filter string with several values, `\,` is now a comma inside a value and `\\` a backslash. A client that sends a backslash inside a value must write it twice. Values without a comma or backslash are read as before (#677).
- **If your `config.json` uses the `ecologits` setting,** check that the model it names is still in EcoLogits' list. EcoLogits 0.12.0 removed 46 older models: 40 from OpenAI, among them GPT-3.5 Turbo, GPT-4, GPT-4 Turbo, GPT-4.1 nano, o1, o3-mini and o4-mini, and 6 from Mistral. A setting that names a removed model stops the API at start-up, with a message that names the model. Choose another model for it before you upgrade. The stock `config.json` doesn't use this setting, and no model in Evidence Lab's built-in table was removed (#810).
- **Each data source's `pipeline.chunk` in `config.json` needs `tokenizer_revision`:** the commit hash of the `tokenizer` model on Hugging Face. The pipeline downloads that exact version, and stops with a message naming the setting if it is missing. For `intfloat/multilingual-e5-large`, which the stock `config.json` uses, set `tokenizer_revision` to `3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3` (#814).
- **Qdrant moves to 1.19.2, and can't skip a minor version.** Qdrant opens data written by the minor version before it, and no older. A Qdrant on 1.17 or older must be moved to 1.18 first. A development stack that pulled `qdrant/qdrant:latest` and is already on 1.20 can't go back: delete its Qdrant data and index again, or keep running 1.20 with your own `qdrant_image` (#832).
- **Docker Compose:** `docker compose up -d --build` now builds Caddy, Postgres, Qdrant and the embedding server from `docker/` instead of pulling them. Their data folders and volumes are unchanged. If your own compose override file defines a `qdrant` service, remove it: the production compose file has one now. The first build of the embedding server downloads about 1 GB. Its output is now only in `docker logs embedding-server`, no longer copied to `logs/embedding_server.log` (#832).
- **Production compose, single server:** Qdrant now runs in Docker, reading the same `${DB_DATA_MOUNT}/qdrant` folder. Stop and disable a Qdrant you run on the host before `up`, for example with `sudo systemctl disable --now qdrant`. `QDRANT_API_KEY` must be set in `.env`, as the API already needed it: Compose stops with a message if it is missing, and the container uses it as Qdrant's own key. The container runs as root, so files it writes there belong to root. Postgres and the embedding server are published on `127.0.0.1` only. The Qdrant container may use up to 20 GiB of memory; set `QDRANT_MEMORY_LIMIT` in `.env` to change that (#832).
- **AWS:** the first deploy stops and starts the Qdrant instance once, moving it from Qdrant 1.18.3 to 1.19.2 with its index kept, and replaces the embedding task. From then on the instance installs security updates every night at 03:00 UTC; a night when Docker is updated restarts Qdrant for about a minute. If `evidencelab_version` uses a moving name such as `main@sha256:...`, Qdrant runs what `main` was when the instance last started: pin `sha-<commit>@sha256:...` to fix it (#832).
- **Azure and Google Cloud:** the deploy no longer changes the Qdrant machine, because a new start-up script would replace it and delete its index. An existing machine keeps `qdrant/qdrant:v1.18.3` until you move it by hand, as described under Upgrading in `docs/admin/cloud-deployment.md` (#832).
- **If you set `embedding_image` or run Infinity yourself,** nothing changes: the setting still replaces the default. Leave it unset to run Evidence Lab's embedding server (#832).
- **If you start the MCP server yourself, set `MCP_HOST`.** It no longer listens on every network address by default, and stops at start-up if `MCP_HOST` is not set. The Docker Compose files and the AWS, Azure and Google Cloud templates set it to `0.0.0.0`. Use `127.0.0.1` to listen on your own machine only (#814).

**Other changes you may notice**

- Heatmap cell results show no images or tables, and have no Summary or Table of Contents link. A search result's Document Metadata window no longer lists each source field twice (#614).
- The `config.json` setting `application.brief.introductions.heading_retries` is no longer used. A `config.json` that still sets it works, and the value is ignored (#742).
- For maintainers: a release candidate now takes about 40 minutes to appear on Docker Hub after you push its tag, because the tag's run waits for the release tests. The release tag itself checks that the candidate's tests passed and doesn't run them again. (#814)
- **Translation failures are shown, not hidden.** With the stock `TRANSLATION_PROVIDER=google`, Google can refuse requests, and users now see "Translation failed. Please try again." where they used to get the untranslated text. If that happens often, set `TRANSLATION_PROVIDER` to `llm` or `libretranslate` (see `docs/admin/third-party-services.md`). (#813)
- A member of several groups now gets a named group's model choice before the Default group's (#735).
- The Activity tab no longer lists highlight calls, and its Type filter no longer offers "highlight". LLM Usage still counts their cost (#754).
- `deploy/*/backend.tf` is ignored by git, because it names a private state bucket (#774).
- The AWS `build-ui-image.sh` pushes each web image under its own tag and records it in the SSM parameter `/<name>/ui-image-tag`, which the ui service follows (#780).
- Footnotes and Word paragraphs lost by earlier processing come back only when a document is reprocessed (#785).
- Documents processed before this release keep their current passages. Reprocess a document to apply the chunking fixes, which matters most for Word files and reports with tables (#783).
- Documents parsed by the new Docling differ slightly from before. Words the old parser split are whole, Word list numbers continue as Word shows them, table headers name each column in full, contents lists nest more accurately, and in one test report the labels inside two figures (52 words) were no longer in the text. Documents already processed don't change until they are reprocessed (#784).
- The web page is rebuilt from scratch on every image build, so that a changed key always reaches it. The dependency install is still cached (#784). `Dockerfile.base` and `ui/backend/Dockerfile`, which nothing built, are removed.
- The production web build has no source maps, so the browser's developer tools show the built JavaScript, not the original source files (#782).
- **Developing the web app:** it needs Node 22, as CI and the images use. Run the tests with `npm test`, not `npm test -- --watchAll=false`; `npx vitest` watches for changes. `npm start` runs Vite's development server on port 3000, as before, and `index.html` has moved from `public/` to `ui/frontend/`. Run `npm ci` again after pulling this change (#802).
- Footprint estimates for AI calls made after the upgrade differ slightly from earlier ones for five models and for Amazon Nova. For a call that writes 1,000 output tokens, the change is under 3% with EcoLogits' default electricity zone. It is larger for calls that write only a few tokens, and for emissions on a very low-carbon grid (7% for Haiku 4.5 in Sweden). Calls already recorded keep their figures (#810).

**Migrations, settings and dependencies**

- Migrations `0049_saved_brief_grades` (#745) and `0050_stored_quote_checks` (#751). They apply automatically on deploy.
- New environment variables: `AUTH_SESSION_MAX_AGE` (default 12 hours) (#779), `AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS` (default 30) (#771), and `ANTHROPIC_API_KEY` with `ANTHROPIC_BASE_URL` for Claude models on Microsoft Foundry or Anthropic's API (#756).
- New optional `config.json` key on a `supported_llms` entry: `"supports_forced_tool_choice": false`, for models that refuse a forced tool call (#765).
- New AWS Terraform variables, listed above. Every new feature setting is off by default.
- Python packages: docling 2.156, transformers 5, sentence-transformers 6, and newer fastembed, rapidocr, black and pytest. pillow, lxml, soupsieve, setuptools and python-docx are pinned. deep-translator is removed; the Google translation provider makes its one web call itself (#784).
- Migration `0051_drop_stored_api_key_values` (#782). New setting `DOCSEARCH_MAX_RESULTS` (default 50000). The API no longer uses `KEY_ENCRYPTION_KEY`. Leave it set for now: the demo script, CI and the cloud templates still pass it, and a later change removes it (#782).
- Python package: ecologits 0.12.0, up from 0.11.3 (#790). Evidence Lab now calls the functions EcoLogits 0.12 recommends (#810).

## [1.6.12] - 2026-11-27

Evidence Lab can check a saved brief against its sources and show the assessment for each claim. Brief experiments use the same checks. The Heatmapper is also available to clients that connect through the Model Context Protocol (MCP).

### Briefs and evaluations

- Open **Fact Checker** in a brief to run a check, follow its progress, or show saved results. Click a numbered claim to see the judge’s assessment, supporting passages and any part the evidence leaves open. Editing pauses during a check. You can leave the page and return to it (#726, #729).
- In **Admin → Testing**, compare sections in saved briefs and template-based experiments. Both screens report section pass rates, total scores and factual claim scores. The Excel export uses the same factual assessments (#722, #726).
- Whole-brief AI actions are visible as buttons on wide screens and under **Ask AI** on smaller screens. **Brief Central** is above the document contents (#729).
- Assistant and Brief writers can use follow-up searches to resolve gaps in their evidence. Brief sections use the selected writing guidance, section length and neighbouring headings when drafting (#722).
- When a reviewed section is short, the writer looks first for additional detail in retrieved passages the section has yet to cite. It checks the new paragraph against its sources and the rest of the section.
- When a Brief writer cites a range of excerpts, the checker reads each supplied reference. If a batch of findings is too long for the reviewer to finish, it checks those sentences individually.

### Heatmapper and deployment

- MCP clients can compare search results in a Heatmapper grid and open the reports behind a cell. Clients that display text receive a Markdown table (#725).
- The AWS deployment limits where its application role can call Bedrock. Administrators can use the Bedrock call log to see which models were called and how many tokens were used (#724).
- When the database pool is busy, API requests wait for an available connection. The API also keeps internal database error details out of responses (#727, #728).

## [1.6.11] - 2026-11-26

Evidence Lab v1.6.11 gives Assistant and Deep Research a shared workflow for finding and citing evidence. It also improves Brief generation, separates the Docs and Admin guides, and makes several controls easier to use on smaller screens.

### Assistant and Brief

- **Assistant and Deep Research use the same search workflow.** Focused questions start with the original question. Broad questions split into related lines of research that can follow up on their own results. The Assistant combines the findings, numbers citations in reading order, and uses the conversation to interpret follow-up questions. Administrators can configure Assistant and Brief prompts and citation checks in Group Settings (#706, #712).
- **Brief sections start from findings backed by source passages.** An optional check verifies that the passages support the findings and looks for claims already made in earlier sections. Regenerate All reports which sections need another attempt, and citation previews highlight matching source text when available (#706).
- **Ask AI groups the research actions in a Brief.** The Brief header and completed sections each have a menu for their available actions. Unmatched citation badges align with the text, and screen readers announce which citations have no source. The Brief History rail shows the full selected title on hover (#702, #704, #705, #708, #714).
- **Heatmap results use smaller responses.** Search leaves out repeated copies of document data when returning matches (#706).

### Guides and interface

- **Docs and Admin have separate entries under Info.** Each entry searches its own guides. Long articles have an On this page list, and existing article bookmarks and heading links still work (#718).
- **Feedback stays clear of Search.** The Feedback tab sits lower on wide screens and moves below the content on narrow screens. Escape closes the feedback dialog, and keyboard focus stays inside while it is open (#715, #706, #716).
- **Administration is easier to navigate on a phone.** The tabs show when more items can be reached by scrolling, and the TOC Validator has larger checkbox targets (#703, #707, #710).
- **Personal impact explains how much usage the estimates cover.** The dialog shows how much recorded AI-written text has an estimate and puts exact token counts under How we count coverage. The LLM Usage guide and Basis pop-up explain which kinds of AI calls are counted (#695, #711, #713, #717).

### Development

- **Pull requests have automated documentation and interface review workflows.** The reviews that call the external API are paused while credits are unavailable. The regular tests and security checks continue to run (#693, #703, #715, #718).

## [1.6.10] - 2026-11-25

Evidence Lab v1.6.10 estimates the **environmental footprint of the site's AI use**. The admin LLM Usage tab now shows the energy, greenhouse gas emissions and water behind each user's, group's and the document pipeline's AI calls. Each call is estimated with EcoLogits when it is recorded, and the figures are shown as ranges. Every figure shows what it rests on: a badge for each model, marked "Assumed" where the estimate uses other models' figures, opens a pop-up with the sources, the calculation and how EcoLogits works.

### Admin
- **Estimated energy, emissions and water on the LLM Usage tab.** Each AI call is estimated as it is recorded, with EcoLogits 0.11.3, from its model and the number of output tokens it wrote, and added up for each line like its cost. The tab shows Energy (Wh), Emissions (g CO₂e) and Water (mL) as low–high ranges that can be sorted, and the XLSX export has the same figures. Embedding and rerank calls, models EcoLogits doesn't list (such as Qwen3-Next 80B) and usage recorded before this release have no estimate, and a note under the table says how many output tokens that leaves out (#691)
- **Every figure shows its source.** A Basis column has a badge for each model a line's figures rest on. Clicking it opens a pop-up with any assumption and its citations, and the models the estimate uses: each one's size (and whether its maker published it), and the data centre and electricity EcoLogits uses for it. It also works through the calculation for an example call of 1,000 output tokens, and explains how EcoLogits works, with links to its site, method and paper (#691)
- **Amazon Nova is estimated from similar models.** Amazon doesn't publish how big Nova is. SAEF (Llopis-Garcia, 2026) puts Nova Lite in its small-model class and Nova Pro in its mid-size class. So each Nova call is run through EcoLogits as each of a few models from that class (four for Nova 2 Lite, two for Nova Pro), and recorded as the range from the lowest result to the highest, marked "Assumed". Llama 3.3 70B is estimated as Llama 3.1 70B, which has the same design and number of parameters (#691)
- **Document processing has its own line.** Pipeline calls have no user or group, so they show as "(pipeline)" when grouping by user and when grouping by group (#691)
- **The docs call the tab LLM Usage**, as the screen does, and the README lists it (#691)

### Upgrade Notes
- **Migration `0042_add_activity_footprint`** adds the footprint columns to `user_activity`. It applies automatically on deploy. Existing rows get no estimate.
- **New dependency:** `ecologits==0.11.3` (MPL-2.0), in both requirements files and the published image.
- **Two new optional `config.json` keys** on each `supported_llms` entry. `electricity_mix_zone` says where the model runs, as an EcoLogits zone code such as `"IRL"`; without it, EcoLogits assumes the USA for Anthropic, OpenAI and Google models. `ecologits` (`{"provider", "model", "assumption"}`) names an EcoLogits model to estimate it as. The api and MCP server check both at start-up and won't start with a zone or model EcoLogits doesn't know. A deployment whose models run outside the USA, such as on Bedrock's EU inference profiles, should set `electricity_mix_zone`.

## [1.6.9] - 2026-11-24

Evidence Lab v1.6.9 adds **limits on AI spending** and a per-group choice of models. `AI_DAILY_COST_LIMIT_USD` caps what the site's AI features may cost in one UTC day, and with it set the api and MCP server refuse to start with a model they cannot price. Admins can choose each AI job's model per group in Group Settings > LLMs. On AWS, the containers may call only the Bedrock models `config.json` offers, and CloudWatch alarms can email when a model's use passes set levels. The AI summary numbers its citations 1, 2, 3… in reading order whatever order the model cites its sources in, Brief Central loads without fetching every brief's content, and a brief's citations with no source show as red badges its warning can jump to. Hugging Face models work again, through Hugging Face's router.

### AI spending and models
- **A daily AI cost limit for the whole site.** `AI_DAILY_COST_LIMIT_USD` caps what the AI features may cost in one UTC day, priced as the admin Token Usage tab prices them; unset means no limit and `0` turns the AI features off. Once the day's total reaches it, every AI request (search summaries, the research assistant, Brief, document summaries, evaluation runs, LLM translation, the MCP and A2A assistant) is refused with a 429 and `Retry-After` until 00:00 UTC; search, browsing and the heatmap keep working. Spend is added up per UTC day in a new `ai_daily_spend` table (#679)
- **The limit counts every call.** A model the price table doesn't list was priced as nothing, so its calls never counted. With the limit set, the api and MCP/A2A server now check at start-up that every model `config.json` can send calls to has a price, and stop with an error naming each one that doesn't (#682). A call that names its model by the provider's id, or names none and runs on the default model, is now priced by its `supported_llms` key (#683)
- **Haiku 4.5 on Amazon Bedrock has a price** (EU inference profile rates), so it can be used and counted (#684)
- **Choose each AI job's model per group.** Admin > Group Settings has an LLMs tab to pick, per group, the model for the search AI summary, Brief, and the evaluation judge (LLM-judge checks and the Brief citation check). "Default from config" keeps `config.json`'s choice. A model `config.json` no longer lists makes that group's requests fail with a 409 naming the group and model, and the tab flags it. Model combos can set `judge_model` (#685)
- **The AWS Bedrock combo reranks every hit.** It reranked only the first 10 of a search's 50 hits, so hits 11 to 20 reached the AI summary in the search's own order. `rerank_model_page_size` is now 50, at the same Bedrock price (#681)

### Search and Brief
- **AI summary citations count up in reading order.** The summary renumbered the model's `[n]` markers by result position, so they read 1, 2, 3… only when the model cited its sources in result order; Nova 2 Lite doesn't. Citations are now numbered in the order they first appear, in the summary, its References list, the Word export and the research HTML export, which had its own copy of the old numbering. Models that cite in result order see the same numbers as before (#686)
- **The References list matches the summary on screen.** The screen hides a trailing Summary or Conclusion section the model adds despite the prompt, but the References list was built from the full text, so it listed sources the visible text never cites, and an inline `[n]` could point at a different document than reference `n` (#686)
- **Brief Central loads faster and shows the loading animation.** Its lists loaded every brief's full content to show a card; they now read only the card's columns, with Postgres counting the sections and sources. On a copy of a real deployment (39 briefs, 31 MB of content) the admin list went from 0.22–0.87 s to 0.24 s. While loading it shows the multicoloured spinner from search instead of "Loading…" (#687)
- **A brief's citations with no source are easy to find.** When a section's research agent cites a number it was never given, the API shows it as `[?n]`. The text now draws each one as a red `?n` badge, and the section's warning is a short red header with a chip per number: clicking a chip scrolls to that citation and flashes it, then steps through its other uses, and a link opens the run's original output. On one ten-section brief, 18 of 20 such numbers were paragraph numbers printed in the section's own source passages, which the model cited as if they were source numbers; no source was dropped (#689)
- **The Fact Checker highlights passages whose sentence carries markdown,** such as a bold claim, which it skipped before (#622)

### Deployment
- **AWS: only `config.json`'s Bedrock models, and email alerts on their use.** The task role (api, mcp, pipeline, migrate) may call only the Bedrock models `config.json` offers (`supported_llms`, `supported_embedding_models`, `supported_rerank_models`), with cross-region inference profiles allowed in every region they route to. New settings `alert_emails` and `bedrock_alarms` send an email when a model's hourly input tokens, output tokens or invocations pass a level (#678)

### Hugging Face
- **Hugging Face models work again.** Hugging Face's model API now returns an empty provider list for every model, and `huggingface_hub`'s client (0.36.2 here, 2.4.0 too) needs that list, so every call to a Hugging Face model with a named provider failed with "Model … is not supported by provider …". Evidence Lab now calls Hugging Face's router through its OpenAI-compatible API, with the model as `<model>:<provider>`, and streamed calls report their token usage. Kimi K2 (`moonshotai/Kimi-K2-Instruct-0905`) is no longer served by any provider, so the Huggingface model combo, the demo and the two data sources that summarised with it now use Qwen3-Next 80B (`Qwen/Qwen3-Next-80B-A3B-Instruct`) via deepinfra, which also runs the research assistant's tools (#690)

### Documentation
- Cloud Deployment covers limiting and watching AI use on AWS, including how to confirm the alert emails, check them and send a test alert (#678, #679, #680); System Monitoring covers the daily AI limit (#679, #685); User Administration covers the LLMs tab and Pipeline Configuration covers `judge_model` and how to add another Bedrock chat model (#684, #685)

### Upgrade Notes
- **One new migration**, `0041_add_ai_daily_spend`, for the daily AI limit. The api runs it at start-up (#679).
- **Rebuild the web interface** for the LLMs tab, the citation numbering, Brief Central and the citation badges (#685, #686, #687, #689).
- **With `AI_DAILY_COST_LIMIT_USD` set,** every model `config.json` can send calls to needs a price in `ui/backend/utils/llm_costs.py`, or the api and MCP server refuse to start and name the models to add (#682).
- **AWS template:** the next apply limits the task role to `config.json`'s Bedrock models. Add any other model a deployment calls to `config.json` first (#678).
- **Hugging Face:** the stock `config.json`'s `kimi-k2-instruct` model is now `qwen3-next-80b-instruct` (`Qwen/Qwen3-Next-80B-A3B-Instruct` via `deepinfra`). A deployment with its own `config.json` that uses Kimi K2 must change its model too, and a group that chose `kimi-k2-instruct` in Group Settings > LLMs must choose again (#690).

## [1.6.8] - 2026-11-23

Evidence Lab v1.6.8 is a **security** patch release. The document preview loads PDF.js 6.5.438 from the site itself instead of PDF.js 3.11.174 from cdnjs, and the web pages get a full Content-Security-Policy: scripts, styles, fonts, workers and connections may come only from the site, plus Google Analytics. On a site that requires sign-in, the activity log takes writes only from people who are signed in, and MCP client registration is limited in size and number. A site that signs in only with Google or Microsoft no longer offers password reset, and signing out of it leads to the provider's account picker instead of a sign-in button. On AWS, the WAF no longer blocks Microsoft's sign-in reply. LangChain moves to 1.5.

### Sign-in
- **Signing out leads to the account picker.** When email login is off and only Microsoft or only Google is set up, signing out, the idle timeout and an expired session now go to the provider's account picker (`prompt=select_account`) instead of showing a single button. Nobody is signed back in without choosing an account. When a trip to the provider comes back still signed out, or Back returns from its page, the button shows, as before. The trip waits for the sign-out request to finish, so the old session can't survive it. Sites with email login or both providers are unchanged. `/auth/{provider}/authorize` takes `prompt=select_account` and refuses any other `prompt` with 422 (#671)
- **No password reset where email login is off.** With `DISABLE_EMAIL_LOGIN`, nobody signs in with a password, so `/auth/forgot-password` and `/auth/reset-password` are no longer mounted and answer 404. An old reset link opens the sign-in screen with a note that password reset is not available. Signing out and email verification are unchanged (#672)

### Security
- **PDF.js from the site, upgraded to 6.5.438.** The document preview loaded PDF.js 3.11.174 from cdnjs. It now loads the `pdfjs-dist` version in `package-lock.json` from `/pdfjs/<version>/` on the site, copied into the build after `npm run build` and served by the development server from `node_modules`. 3.11.174 is covered by GHSA-wgrm-67xf-hhpq; no published advisory covers 6.5.438 (#673, #674)
- **A full Content-Security-Policy on the web pages.** The ui container fills in the policy when it starts, from `UI_CSP_POLICY` or a default that allows scripts and workers from the site only, plus Google Analytics. The production build has no inline script (`INLINE_RUNTIME_CHUNK=false`), and the Poppins and Open Sans typefaces are bundled and served from the site instead of Google Fonts (#674)
- **On a site that requires sign-in, the activity log needs a signed-in session.** The sign-in middleware no longer exempts `/activity/`, whose log and summary routes also take anonymous visitors on sites without required sign-in. Those sites are unchanged (#675)
- **MCP client registration is limited.** `POST /mcp/register` reads at most 16 KB, accepts at most 10 `redirect_uris` of at most 2,048 characters and a `client_name` of at most 200, and refuses a body that is not a JSON object, with the RFC 7591 error codes. At most 1,000 registrations are kept in memory; a new one replaces the oldest that never got a token (#675)

### Deployment & CI
- **AWS WAF no longer blocks Microsoft sign-in.** Microsoft's reply to `/api/auth/microsoft/callback` carries a query string longer than the 2,048 bytes the core rule set's `SizeRestrictions_QUERYSTRING` allows, so the WAF blocked it. `waf_core_rules_to_count` now defaults to `["SizeRestrictions_BODY", "SizeRestrictions_QUERYSTRING"]`, and `null` gives that default instead of failing (#670)

### Documentation
- `SECURITY.md` covers the page policy, PDF.js, the activity log and MCP registration, and its exempt-path table matches the code; Third-Party Services has a new section on the page policy; User Administration describes the account picker and the missing reset routes; the MCP server page lists the registration limits; Cloud Deployment explains the WAF default (#670, #671, #672, #674, #675)

### Dependencies
- Backend: langchain 1.5.2, langchain-core 1.8.4, langgraph 1.2.24 and langgraph-prebuilt 1.1.3 (#656)
- Frontend: pdfjs-dist 6.5.438, @fontsource/poppins 5.3.0 and @fontsource/open-sans 5.3.0 (#674)

### Upgrade Notes
- **No new migrations.**
- **Rebuild the web interface** for PDF.js from the site, the page policy, the bundled typefaces and the account picker (#671, #674).
- **A site that loads assets from other sites** (another analytics service, a CDN, branding hosted elsewhere) must allow them in `UI_CSP_POLICY` on the ui container, or the browser blocks them. See Third-Party Services (#674).
- **On a site that requires sign-in**, anything that posts to `/activity/` must be signed in or send a key (#675).
- **MCP clients** whose registration exceeds the limits get 400 or 413 (#675).
- **AWS template:** with CloudFront on, the next apply changes the core rule set's `SizeRestrictions_QUERYSTRING` from block to count. A deployment that sets its own `waf_core_rules_to_count` should keep that rule in it (#670).

## [1.6.7] - 2026-11-22

Evidence Lab v1.6.7 is a **sign-in** patch release. Google and Microsoft sign-in is now tied to the browser that started it and uses PKCE. When one of those providers is the only way in, the sign-in screen goes straight to its sign-in page. On a site that requires sign-in, the sign-in screen can now read its options before anyone is signed in, where it fell back to an email form, and a new person's first Google or Microsoft sign-in no longer fails. On AWS, S3 traffic goes through a gateway endpoint, which has no charge, instead of the NAT gateway. A whole dump, search index included, can be copied from one AWS deployment to another and loaded there. A version tag now names only a commit whose CI and Demo E2E runs passed.

### Sign-in
- **Straight to the only provider.** When email login is off and only Microsoft or only Google is set up, the sign-in screen goes straight to that provider's sign-in page instead of showing a single button. It shows the button instead after someone signs out, after a session times out, when a trip to the provider came back still signed out, and when the browser's Back button returns from the provider's page. The browser is only ever sent to the provider's own sign-in page over HTTPS; any other address is refused with a message. A sign-in that cannot start now shows an error instead of doing nothing, and the email form no longer flashes up before the sign-in options have loaded (#663)
- **The sign-in screen works on sites that require sign-in.** It asks the API which ways to sign in are on before anyone is signed in. The API refused that question without a key, and a site that requires sign-in builds its web app without one, so the screen fell back to an email form with no Microsoft or Google button, even with email login off. The question is now answered without a key, and if it still fails the screen says so instead of guessing a form (#666)
- **Nothing flashes up before the provider's page.** On a site that requires sign-in, nothing shows until the sign-in check has answered, and when the screen goes straight to the only provider it shows nothing while it goes (#666)
- **A new person's first Google or Microsoft sign-in works.** The account was created already verified and then asked to verify its email, which failed that first sign-in with `OAUTH_USER_ALREADY_EXISTS`; the second worked. Verified accounts are no longer asked (#666)
- Why a Google or Microsoft sign-in failed is now written to the server log: the provider's error code and description for a failed exchange, and the traceback for a failed account step. The browser still gets only the generic error (#666)

### Security
- **Google and Microsoft sign-in is tied to the browser that started it.** Starting a sign-in sets a short-lived httpOnly cookie, sent only to the sign-in callback, holding a PKCE code verifier. The signed state and the provider's sign-in address carry its S256 challenge. The callback goes on only when the state is valid, at most 10 minutes old and matches the cookie. It then sends the verifier with the code, so the provider checks it too; anything else is refused with `OAUTH_INVALID_STATE`. Sign-in always asks for the configured scopes, and the state no longer carries the visitor's IP address (#664)

### Deployment & CI
- **S3 traffic on AWS skips the NAT gateway.** A gateway endpoint for S3, which has no charge, carries the private subnets' traffic to S3 in the deployment's region: the transfer bucket, the pipeline files and the web app image's layers. Docker Hub, Bedrock and S3 in other regions still go through the NAT gateway, which AWS charges per GB (#660)
- **Copy a whole dump between AWS deployments and load it.** `restore-data.sh copy-dump` brings a dump made by `dump-data.sh` in from another deployment's transfer bucket. The restore task downloads each file inside AWS, through a link signed in the other account, and stores it only after its size and SHA-256 match the manifest. `restore-data.sh load-dump` then checks every file, loads the database and the data source's folder, runs the migrations, and replaces the data source's Qdrant collections with the dump's snapshots. The search index comes with the dump, so nothing is re-indexed. Snapshots made by another minor version of Qdrant are refused (#662)
- **A version tag names only a tested commit.** A `vX.Y.Z` or `vX.Y.Z-rc.N` tag now publishes nothing unless the commit's newest CI and Demo E2E runs both passed, and says which run stopped it (#658)
- The integration tests give the embedding server up to 15 minutes to download its model before treating it as unhealthy, and print the services' logs when the job fails (#659)

### Documentation
- User Administration explains how Google and Microsoft sign-in is protected, and that a single provider's sign-in page opens directly (#663, #664)
- Cloud deployment covers loading a dump into another deployment and the S3 gateway endpoint (#660, #662), CONTRIBUTING the tested-commit check on release tags (#658), and `SECURITY.md` the sign-in binding (#664)

### Dependencies
- Backend: aiosmtplib 5.1.3, which refuses email addresses and host names that could slip extra parameters into SMTP commands (#562)

### Upgrade Notes
- **A Google or Microsoft sign-in must finish in the same browser within 10 minutes.** One that comes back to another browser, or later, stops with `OAUTH_INVALID_STATE`; signing in again works. A proxy or CDN in front of the site must pass cookies to `/api/` and not cache it, as it already must for the session cookie (#664).
- **`/auth/{provider}/authorize` no longer takes `scopes`.** Sign-in always asks for the configured scopes (#664).
- **Rebuild the web interface** to go straight to a single provider's sign-in page and to read the sign-in options before sign-in (#663, #666).
- **AWS template:** the next deploy adds the S3 gateway endpoint and changes nothing else (#660).

## [1.6.6] - 2026-11-21

Evidence Lab v1.6.6 is a **security and production** release. Document changes and reprocessing now need an administrator, the key built into the web interface no longer opens MCP, A2A or a sign-in-required deployment, connecting an MCP client asks for consent, AI requests may use only the models and token budgets `config.json` allows, and text visitors submit can no longer run in the admin screens or exports. Brief gains a version history: a section's change can be reviewed and kept or rejected, and both sections and the whole brief can be compared with and restored to earlier versions. A **Fact Checker** shows a citation check's verdicts in the brief itself. Two new kinds of model provider arrive, any OpenAI-compatible embeddings endpoint and any Cohere-compatible reranker, and Amazon Rerank 1.0 becomes the AWS Bedrock combo's reranker. The AWS template gets what a production site needs: optional CloudFront and AWS WAF, weekly AWS Backup backups, moving data in and out through a transfer bucket, PostgreSQL 17, and fixes that keep the search index and the database version across deploys. Requests no longer fall back to the `uneg` data source, and the PDF heading add-in is held at the version existing libraries were parsed with. Releases are now tags on `main`.

### Brief
- **Review a section's change before keeping it.** After Generate, AI Edit or Update on one section, the section shows its changes as tracked changes, with **Hide/Show Changes**, **Keep Edits** and **Reject Edits**. Rejecting puts back the text the section had before. Whole-brief runs don't ask for review (#612)
- **Section History and Document History.** Each section's **Section History (n)** lists every change with the text before and after it, and shows any version compared with the one before. **Document History (n)**, on the title row, keeps whole-brief versions, about 10 KB each; typing saves within `application.brief.versions.merge_minutes` (default 5) merge into one version. The owner can restore any version, even of a run since trimmed from the brief. Anyone who can open the brief sees both histories; only the owner keeps, rejects or restores (#612)
- **Fact Checker.** A brief with a completed citation check (Admin → Testing (Brief)) gets a **Fact Checker** button beside **Export to Word**. It highlights every passage the check judged in the colour of its verdict (Supported, Partially supported, Unsupported, Cannot assess), with a legend that counts them, and a card on hover gives the judge's reason, confidence and the cited excerpts, with **Open source**. A check is tied to the brief version it judged: a section changed since is marked as not covered, and the button says which version was checked (#611)
- **Research prompts up to 5,000 characters.** A brief's instructions, section guidance, Edit and Update instructions and template prompts share one 5,000-character limit, in the boxes and in the API, up from 2,000. The outline's library survey sends the instructions in a new `brief_survey` field and the API writes its prompt, as sections already did, so long instructions no longer make the outline fail with 422 (#603, #604)
- **No reference list in the middle of a brief.** The research agent sometimes added its own "References" block to a section. Trailing, list-shaped blocks under such headings are now left out of the displayed section and its numbering, so sources cited only there get no number; the run's original text is kept (#609)
- **Shared briefs open without an error.** Opening a brief someone else owns showed "Request failed with status code 404", because the page tried to store claim highlights on the owner's brief. Highlights are still shown, but only stored for the owner (#643)
- **Keep or Reject goes once.** Clicking Keep Edits again before the API answered sent the decision twice and showed a 400. The buttons now wait for the answer, and errors show the API's reason rather than a status code (#645)
- **A run's original output reads as a document.** In Section History, **original** opens the agent's output formatted, with a Formatted / Raw switch, padded and at a readable line length, and its numbering table no longer wraps (#644)
- A CSS-only loading spinner shows while the app loads, instead of a blank page (#612)

### Search & Assistant
- **Prompt boxes grow with their content.** The Search box and every Brief prompt box grow up to 240 px as text is typed, then scroll. Enter still runs a search; Shift+Enter adds a line (#602)
- **No `uneg` fallback for requests without a data source.** A request that named no data source used `uneg`. It now uses the deployment's only source, or `DEFAULT_DATA_SOURCE` when there are several, and otherwise fails with 400. Chat and the Brief outline and revise routes refuse sources that aren't configured, and return 403 to a signed-in user whose groups don't grant the source, who now sees a clear "no access" message instead of a brief written from no evidence. MCP and A2A research checks the source before starting. A 422 now logs which fields were rejected, never their values, and the page shows the API's reason (#603)
- **Search recovers after a database restart.** The Postgres connection pool behind search, the filter lists and the pipeline handed out connections the server had closed, so after a restart, failover or restore each idle connection cost one failed request. Each connection is now checked when taken from the pool and replaced if closed (#640)

### Models
- **OpenAI-compatible embeddings (`"source": "openai"`).** Any service with the OpenAI embeddings API (OpenAI, vLLM, Ollama, LiteLLM, hosted providers) can embed documents and queries. `base_url_env` and `api_key_env` name the variables to read, so several such providers can be configured at once; no key is sent when none is set. Requests are batched and retried on 429 and server errors. `config.json` gains a stock entry, `openai_small` (`text-embedding-3-small`, 1536 dimensions), used by nothing until a data source lists it (#607, #616)
- **Cohere-compatible rerankers (`"provider": "cohere_compatible"`).** Any endpoint with Cohere's `/rerank` API, Cohere's own included, can rerank results, over HTTPS only. When it is unavailable, search returns the results unranked with a warning, as with Vertex. `config.json` gains `cohere-api-rerank-v4.0-fast` (`rerank-v4.0-fast` on Cohere's API), used by no combo (#606, #615)
- **Amazon Rerank 1.0 on Bedrock.** `amazon.rerank-v1:0` is accepted next to Cohere Rerank and is now the **AWS Bedrock** combo's reranker, in `us-west-2`. It is Amazon's own model, so a new AWS account needs no Marketplace agreement before reranked search and the research assistant work. Other Bedrock rerank models are still refused, with a message naming the two supported ones (#624)

### Pipeline
- **PDF headings parse as before.** The add-in that sets PDF heading levels, `docling-hierarchical-pdf`, is held at 0.1.2. From 0.1.6 it turned numbered paragraphs and list items into headings and flattened real ones: on one 91-page evaluation, 27 numbered paragraphs became headings and chapter 1's text was filed under the Executive Summary. Tests now run the real add-in (#641)
- **Annexes start where they should.** When a document has no stored page count, the tagger now takes the highest page in its table of contents, instead of letting an entry on the contents page start the annexes. On one report this had labelled 252 of its 256 chunks as annexes (#605)

### Security
- **Changing documents needs an administrator.** Editing a document or its table of contents, reprocessing it or its table of contents, and reading the processing queue or a document's processing log need a signed-in superuser; without the user module they are always refused. The interface shows those controls only to administrators. A request without an API key passes the key check only with a valid session cookie. Web pages and static files now carry the security headers, plus HSTS and a Content-Security-Policy that blocks framing and plugins (#617)
- **The web interface's key opens only the web interface.** `REACT_APP_API_KEY` is readable by anyone who loads the site. MCP and A2A now refuse it, and when sign-in is required it is not accepted as a credential. It can now differ from `API_SECRET_KEY`, the demo script generates a separate one, and the API warns at start-up when the two are the same (#619)
- **Connecting an MCP client asks for consent.** After signing in, the person sees **Allow this app?**, naming the client and where it will be sent, and the sign-in only completes in the browser that started it. MCP tokens can no longer be used as web sessions (#620)
- **Limits on what one request can ask for.** The AI summary, chat, highlight and Brief outline and revise routes accept only models listed in `config.json`, and at most the output tokens `config.json` allows for that model; anything else gets a 400 that names the limit. Search `limit` is capped by `SEARCH_MAX_LIMIT` (default 10,000) and highlight text by `HIGHLIGHT_MAX_TEXT_CHARS` (default 50,000). `RATE_LIMIT_MCP_SEARCH` and `RATE_LIMIT_MCP_AI`, documented before but never applied, now apply per caller (#621)
- **Visitor input stays text in admin screens and exports.** Ratings and activity entries refuse `data:` URLs other than images and `javascript:` or `vbscript:` links. Stored links are clickable only for `http`, `https`, `mailto` and site paths, feedback screenshots open inside the page, and spreadsheet exports write cells starting with `=` as text, not formulas (#618)
- `SECURITY.md` now matches the code, and lists which checks block a merge (#617, #618, #652)

### Layout
- **Tablets and small laptops.** Between 641 and 1279 px, the navigation, the search landing page, the Documents Library controls, the Brief Central tabs, the Heatmapper buttons and the Document Statistics toggles no longer run off the edge or show stray scroll bars. Phones and desktops are unchanged (#646)
- **The header's Dataset and Models pickers fit on tablets.** Without a deployment theme, they made the header about 1,170 px wide, so the page scrolled sideways below that width. Between 641 and 1279 px they now take a second header line (#648)
- **Phones no longer scroll sideways.** The navigation's hover tooltips still counted toward the page width while hidden. They are now left out on phones, which have no hover; screen readers still read them (#649)

### Deployment & CI
- **CloudFront and AWS WAF for AWS (`cloudfront_enabled`).** The load balancer moves to private subnets and only CloudFront can reach it. CloudFront serves the site over HTTPS on its own address or your domain, caches only static files, and passes streams straight through. An AWS WAF web ACL adds an optional address allow list, a per-address rate limit and AWS's managed rules, with a count-only mode for a new site's first days. The API, MCP server and nginx still see each visitor's own address, so rate limits and the audit log count visitors. Google and Microsoft sign-in now return to the site's address, and secure cookies are on whenever the site uses HTTPS (#623, #653)
- **Your own branding and pipeline files on AWS.** `customize_assets_dir` names the branding folder every web interface build uses, so a build no longer falls back to the stock look when `CUSTOMIZE_ASSETS` isn't set where it runs. `pipeline_files_dir` uploads a folder of the deployment's own pipeline files, such as a downloader script and its spreadsheet, to a private bucket, and the pipeline task copies them to `/app/custom` before each run (#623)
- **AWS deploys keep the search index and the database version.** The Qdrant instance keeps the Amazon Linux image it was created from, so a new Amazon Linux release no longer replaces it and deletes the index on its disk. Postgres keeps the version it runs, and AWS's minor upgrades move it on in the maintenance window, instead of each deploy trying to move it (#634, #635)
- **PostgreSQL 17 for new AWS databases.** The major version is a setting, `db_engine_version` (default `"17"`), because PostgreSQL loads exports only into the same or a newer version. It affects new databases only (#638)
- **AWS Backup.** The database, the file share with the documents and page images, which had no backups, and the Qdrant instance when it runs on EC2 are backed up every Sunday at 03:00 UTC and kept 35 days (`backups_enabled`, `backup_schedule`, `backup_retention_days`) (#636)
- **Moving data into and out of an AWS deployment.** A private transfer bucket and a restore task with its own role: `restore-data.sh` loads a Postgres export and a data source's folder archive from inside the network, and `inspect` shows what an export holds first. `dump-data.sh` writes the database, the data source's Qdrant collections and its folder back to the bucket, with a manifest of sizes and SHA-256s. Archives made by the pipeline, whose links to original files use absolute paths, now restore (#637, #639, #642)
- **AWS WAF allow list and site check.** Turning the allow list off no longer fails with `WAFAssociatedItemException`. When an allow list blocks the machine running the deploy, `deploy.sh`'s last step, now also `check-site.sh`, checks the site through AWS instead of fetching it (#650, #651)
- **The web app builds without emulation.** The web interface image builds its JavaScript on the build machine's own platform, so an x64 machine builds the arm64 image for AWS, and an Apple silicon Mac the amd64 image, without emulating the whole build (#647)
- **Releases are tags on `main`.** Every pull request targets `main`, and a release is a tag on a tested commit of `main`: `vX.Y.Z-rc.N` for a candidate and `vX.Y.Z` for the release, which adds names to the image already built for that commit and publishes the GitHub release from this file. There are no `rc/` or `release/` branches; a `release-X.Y` branch is made only to patch an older release (#625)
- **The web interface image is based on `nginx:alpine-slim`.** The full `nginx:alpine` image adds the XSLT, njs, image-filter, GeoIP and ACME modules, which the web interface doesn't load, and the libraries they need. One of them, libxml2, carried a high-severity advisory (CVE-2026-86144) that failed the new image scan. The slim image has the same nginx and `envsubst` without them: 21 packages instead of 72 (#657)
- **CI pins every action and scanner.** Each action is pinned to a commit, Trivy and the Python scanners to versions. Bandit's high-severity findings and high or critical findings in the web interface image now fail the build (#652)

### Documentation
- The README's Features list is grouped under headings, with short bullets (#608)
- Cloud deployment covers CloudFront and AWS WAF, signing in with Microsoft or Google on AWS, backups, restoring and dumping data, and an updated AWS diagram (#623, #636, #637, #642)
- Pipeline Configuration covers the OpenAI-compatible embeddings and Cohere-compatible reranker settings, and Amazon Rerank (#615, #616, #624)
- The MCP server page describes the consent step and separate web and master keys, and Performance and Scaling the new request limits (#619, #620, #621)

### Dependencies
- Dependabot targets `rc/v1.6.6` (#600), then `main` (#625)
- Frontend: axios 1.21.1 (#626), @typescript-eslint/parser 8.73.0 (#627), http-proxy-middleware 2.0.12 (#629), @playwright/test 1.65.1 (#630)
- Backend: google-cloud-discoveryengine >= 0.20.7 (#628); nltk 3.10.4, python-multipart 0.0.34 and OpenTelemetry 1.45.2, and `PyPDF2` and `pypdf` removed, unused (#654); docling-hierarchical-pdf held at 0.1.2 (#641)

### Upgrade Notes
- **Migrations `0039_add_brief_versions` and `0040_add_brief_check_version`** add the `brief_versions` table and link citation checks to the version they judged. The API applies them on start-up. Existing briefs get a baseline version dated at their last save; earlier citation checks apply while the brief still reads as they judged it (#611, #612).
- **Give the web interface its own key.** Set `REACT_APP_API_KEY` to its own value, rebuild the web interface, then change `API_SECRET_KEY`. Until then a deployment whose two keys are equal keeps working in the browser, but its master key no longer opens MCP or A2A; admin-created keys still do. A deployment that sets variables per service must also give the MCP service `REACT_APP_API_KEY` (#619).
- **Document changes need an administrator.** Non-admin users, and deployments without sign-in, can no longer reprocess documents, edit or re-run a table of contents, or see processing logs and the queue (#617).
- **MCP clients show an Allow page** after sign-in. Tokens issued before the upgrade keep working until they expire, within an hour (#620).
- **No `uneg` default.** On a deployment with several data sources, a request naming none now gets 400 unless `DEFAULT_DATA_SOURCE` is set; set `DEFAULT_DATA_SOURCE=uneg` to keep MCP and A2A clients that relied on the old default. A missing `config.json` is now an error, instead of a built-in list of sources. Signed-in users with no group grants get 403 and need adding to a group (#603).
- **AI requests are checked against `config.json`.** A client that names a model not in `supported_llms`, or more output tokens than its entries allow, gets 400. New optional environment variables `SEARCH_MAX_LIMIT` (default 10000) and `HIGHLIGHT_MAX_TEXT_CHARS` (default 50000); `RATE_LIMIT_MCP_SEARCH` and `RATE_LIMIT_MCP_AI` now apply (#621).
- **New `config.json` key `application.brief.versions.merge_minutes`** (default 5; 0 stops typing saves merging) (#612).
- **New `config.json` entries** `openai_small`, `cohere-api-rerank-v4.0-fast` and `amazon-rerank-1.0-bedrock`, and the **AWS Bedrock** combo's reranker is now `amazon-rerank-1.0-bedrock`. New optional environment variables `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `COHERE_BASE_URL` and `COHERE_API_KEY`. A deployment that keeps its own `config.json` can copy the entries to use them (#606, #607, #615, #616, #624).
- **The Brief's outline request carries a new `brief_survey` field.** Reload browser tabs left open across the upgrade (#604).
- **`docling-hierarchical-pdf` 0.1.2.** Documents keep the parse they have; reprocess a document to parse it with 0.1.2 (#641).
- **Rebuild the web interface** for the new security headers, the loading spinner and its smaller base image, `nginx:alpine-slim` (#612, #617, #657). A deployment that adds its own nginx modules to the image needs the full `nginx:alpine` instead.
- **AWS template:** new settings `cloudfront_enabled`, `cloudfront_price_class`, `cloudfront_origin_read_timeout`, `waf_allowed_ip_ranges`, `waf_rate_limit`, `waf_core_rules_to_count`, `waf_count_only`, `db_engine_version`, `backups_enabled`, `backup_schedule`, `backup_retention_days`, `restore_task`, `transfer_retention_days`, `customize_assets_dir` and `pipeline_files_dir`. CloudFront is off by default; with it off the template creates what it did before, plus the sign-in callback setting. Backups are **on** by default, and `teardown.sh` deletes their vault with the deployment. An existing database keeps its PostgreSQL version: `db_engine_version` applies to new databases (#623, #634, #635, #636, #637, #638).
- **Pull requests target `main`.** Branches cut from an `rc/` branch should be rebased onto `main` (#625).

## [1.6.5] - 2026-11-05

Evidence Lab v1.6.5 is a **packaging** release. The API, MCP server and document pipeline are now published as one ready-built image for `linux/amd64` and `linux/arm64`, on Docker Hub as `astrobagel/evidencelab` and mirrored on GitHub as `ghcr.io/dividor/evidencelab`, so a new install no longer builds the Python image itself. A new compose file runs Evidence Lab from that image and builds only the small web interface locally, and the demo script now starts it in one command. The shipped image is also 2 GB smaller, because the browsers used only by the integration tests now live in a separate test image. Database migrations also run again from a host checkout, which fixes the Demo E2E workflow. It also fixes two ways a search could run the local Jina reranker without a limit, which crashed the evidencelab.ai API by running it out of memory on 2 November, and moves the default reranker to Cohere. Visitors who are not signed in can now rate content, with one rating per item per browser. The web interface can now run behind a cloud load balancer, and tested example deployments arrive for three clouds, each with Terraform, scripts and exact steps: AWS (using Amazon Bedrock, which is new as a model provider), Azure Container Apps and Google Cloud Run. The Google Vertex models move to `gemini-3.8-flash`, because Google retired the Gemini 2.x models, and the Huggingface models move to Kimi K2, because Hugging Face's providers stopped serving Qwen3 235B. Long Brief sections no longer fail with a 422 error.

### Search & Assistant
- **A search no longer goes out before the models are chosen.** A search pressed while the page was still loading its model combos was sent with no embedding model and no reranker, so the API used its own defaults, including the local Jina reranker with no limit on how many results it scores. The search button and Enter now wait until the selected combo has been applied. Data sources with no model combos are unaffected (#577)
- **Searches work on plain-HTTP sites.** Browsers provide `crypto.randomUUID` only on HTTPS pages. The anonymous session ID and the chat and Brief activity IDs called it directly, so on a plain-HTTP site every search showed "Search failed" although its results loaded. They now use the existing `generateUUID` helper (#585)
- **AI text reads correctly when a model replies in blocks.** Some providers, Amazon Bedrock among them, return a reply as a list of text blocks rather than one string. The AI summary, chat, highlights, document summaries, tagging, translation and citation checks turned that list into text as it was, so the AI summary showed raw blocks such as `[{'type': 'text', ...}]`. They now join the text blocks. Replies that are plain strings are unchanged (#585)
- **Chat and Brief search with the selected combo's settings.** The research assistant ignored the combo's `rerank_model_page_size` and its embedding model. On the Huggingface combo it reranked every result with Jina instead of the first 10, two searches at a time, and embedded queries with the API's default model instead of e5. Chat, Brief and the MCP chat tool now send both settings, the same as the Search tab (#579)
- **Long Brief sections no longer fail with 422.** The Brief put each section's whole research prompt into the chat question: the outline with a summary of each written section, the brief and section guidance, the voice profile, and for an Update the full current draft. The API caps the question at 5,000 characters, and a saved section draft reaches about 8,000, so these requests failed before any research ran. The browser now sends the prompt's parts in a new `brief_section` field and the API writes the prompt, with each part keeping the limit it has when stored (200,000 characters for a section draft, 10,000 for a voice profile). The question is now just the section heading, which also labels the Activity row. The Brief's Instructions, section guidance and Edit/Update boxes stop at 2,000 characters, the limit the API enforces (#586)
- **The default reranker is Cohere.** `application.search.rerank_model`, used when a request names no reranker, moves from the local `jinaai/jina-reranker-v2-base-multilingual` to `Cohere-rerank-v4.0-fast` on Azure Foundry, and the Huggingface combo's reranker moves to Cohere too. The local model ran inside the API process and could take it past its memory limit (#576, #578)

### Ratings
- **Visitors who are not signed in can rate content.** A new setting, `application.features.anonymous_ratings`, shows the rating stars to anonymous visitors on search results, the AI summary, chat answers, the Map and document summaries. It needs `USER_MODULE` set to `on_passive`, and it is off when the key is absent. The API gives each anonymous browser a random ID in an httpOnly `evidencelab_rater` cookie and stores it with the rating, so a browser keeps one rating per item, as a signed-in user does: rating again updates it, and only the same browser can see or remove it. Chat answers can be rated anonymously only while the conversation is open, because anonymous conversations are not saved. With the setting off, the API refuses anonymous ratings with 401; page feedback stays open to everyone as before. Rating submissions are now rate-limited, by `RATE_LIMIT_RATINGS` (default `30/minute`). evidencelab.ai turns the setting on (#581)

### Models
- **Amazon Bedrock as a model provider (`aws_bedrock`).** `config.json` gains Amazon Titan Text Embeddings V2 (`aws_titan_v2`, 1024 dimensions), Amazon Nova 2 Lite (`nova-2-lite`, through the US inference profile) and Cohere Rerank 3.5 on Bedrock (`cohere-rerank-3.5-bedrock`, called in `us-west-2`), and an **AWS Bedrock** model combo, which the demo script offers. Evidence Lab calls Bedrock with the standard AWS credentials and `AWS_REGION`, and a rerank model can name its own `region`. Nova 2 Lite's price is in the cost table (#585)
- **Google Vertex uses `gemini-3.8-flash`.** Google retired `gemini-2.5-flash` and `gemini-2.5-pro` on Vertex AI on 20 October 2026, and `gemini-2.0-flash` earlier, so the **Google Vertex** combo's AI summary, highlighting and assistant failed with HTTP 404. `config.json` replaces the three entries with `gemini-3.8-flash`, and the combo uses it for all three. Its embedding model (`gemini-embedding-001`) and reranker (`vertex-ai-ranker`) are unchanged. Gemini 3 models answered only on the `global` location in testing, so `GOOGLE_CLOUD_LOCATION` now defaults to `global` instead of `us-central1`. Thinking is off for Gemini 3 Flash models, as it already was for Gemini 2.5: with thinking on, a 2,000-token AI summary spent 1,001 tokens thinking and was cut off. The demo script's Google option and the cost table use the new model (#590)
- **The Huggingface combo uses Kimi K2.** `kimi-k2-instruct` (`moonshotai/Kimi-K2-Instruct-0905`, through novita) replaces `qwen3-235b-instruct` for the **Huggingface** combo's AI summary, highlighting and assistant, and for the World Bank and UN Mandates summarise and tag settings. scaleway began refusing accounts without its pay-as-you-go billing (HTTP 402), so Qwen3 235B moved to nscale (#576), and nscale then stopped serving the model. No other provider the app can use still offered it, so the Huggingface combo's AI summary failed in Demo E2E, and it was also failing on evidencelab.ai. In testing, Kimi K2 wrote full summaries in about 6 seconds, and six requests at once all succeeded. The demo script's Huggingface option and the architecture diagrams use the new model (#576, #597)

### Deployment & CI
- **The web interface runs behind a cloud load balancer.** nginx in the `ui` container had the api and mcp addresses and Docker's DNS server written in, which exist only under Docker Compose. The container now fills them in at start-up from `API_UPSTREAM`, `MCP_UPSTREAM` and `NGINX_RESOLVER`, and looks the addresses up while it runs, so it follows a service that moves. With `NGINX_REAL_IP_FROM` set to the load balancer's range, it takes each visitor's address from `X-Forwarded-For`, so rate limits count visitors separately. The defaults are the Docker Compose values, and an invalid value stops the container at start (#583)
- **AWS example deployment.** `deploy/aws` holds a Terraform template for Amazon ECS on Fargate (arm64), with RDS for PostgreSQL, ElastiCache, EFS, Qdrant on EC2 and an Application Load Balancer, plus scripts to deploy, run the migrate and pipeline tasks, and tear down. `deploy.sh --demo 2` deploys a demo with two World Bank documents and the Bedrock models. It was tested end to end, including teardown and a fresh deploy from the published `rc-v1.6.5` image. CI checks the template with plan-only Terraform tests (#585)
- **Azure example deployment.** `deploy/azure` holds a Terraform template for Azure Container Apps in a new resource group of its own, with PostgreSQL flexible server, Azure Managed Redis, an Azure Files share, Qdrant on a VM, a container registry and an Azure AI Foundry resource with the **Azure Foundry** models, plus scripts to deploy, run the migrate and pipeline jobs, and tear down. `deploy.sh --demo 2` was tested end to end, fresh and as an upgrade over a running deployment (#587)
- **Google Cloud example deployment.** `deploy/gcp` holds a Terraform template for Cloud Run, with Cloud SQL for PostgreSQL, Memorystore for Redis, a Cloud Storage bucket for documents, Qdrant on a Compute Engine VM and Vertex AI models with no keys, plus scripts to deploy, run the migrate and pipeline jobs, and tear down. The web interface, API and MCP server run side by side in one Cloud Run service. `deploy.sh --demo 2` was tested end to end, including teardown. Cloud Run holds the addresses it reserved in the network's subnet for 1 to 2 hours after its services are deleted, so `teardown.sh` waits for them to be released before it deletes the network, and it can be run again after a teardown that stopped partway. A new project must turn on Gemini in the Cloud Console first, which the docs cover. CI now checks the AWS, Azure and Google Cloud templates with plan-only Terraform tests (#591, #593)
- **Published images.** A new **Publish images** workflow builds the Python image natively for amd64 and arm64 and publishes one multi-platform image to Docker Hub and GHCR, with build provenance and a software bill of materials attached. A release tag `vX.Y.Z` publishes `X.Y.Z`, `X.Y` and `latest` (pre-release tags get no `X.Y` or `latest`). Each push to an RC branch publishes a moving `rc-vX.Y.Z` tag for testing. The push credentials live in a protected `dockerhub` environment that only RC branches and release tags can use (#553)
- **Every pull request builds the image.** Both platform builds now run on every PR to `main` or an RC branch and are required checks, so a change that breaks the image cannot be merged by a person or by the Dependabot auto-merge. A Dependabot bump to `python:3.15-slim` had been auto-merged although both builds failed (torch has no Python 3.15 wheels), breaking every image build from the RC; the base image is back on `python:3.11-slim`, and Dependabot no longer proposes Python minor-version bumps for the root Docker files (#560, #572, #573)
- **Run from the published image.** `docker-compose.hub.yml` pulls the image for the API, MCP server and pipeline, mounts your `config.json` at start-up, and builds the web interface locally with the production build settings. The web interface is not published as an image: its build fixes the API key or sign-in mode, data sources and branding into the page, so a shared image would either fail to reach the API or expose a key. The web interface listens on `127.0.0.1:8080` by default, and the API key it sends must be set deliberately. Postgres and Qdrant keep their data in Docker named volumes, because on Docker Desktop for Mac Postgres refused a bind-mounted data folder on first start and never created its database. The API reads `config.json` from `CONFIG_SRC` when `EVIDENCELAB_CONFIG` is not set, the same folder the web interface build uses (#553, #559)
- **One-command demo from the published image.** `python3 scripts/demo/run_demo.py --mode hub` asks for a model provider and key, writes `.env` with generated secrets, adds the World Bank demo data source, downloads and processes the reports inside the image, rebuilds the web interface and waits until the API answers. `--version` picks the image tag (default `latest`). Setup keeps secrets already in `.env` instead of regenerating them, since a new `POSTGRES_PASSWORD` locked out an existing database. The script checks Docker is installed and running before asking for any key, runs the migrations before the pipeline, shows the embedding server's log while it loads (about 6 minutes on a first run) and prints a still-working line when the pipeline is quiet for a minute (#559, #575)
- **Smaller production image.** Chromium, its system libraries and Playwright's browser moved out of the shipped image into a new `test` build target. The runtime image dropped from 16.6 GB to 14.6 GB on arm64. LibreOffice, Tesseract, Poppler and the document fonts stay in the runtime image (#553)
- **CI scans the images production runs.** The container scan now builds `Dockerfile` (runtime) and `ui/frontend/Dockerfile.prod`, instead of `Dockerfile.base`, `ui/backend/Dockerfile` and the development UI image, none of which ship. This also means every PR now builds the production web interface, which a dependency bump once broke unnoticed (#553)
- **Migrations run from a host checkout again.** Migration `0036_convert_brief_citations` imports application code, which only worked where `PYTHONPATH` was set, as in the containers. Running `alembic upgrade` directly on a machine failed with "No module named 'ui'", and that had failed every Demo E2E run on the RC branches since 24 October. `alembic.ini` now puts the repository root on Python's import path wherever alembic runs from, and a unit test reproduces the original failure (#555)

### Documentation
- New admin page **Deploying to Cloud Platforms**. It covers the layout, the settings a load-balanced deployment needs (shared rate-limit counts through `RATELIMIT_STORAGE_URL`, visitors' addresses through `FORWARDED_ALLOW_IPS`, and verified TLS to Postgres through `PGSSLMODE` and `PGSSLROOTCERT`), and step-by-step deploy and teardown for AWS, Azure and Google Cloud, including what each cloud needs set up first. The page says plainly that these are demonstration deployments, which need a review before production use. A **Your own domain** section says which templates can serve your own domain (only AWS, whose domain option has not yet been tried on a real deployment), what the site address controls, and how to add a domain on Azure and Google Cloud (#583, #585, #587, #591, #595)
- The README and Getting Started point to the cloud deployments, and the README, About and Tech pages list every model provider. The MCP and A2A server pages name the Azure Foundry key correctly (`AZURE_FOUNDRY_KEY`) (#587)
- Pipeline Configuration has an Amazon Bedrock section: the models, credentials and checking what a region offers (#585)
- The data page carries the World Bank's required attribution statement, with a link to its terms (#584)
- New admin page **Running from the Published Image**: the quick start, how the web interface reaches the API with sign-in on or off, the compose settings, adding documents, upgrading and inspecting an image's provenance (#553)
- A Docker Hub overview page (`docker/README.md`, kept identical to the overview on Docker Hub), and the release process in CONTRIBUTING.md now covers checking the published images after tagging (#553, #557)
- CLAUDE.md records how images are published: what each RC push and release tag publishes, the `dockerhub` environment, why the web interface is not published, and the `runtime` / `test` Dockerfile targets (#557)
- The README, Getting Started and the image docs lead with the one-command demo, link the Docker and Python 3 install pages, and use tag placeholders (`X.Y.Z`, `X.Y`, `rc-vX.Y.Z`) instead of version numbers that go stale (#559, #571, #575)
- The ratings page, the privacy page's cookie list and the `features` reference cover anonymous ratings (#581)
- `.env.example` gains a published-image section: `EVIDENCELAB_VERSION`, `CACHE_MOUNT_PATH` and a commented `REACT_APP_API_KEY` explaining the sign-in trade-off (#559)

### Dependencies
- Dependabot targets `rc/v1.6.5` (#551, #552)
- Frontend: axios 1.21.0 (#563), @typescript-eslint/parser 8.72.1 (#565), http-proxy-middleware 2.0.11 (#566), @types/node 25.9.9 (#567), @playwright/test 1.64.1 (#568)
- Backend: google-cloud-discoveryengine >= 0.20.5 (#569); langchain-aws 1.7.5 and boto3 1.43.123, for Amazon Bedrock (#585)

### Upgrade Notes
- **New optional `ui` container settings** `API_UPSTREAM`, `MCP_UPSTREAM`, `NGINX_RESOLVER` and `NGINX_REAL_IP_FROM`. Their defaults are the Docker Compose values, so compose deployments need no setting. Rebuild the `ui` image to pick up its new start-up script (#583).
- **New models in `config.json`:** the Bedrock models and the **AWS Bedrock** combo. A deployment that keeps its own `config.json` can copy them to use Bedrock (#585).
- **`config.json`: Gemini 2.x models removed.** `gemini-2.5-flash`, `gemini-2.5-pro` and `gemini-2.0-flash` are replaced by `gemini-3.8-flash`. Google has retired the old models, so a deployment that keeps its own `config.json` and names any of them should switch to `gemini-3.8-flash` (#590).
- **`GOOGLE_CLOUD_LOCATION` now defaults to `global` for Gemini models.** Set it explicitly to keep using a regional Vertex AI location (#590).
- **The Brief's research request carries a new `brief_section` field**, and the API writes the section prompt. A browser tab left open across the upgrade runs the old code, which still fails on long sections, until it is reloaded (#586).
- **New Python dependencies** `langchain-aws` and `boto3`. Rebuild images you build from source (#585).
- **Migration `0038_add_rating_anonymous_id`** adds a nullable, indexed `anonymous_id` column to `user_ratings`. The API applies it on start-up, and existing ratings are unchanged (#581).
- **New `config.json` key `application.features.anonymous_ratings`.** Leave it out, or set it to `false`, to keep ratings for signed-in users only, as before. The repository's `config.json` sets it to `true` (#581).
- **New optional environment variable `RATE_LIMIT_RATINGS`** (default `30/minute`) limits rating submissions per client, signed in or not (#581).
- **`config.json`: default reranker.** A deployment that keeps its own `config.json` should set `application.search.rerank_model` to a remote reranker such as `Cohere-rerank-v4.0-fast` (which needs the Azure Foundry credentials) or `vertex-ai-ranker`, so a request without a reranker never loads the local Jina model into the API (#576, #578).
- **`config.json`: `qwen3-235b-instruct` removed.** `kimi-k2-instruct` replaces it. Hugging Face's providers no longer serve Qwen3 235B to the app, so a deployment that keeps its own `config.json` and names `qwen3-235b-instruct` or `Qwen/Qwen3-235B-A22B-Instruct-2507` should switch to `kimi-k2-instruct`, with `inference_provider` `novita` (#597).
- The chat request's `search_settings` accepts two optional fields, `rerank_model_page_size` (1 to 1000) and `embedding_model`. Older clients that leave them out behave as before (#579).
- `docker-compose.hub.yml` keeps Postgres and Qdrant in named volumes and no longer reads `DB_DATA_MOUNT`. Anyone who ran an `rc-v1.6.5` image with that file and a host data folder must move the data into the volumes or start fresh (#559).
- `alembic upgrade` now works from a host checkout without setting `PYTHONPATH` (#555). Inside the containers nothing changes: the added path is `/app`, which `PYTHONPATH` already gave.
- **The runtime image no longer contains Chromium, chromedriver or Playwright's browser.** Production code never used them. Anything that ran browser tests inside the `runtime` image must build `--target test` instead. The development `docker-compose.yml`, CI's integration tests and Demo E2E already do. `docker-compose.prod.yml` and the Azure pipeline scripts still build `runtime`.
- To run a release without building the Python image, use `docker-compose.hub.yml` with `EVIDENCELAB_VERSION` set. It needs `API_SECRET_KEY`, `AUTH_SECRET_KEY`, `POSTGRES_PASSWORD` and `REACT_APP_API_KEY` (which may be empty when sign-in is on); see the new docs page. Existing deployments that build from source need no change.
- Rebuild the `api`, `mcp` and `pipeline` images if you build from source, to pick up the smaller runtime image.

## [1.6.4] - 2026-10-27

Evidence Lab v1.6.4 is a **team** release for Brief. Templates now carry the research prompt, voice & tone profile and length for each heading and for the brief as a whole, and templates and voice & tone profiles can be shared with people and groups, so a team lead can give a team one complete, consistent starting point. Administrators also get a **citation check** that fact-checks a finished brief, sentence by sentence, against the sources it cites, and an **All Briefs** view of every brief in the system, and they can now **edit and regenerate document summaries** in the Documents Library, one at a time or many in a queue, with a new **single prompt** summary mode alongside map reduce, and export a page of the Documents Library to Excel. Top-level headings are now written as short introductions to their sub-headings, and two saving bugs are fixed: a section could finish on screen but not be saved, and opening then closing a brief could duplicate it. Under the hood the API stops serialising itself: a slow request no longer holds the event loop, so the rest of the application keeps responding while it runs. The pipeline is hardened against the three failure modes that stopped a 13,000-document refresh on a 48 GB machine: it waits as long as a throttled model provider asks, stops itself before a full data disk turns every remaining document into a failure, and kills a parser worker that balloons past a memory cap instead of letting one document take the machine down; scanned reports are now actually OCR'd rather than slipping past the fallback; and in the Documents Library, sorting by a column works again, a wide table shows scroll chevrons, and the list loads once instead of twice. Evaluation runs now start from the search page's own defaults and record the configuration they ran with, so a run reproduces what users see and two runs can be compared, and Heatmapper query cells on a Google Vertex combo load again instead of failing on one oversized reranking request.

### Brief
- **Templates keep prompts, not just headings.** Each heading can carry a research prompt (the guidance typed in a section's Research panel), a voice & tone profile and a length target, and a template keeps a whole-brief prompt, default voice and default length. **Save as Template** carries all of these from the brief, behind an **Include prompts and settings** switch; the template editor gains a **Prompt** control per heading and templates can now be edited; starting a brief from a template fills in the brief prompt, voice and length in the New brief dialog and starts each section with its heading's prompt, voice and length (#504)
- **Share templates and voice & tone profiles** with a person (by email) or a group (by name), as briefs are shared. Sharing is use-only and live: recipients find them in their Templates and Voice & tone tabs, marked *Shared by* the owner, and in every picker; they can use them or **Copy** them into their own editable copy, while only the owner edits, deletes or shares the original, and owner edits reach recipients (#504)
- **Voices go with a shared template.** Sharing a template also shares the voice & tone profiles it uses that its owner owns, with the same people and groups, and a voice added to a shared template later reaches them too. Voices owned by someone else are not passed on, and stopping a template share leaves its voices shared (#504)
- A brief, section or template that names a voice the user can no longer see (unshared or deleted) shows it as **Unavailable voice & tone profile**, and the Research panel says the section is written without a voice, instead of dropping it silently (#504)
- Fixed a brief's whole-brief prompt not being saved: it applied to research only until the brief was reopened, and could carry over into the next brief. It is now saved with the brief (#504)
- Fixed the Share dialog's suggestions being clipped at the dialog's edge, so a group lower in the list could be seen but not picked. Choosing a suggestion now shares with it straight away, and the arrow keys and Enter pick one (#504)
- Brief Central cards share one layout: a details line, a full-width **Open Brief** or **Use Template**, and equal-width Edit / Share / Copy / **Delete** beneath (Delete replaces the ×) (#504)
- **All Briefs (Admin).** Administrators get a new Brief Central tab listing every brief in the system with its owner's name and email, and a search box that filters by brief name or user. **Open Brief** opens any brief read-only and **Copy** puts a copy in the administrator's own Saved Briefs. Administrators still cannot edit, share or delete other people's briefs, and opening or copying a brief they neither own nor were sent is recorded in the audit log (`brief_admin_viewed`, `brief_admin_copied`) (#509)
- **Top-level headings are written as introductions.** A heading with sub-headings is now written as one short introduction to them (about 120 words by default, never longer than the brief's own length): no headings of its own, and none of the findings that belong under its sub-headings. A whole-brief run writes the sub-sections first so the introduction can point to them. An introduction that still comes back with headings is researched again once; if it still has them it is kept, with a warning on the section and a note in its Log. This applies to Research, AI Regenerate, AI Get Updates and AI Edit (#506)
- Fixed a researched section sometimes showing on screen but not being saved: a save requested while the saved-brief list was refreshing, or behind a failed save, was dropped (#507)
- Fixed opening a brief and closing it again sometimes leaving a duplicate in Saved Briefs, or writing one brief's content into another opened straight after. Every save now goes to its own brief, and opening a brief no longer saves it when nothing has changed (#508)
- **Copy a brief shared with you.** Shared with me cards gain **Copy**, which puts a private, editable copy in your own Saved Briefs; anyone who can open a brief (its owner, a person or group it is shared with, or an administrator) can copy it. Shared with me and All Briefs (Admin) cards now share one layout: **Open Brief** then **Copy**, with only the details line differing (#525)
- **Choose where Word export links point.** Under the References grouping checkboxes, **Word links to** offers **Source document** (the default: each document's own PDF or report page) or **Evidence Lab** (its copy in Evidence Lab); both open at the cited page. A document with no address of its own now links to its copy in Evidence Lab, instead of a link that opened the Search page; this also applies to the search results export (#526)

### Document summaries
- **Edit or regenerate a summary in the app.** Clicking a summary in the Documents Library opens it; administrators get **Edit** and **Regenerate with AI**, choosing the mode, which sections' text to summarise (each with its size) and the prompt. The new summary opens for review and nothing is saved until **Save** (#523)
- **Regenerate many at once.** Tick documents (ticks are kept across pages) and **Regenerate summaries (N)**: the documents are queued and run one at a time, each saved as soon as it is ready, with per-document progress, failures listed with their reason, and **Stop** (#523)
- **Single prompt mode.** `summarize.mode` can be `map_reduce` (the default, as before) or `single_prompt`, which sends all the chosen text to the model in one call. The prompt is counted in tokens by the model first and stops with both numbers if it is larger than `summarize.single_prompt_context_window` (default 1,048,576, Gemini 2.5 Flash's input limit); models that cannot count their tokens exactly (Hugging Face) cannot be used for it. A whole 1.7M-character report measured 546k Gemini tokens and summarised in one call (#523)
- **Provenance.** Every summary shows how, when and by whom it was made, for example *Written by the pipeline · …* or *Regenerated with AI (single prompt) by a.person@example.org · …*, in the table and the open summary (#523)
- **Team defaults** for the mode, sections and prompt, on a new **Document Summaries** tab in Group Settings; they apply only to summaries made in the app, never to the pipeline (#523)
- Saves are recorded in the audit log (`document_summary_updated`), and **reprocessing keeps a summary set in the app** unless you choose to replace it (#523)
- The summary prompt is now its own file, `prompts/summary_instructions.j2`, shared by the pipeline and the app; the pipeline's prompts are unchanged byte for byte (#523)

### Admin
- **Choose how many documents a page shows** in the Documents Library: **Per page** beside the page buttons offers 5, 10 (the default), 50 or 100, and is kept in the link (`page_size`). Changing it reloads the table even on the first page (#524)
- **Export to Excel** in the Documents Library exports the page on screen, in its sort and filter order, so **Per page** decides how many rows. It holds what the table only links to or previews: the whole AI summary, the table of contents, the full document record as JSON, and a column per tag taxonomy with each tag's code, name and the model's reason. Status logs, the processing timeline and chunks are left out, and cells are cut at Excel's 32,767-character limit. The table now lines up with the Documents Library heading (#531)
- **The UI starts on the model combo `config.json` marks as the default** (`"default": true` in `ui_model_combos`), as the API, MCP and A2A already did; before, it started on whichever combo came first in the file. With no combo marked, it still starts on the first (#530)
- **Group Settings is split into tabs** (Search Settings, Content Settings, Search AI Summary, Brief, Document Summaries, Features & Tabs, Appearance) instead of one long page; **Save Settings** saves every tab. The search-results "AI Summary" section is renamed **Search AI Summary** (#523)
- **Sorting the Documents Library works again.** Clicking a column header updated the sort state and nothing happened, because the hook that reloads the list did not count the sort field or direction among its inputs. A new ordering now reloads from page 1, as a new filter does (#540)
- **Scroll chevrons on the Documents Library table.** The table is 2,180 px wide with no cue that it scrolls sideways: a right chevron now sits at the vertical middle of the visible table whenever it overflows, a left one appears once you have scrolled, each click moves 80% of the visible width, and both disappear when there is nothing further that way. They are real buttons in the brand colours, so they work from the keyboard (#540)
- The Documents Library loaded its list twice on every visit (three times in development): the title-search debounce fired 500 ms after mount even though nothing had been typed. It now fires only when the search text actually changes (#541)

### Evaluation
- Added a **Brief citation check** to the admin Evaluation Harness, on a new **Testing (Brief)** tab. For every cited sentence of a brief, an LLM judge (the summarisation model of the selected combo) sees the sentence and the exact excerpts it cites and rules supported, partially supported, unsupported or cannot assess, quoting the words it relied on; each quote is then verified against the excerpt, and anything not fully supported is flagged. The result page has summary tiles, a filterable passages table with drill-down to the judge's reasoning and the cited excerpts, citation links into the document preview, and **Download Excel** with the review workbook. This replaces the citation fidelity notebook for reviewers (#503)

- In the citation check's results, the section filter and passage search sit at the same height as the result toggles, each passage row shows a caret and a tooltip to say it opens, and a cited source's title is left-aligned like the excerpt beneath it (#529)
- Administrators can check **every** brief in Admin → Testing (Brief), not only their own and ones shared with them; the scope toggle becomes All / Mine / Shared with me / Other users, and the Owner column identifies whose brief it is (#522)
- **Evaluation runs start from the search page's defaults.** AI-summary evaluations could fail cases that pass on the Search page for the same query: the harness started from the bare `/search` route defaults (dense weight 0.5, no minimum chunk size, no field boosts, the combo's temperature) while the UI starts from its own defaults before applying a group's settings, and the combo's `rerank_model_page_size` was not carried into the run. A backend twin of the frontend defaults now sits under every run (system defaults, then combo, then group, then the case's own parameters), a test parses the TypeScript literal so the two cannot drift, and the rerank cap is applied. Pass rates of existing experiments will shift (#533)
- **A reranker outage is a warning, not a content failure.** When the Vertex reranker was transiently unavailable the search fell back to the unranked order with only a log line, so a short outage read as consecutive failures; the fallback is now recorded as a warning on the case, shown in the row and the expanded case, and the case is still judged (#533)
- **Every run records its configuration.** Each run stores the resolved models, group and settings it executed with (`test_runs.config`); the run card shows a one-line headline (combo · group · summary model · reranker) and how many settings changed since the previous run, and expands to list everything grouped into Models, Group, Search and Summary with the changes highlighted. Older runs show "Configuration not recorded" (#533)

### API & Performance
- **Heatmapper query cells load again on Google Vertex.** A query-mode cell is the largest request the app makes (only the column filter, `limit=1000`, 5,000 chunks with wide search) and the production Google Vertex combo sets no `rerank_model_page_size`, so every candidate went to the Vertex Ranking API in one request, which Google rejected, and the grid reported "N of M grid cells failed to load". The shared Vertex reranker now scores documents in slices of `VERTEX_RERANK_BATCH_SIZE` (200 by default; the API's ceiling is 1,000), never sends a record with empty content, and logs a rejected batch's size before raising. Up to 200 candidates the request is unchanged, so the Search tab, Assistant, Brief, MCP and A2A send what they sent before (#534)
- The API no longer stalls every request behind a slow one. It runs a single uvicorn worker, and twelve routes performed their Postgres and Qdrant work directly on the event loop, so one expensive request held the whole process: with eight heavy requests in flight a trivial request took about **4 seconds** and only one completed at all; it now takes about **125 ms** and the API keeps serving throughout. Routes with nothing to await are declared `def` so FastAPI runs them in its threadpool, the rest hand their blocking section to `run_in_threadpool()`, and a test fails the build if an `async` route goes back to calling a synchronous client inline (#527)
- **Serving a PDF streams it** instead of reading the whole file into memory on the event loop, and a missing file no longer reports the server path it looked in (#527)
- **The Postgres connection pool is now thread-safe and sized for concurrency.** It used psycopg2's `SimpleConnectionPool`, documented as unusable across threads, fixed at one kept connection and five in total — which both capped concurrent queries at five and closed every returned connection past the first, reconnecting per request under load. It is now a `ThreadedConnectionPool` sized by `POSTGRES_POOL_MIN`/`POSTGRES_POOL_MAX` (#527)
- **A hosted reranker no longer runs one search at a time.** The limit that protects local reranking — which loads a model into the API process — also covered the Azure Foundry and Google Vertex calls, which are ordinary HTTP requests, so deployments reranking remotely served reranked searches strictly one after another. Hosted rerankers now have their own limit, `MAX_CONCURRENT_REMOTE_RERANKS` (#527)
- Fixed `docker-compose.yml` pinning `MAX_CONCURRENT_SEARCHES` to the old default of 2. A compose `environment:` entry overrides `env_file`, so the pinned value reached every container and changing the default in the application had no effect for anyone running through compose. The entry is removed rather than updated — the service already reads `.env` — so the application holds the only copy of the default, and tests now fail if the application, `.env.example` and a compose file disagree about any of these settings (#528)
- `MAX_CONCURRENT_SEARCHES` now defaults to 8 rather than 2, the async database pool is sized from the environment, and `PRELOAD_RERANK_MODEL` lets a deployment that reranks through a hosted service stop holding a local reranker in memory for the life of the process (#527)

### Pipeline
- **A throttled model call now waits as long as the provider asks.** The LLM retry wrapper allowed 3 attempts with 1 s then 2 s of backoff — about three seconds of patience — and ignored the `Retry-After` header that Azure sends with HTTP 429, so a transient throttle became a permanently failed document: on one run 76% of calls were throttled and 0 of 44 documents completed. It now honours `Retry-After` (and `retry-after-ms`), backs off exponentially with jitter so many workers throttled at once do not re-collide, and allows 5 attempts by default; `LLM_MAX_RETRIES`, `LLM_RETRY_BASE_DELAY_SECONDS` and `LLM_RETRY_MAX_DELAY_SECONDS` raise the budget for bulk ingestion, where a throttled call should slow the run down rather than drop a document (#535)
- **One Postgres pool per process.** `PostgresClient` is built in six places inside one pipeline worker and each built its own pool, so the idle floor was six times `POSTGRES_POOL_MIN` per process: a `--workers 7` run held 64–68 connections, exhausted a stock `max_connections=100` server and failed documents with `too many clients already`. Pools are now shared per process and data source (keyed by pid, so a forked Celery child never reuses its parent's sockets); the same run holds 32 (#536)
- **The run stops itself when the data disk fills.** Before, every remaining document failed one by one with `No space left on device` and was marked `parse_failed` as if the document were bad — 30 were, before anyone noticed the disk was at 100%. Free space at the data directory is now checked before the workers start and after every document, and the run stops below `PIPELINE_MIN_FREE_DISK_MB` (5 GB by default); a worker that actually hits ENOSPC stops it immediately. The CLI exits with status 2 and names the path and the recovery command (#537)
- **A worker that balloons past a memory cap is killed and its document failed, and the run continues.** Measured: one 237-page PDF drove a worker from ~5 GB to 42 GB inside the parser, silent in the log, while an ordinary 190-page document peaked at 5.8 GB; seven such workers kernel-panicked a 48 GB machine twice in a day. The orchestrator now measures every worker every 5 s using the figure Activity Monitor shows (`phys_footprint` on macOS, where RSS understates a ballooning worker 17-fold; RSS on Linux), and above `PIPELINE_MAX_WORKER_MEMORY_MB` (12 GB by default) fails that document with the measured figure in the reason and kills the worker. Each worker's process title shows the document it is on, so `ps` tells you what a large worker is doing (#539)
- **Scanned reports are now actually OCR'd.** The OCR fallback retried a parse only when it yielded fewer than 10 words in total; a scan with a text cover page parses to a few hundred words across many pages, cleared that floor and summarised to nothing (measured: 80 pages → 208 words). It now also retries below `ocr_fallback_min_words_per_page` (25 by default; real documents run to hundreds per page). On the same batch, 99 of 115 retries produced real text, 74 of them over 5,000 words. Also fixed: the config dict handed to a parse subprocess carried `ocr_fallback` but the constructor did not accept it, so with the fallback on every subprocess parse would have died on construction (#543)

### Models
- **The Hugging Face models move to Qwen3 235B.** The Huggingface combo, the World Bank and UN Mandates data sources and the demo's Hugging Face option now use `Qwen/Qwen3-235B-A22B-Instruct-2507` through the scaleway provider, in place of Qwen2.5-72B. novita stopped serving Qwen2.5-72B, and the one remaining provider the app can reach allowed only two requests at once and, in the demo, took 1 to 4 minutes per summary call and then failed to return a readable response. On scaleway, Qwen3 235B answered a short request in under a second and handled 12 requests at once (#532)
- Fixed the `inference_provider` set on a Hugging Face model being ignored, so Hugging Face chose the provider itself and moved to another when the configured one stopped serving the model. The configured provider is now always used, and a provider that stops serving the model fails with its own error (#532)
- The UN Humanitarian Evaluation Reports data source summarises and tags with `gpt-4.1-mini` on Azure Foundry, the model of the default Azure Foundry combo (#532)
- The demo makes the combo for the provider it set up the default, so search, the research assistant, MCP and A2A all use a provider the demo user has keys for (#532)

### Documentation
- A new admin page, **Performance & Scaling**, covering the settings that control how much work the API does at once, the connection pools and the reranker preload: what each one defaults to, how to budget pool sizes against the database server's `max_connections`, how to tell a stalled API from a merely busy one, and why adding uvicorn workers multiplies every rate limit rather than speeding things up (#528)
- The Brief guide covers prompts in templates, sharing templates and voices, the signed-in New brief dialog and the section and whole-brief AI tools (AI Edit, AI Get Updates, the Log with Keep/Reject Edits, AI Regenerate All, Stop). The docs viewer now gives level-4 headings ids, so in-page links to them resolve (#504)
- The Brief guide explains introductions and their settings (#506, #510) and the All Briefs tab, and the user administration guide covers administrators' access to every brief and its audit events (#509)
- The Brief guide covers copying shared briefs (#525) and where Word links point (#526); the system monitoring page covers the page size (#524) and Excel export (#531)
- The pipeline configuration page explains how to choose the combo users start on, and that hiding the Models picker is a branding change rather than a setting (#530)
- The pipeline configuration page explains `inference_provider`, and the architecture diagrams name Qwen3 235B (#532)
- A new admin page, **Document Summaries**, with screenshots; the pipeline configuration, group settings, system monitoring and README pages cover summary modes, the tabs and the new settings (#523)
- The Performance & Scaling page gains **LLM rate limits and retries** (the retry variables, the bulk-ingestion profile, and why retries cannot rescue a run whose `--workers` × `llm_workers` exceeds the deployment's quota) and a connection budget that counts processes: a `--workers N` run is N + 1 processes holding pools alongside the API (#535, #536)
- The pipeline configuration page covers **stopping when the data disk fills**, **capping a worker's memory**, the per-page OCR threshold, and the difference between the `ocr_fallback` setting and the `--ocr-fallback` flag, whose collector also re-queues every failed document (#537, #539, #543)
- The Evaluation Harness page describes the defaults a run starts from, the reranker warning and the run configuration panel (#533); the Performance & Scaling page and `.env.example` cover `VERTEX_RERANK_BATCH_SIZE` (#534)

### Dependencies
- CI uses `actions/upload-artifact` v7 for the coverage and SBOM uploads (#521)
- CI's integration tests run the pipeline on Azure Foundry instead of a shared Hugging Face provider that was refusing parallel requests, and Demo E2E now runs on both the Azure and the Hugging Face demo options (#532)
- fastembed 0.8.1 (#515), watchdog 4.0.2 (#512), types-requests 2.33.0 (#516), yaml 2.9.1 (#520), @playwright/test 1.63.0 (#519), @typescript-eslint/parser 8.70.1 (#518), @testing-library/dom 10.4.2 (#517), @types/node 25.9.8 (#514)
- `torch`, `torchvision`, `numpy` and `requests-toolbelt` had no version in `requirements.txt`, so every fresh install took whatever was newest (a host venv had drifted five minor versions of torch from the image). They are pinned to what the image resolves — `torch==2.14.1`, `torchvision==0.29.1`, `numpy==2.3.5`, `requests-toolbelt==1.0.0` — and `psutil==7.2.2` is pinned now that the pipeline depends on it directly (#538, #539)
- langchain-google-vertexai 3.2.4 or later (#513)

### Upgrade Notes
- **Database migrations apply automatically on deploy.** This release adds `0034_add_brief_citation_checks` (the citation check's results) and `0035_share_templates_voices` (two share tables, and prompt, voice and length columns on `brief_templates`). Two further migrations both revise `0035`: `0036_add_test_run_config` (#533) and `0036_convert_brief_citations`; `0037_merge_heads_1_6_4` joins them into one head, since with two heads `alembic upgrade head` refused to run and the API container could not start. A unit test now fails the build if the migration graph ever has more than one head again.
- **New optional `config.json` setting** `application.brief.introductions`, with `target_words` (the default introduction length) and `heading_retries` (how many times an introduction that comes back with headings is re-run); see the repository `config.json`. Deployments that keep their own `config.json` (for example the WFP config repository) need no change: if the setting or either value is left out, 120 words and 1 re-run are used. A value that is present but not a whole number in range stops the UI at startup with an error naming it (#506, #510)
- **`config.json`: Hugging Face model change.** The `qwen2.5-72b-instruct` entry in `supported_llms` is replaced by `qwen3-235b-instruct` (`Qwen/Qwen3-235B-A22B-Instruct-2507`, provider `scaleway`). A deployment that keeps its own `config.json` and uses the Hugging Face combo or Qwen2.5-72B in a data source should make the same change: novita no longer serves Qwen2.5-72B, and with `inference_provider` now honoured a dead provider fails rather than being swapped silently. Deployments on Azure Foundry or Google Vertex are unaffected (#532)
- **New optional `summarize` settings** per data source: `mode` (`map_reduce` by default), `single_prompt_context_window` (1,048,576 tokens by default) and `section_types` (every section type by default). Existing configs need no change (#523)
- Document summary changes need no migration: team defaults live in the groups' existing `search_settings` and the summary's provenance in each document's existing `sys_data` (#523)
- **New optional environment variables**, all with defaults that preserve current behaviour — see `.env.example`:
  - `POSTGRES_POOL_MIN` (4) and `POSTGRES_POOL_MAX` (16) — the synchronous Postgres pool, per data source. It raises rather than queueing when empty, so `POSTGRES_POOL_MAX` must cover the request concurrency the API serves, and `POSTGRES_POOL_MAX` x (data sources in use) must stay under the server's `max_connections`.
  - `AUTH_DB_POOL_SIZE` (10) and `AUTH_DB_MAX_OVERFLOW` (20) — the async database pool, which queues rather than failing.
  - `MAX_CONCURRENT_REMOTE_RERANKS` (8) — concurrent hosted-reranker calls, separate from the local limit.
  - `PRELOAD_RERANK_MODEL` (`true`) — set it to `false` where reranking is done by a hosted service, so a local reranker is not held in memory for the life of the process.
- **Changed default:** `MAX_CONCURRENT_SEARCHES` is now 8, previously 2 (and `.env.example` previously suggested 10; all three now agree). Lower it for deployments that run embedding or reranking models inside the API process.
- **Do not raise the uvicorn worker count to go faster.** Both rate limiters keep their counters in process memory, so N workers multiply every configured limit by N, including the authentication brute-force limit. Shared storage for that state is a prerequisite (#527).
- **More new optional environment variables**, all with defaults — see `.env.example`:
  - `LLM_MAX_RETRIES` (5), `LLM_RETRY_BASE_DELAY_SECONDS` (1), `LLM_RETRY_MAX_DELAY_SECONDS` (30) — the LLM retry budget; a 429's `Retry-After` is always honoured, clamped to the max delay. Raise them for bulk ingestion (#535)
  - `PIPELINE_MIN_FREE_DISK_MB` (5120) — the run stops below this much free space at the data directory; `0` turns the floor off (#537)
  - `PIPELINE_MAX_WORKER_MEMORY_MB` (12288) — a pipeline worker above this is killed and its document failed; `0` turns the cap off; parallel runs only (#539)
  - `VERTEX_RERANK_BATCH_SIZE` (200) — how many documents one Google Vertex ranking request carries; a value that is not a whole number from 1 to 1000 stops the API at start (#534)
- **`POSTGRES_POOL_MIN`/`POSTGRES_POOL_MAX` now mean what they say.** There is one pool per process per data source, so the budget is `POSTGRES_POOL_MAX` × data sources × processes talking to the database; a `--workers N` pipeline run is N + 1 processes beside the API. Previously each client object held its own pool, so the real floor was several times `POSTGRES_POOL_MIN` (#536)
- **New optional `pipeline.parse` setting** `ocr_fallback_min_words_per_page` (25). With `ocr_fallback`, a parse under this many words per page is retried with OCR; `0` keeps only the absolute 10-word floor (#543)
- After a run that stopped on a full disk or killed a worker for memory, re-queue the interrupted documents with `scripts/pipeline/reset_failed_statuses.py --data-source <name> --include-stuck` (#537, #539)
- No new Python or npm dependencies (the versions above are updates and `psutil` was already installed transitively). Rebuild the `api`, `pipeline` and `ui` images.
- Existing templates keep working and simply have no prompts; open one with **Edit** to add them.

## [1.6.3] - 2026-09-24

Evidence Lab v1.6.3 is a documentation patch on v1.6.2. Every link in the documentation now works wherever the docs are read, on GitHub as well as in the application's docs viewer; the Content Moderation page's link to the content policy, which failed on GitHub, was the case that surfaced it.

### Documentation
- Links in `docs/` are now plain relative links, as GitHub renders them (`pipeline-configuration.md`, `../overview/terms.md#content-policy`, `../images/...`, `../../scripts/...`), in place of application routes such as `/terms` and paths rooted at `/docs/`. The in-app docs viewer resolves those links against the page being shown, follows a heading anchor once the target page has rendered, sends repository files to GitHub, and the Privacy and Terms tabs map page links to their own routes. A test walks the whole docs tree and fails on any app-route, `/docs/`-rooted or release-pinned link and on any target that does not exist; it removed one screenshot reference on the Brief page whose image was never added. The rule is recorded in CONTRIBUTING.md (#500)

### Upgrade Notes
- No migrations, `config.json` keys or environment variables change. Rebuild the `ui` image to pick up the corrected docs and viewer.

## [1.6.2] - 2026-09-24

Evidence Lab v1.6.2 is a **Brief** release: sections can be written to a **length target** that is enforced rather than merely requested, citations can be grouped **one number per document** with the numbering flowing through the prose and the Word export, and the Word export now mirrors the on-screen References exactly and shows each document's year. Heatmapper and Search filters now do what the filter panel says, and large grids no longer fail on rate limits. Every optional third-party service is now switchable and has an open alternative: translation can run on LibreTranslate or the deployment's own LLM, LLM tracing can go to OpenTelemetry instead of LangSmith, and web analytics loads from a provider module. Administrators can now **hide a document** from the whole platform when it breaches the new content policy, and the Terms and Privacy pages carry an explicit content policy and a GDPR statement. Under the hood, large API responses are compressed without stalling event streams, the API image stops downgrading FastAPI, and the pipeline scanner is safe to re-run over refreshed data. The pipeline also stops losing Word documents: every `.doc` and `.docx` was being indexed with no text and still recorded as indexed, so it answered no search while looking perfectly healthy.

### Brief
- Added **Section length**: choose Short (~150), Standard (~350) or Long (~700) words per section, a custom count, or no target — on the start screen and the New-brief modal, for the whole brief in **AI Regenerate All**, or per section in its research panel; the target is saved with the brief and can be set as a team default. The research prompt asks for that length in place of its "at least 3-4 paragraphs" default, the model's output limit rises to fit long targets, and a section that comes back more than a quarter over its target is condensed with an AI edit that keeps every citation; each section shows its word count and the brief its total (#478)
- Added **Group by document (single per document)** above the References list, giving each document one citation number and no page numbers, with the inline `[n]` markers renumbered to match; the existing toggle is renamed **Group by document (multiple per document)**. Clicking a document-level reference opens its first cited passage, and hovering an inline number still shows the passage behind that claim (#477)
- **Export to Word** now writes a single References section laid out per the on-screen grouping — previously the document carried two — and the grouped rows read exactly as on screen (`Title, [1] p. 26, [2] p. 40`, each number and page linked to its cited page) (#477)
- The start screen's three action buttons share one line and wrap cleanly on narrow windows instead of stranding **Load a saved brief** on the right (#477)
- **Export to Word** adds each cited document's publication year after its title in the References list, in all three layouts (`1. Title, 2021, p.26`); the year is looked up once per document from the brief's own data source, and a document that cannot be resolved is exported without one (#481)

### Search & Heatmapper
- Fixed Heatmapper and Search filters that did not behave as the filter panel suggested: a language filter matching no documents now returns nothing instead of everything, region and multi-select filters in attribute mode match `"; "`-joined multi-valued payloads and comma-containing titles, multi-valued country/theme payloads are expanded so a Kenya filter finds every Kenya document, **Clear filters** and the mobile badge use the heatmap's own state, and the sensitivity cutoff is pinned once set so filter-only re-runs keep the same threshold and excluded documents really empty their cells; narrowing a taxonomy axis (for example SDGs) to a few values now reduces the grid (#479)
- Fixed Heatmapper cells failing to load: the multi-value filter expansion no longer 500s on sources whose filter fields have no Qdrant payload index (it reads the collection's payload schema once per request), rate-limited (429) and transient gateway (502/503/504) cell requests are retried honouring the new `Retry-After` header, the failure message says how many cells failed and why, and document-level filter resolution runs in the threadpool so parallel cells no longer stall other requests (#482)

### Optional third-party services
- **Translation provider is configurable.** Search-result, AI-summary and document translation goes through a `TranslationProvider` interface chosen by `TRANSLATION_PROVIDER`: `google` (the previous behaviour, still the default), `libretranslate` (a self-hosted LibreTranslate server), `llm` (the deployment's own configured model, with a new `translate_system.j2` prompt) or `off` (translate endpoints answer 501). Reference protection and chunking are shared by every provider and now run in the threadpool instead of blocking the event loop (#485)
- **LLM tracing goes through a project-owned recorder.** `utils/tracing.py` replaces the direct LangSmith wiring: `TRACING_PROVIDER` selects `none`, `langsmith` (hosted or self-hosted) or `opentelemetry` (spans over OTLP/HTTP to any collector, with one span per LLM call carrying model, run id and token counts). Trace links are built through the SDK's public API instead of a private method, the `user_activity.langsmith_trace_url` column is renamed `trace_url` (migration `0033`), and the link is now recorded on the activity row with the call's usage (#486)
- **Web analytics loads from a provider module.** The Google Analytics loader moves out of `index.html` into `ui/frontend/src/utils/analytics.ts` behind an `AnalyticsProvider` interface, so the Content-Security-Policy needs no inline-script hash; accepting the cookie banner loads analytics in place instead of reloading the page, and the Privacy page gains an **Enable tracking** link for visitors who declined (#489)
- New admin docs page **Optional Third-Party Services** (in the in-app docs sidebar) lists each optional external service, how to turn it off, and its open alternative (#485, #486)

### Content moderation, Terms & Privacy
- **Hide a document.** Superusers see a **Moderation** column in the Documents Library with a Hide/Restore button; hiding asks for a reason and removes the document from Search, Document Search, title search, facet counts, the AI summary, the Research Assistant, Brief, Map cells and the MCP/A2A servers, and makes its document, PDF, thumbnail, chunk and highlight endpoints answer 404, while keeping it in the library (marked **hidden**) so it can be restored. Every action is written to the audit log with the reason and acting administrator. `POST /moderation/documents/{doc_id}/hidden` and `GET /moderation/documents/hidden` (superuser only) expose the same, and `scripts/pipeline/hide_document.py` gives deployments without the user module the same mechanism (#492)
- The Terms of Service gain a **Content policy** defining prohibited content, the two reporting routes (a one-star rating with the reason in the comment, or the Feedback button for visitors without an account; and email) and how reports are triaged and acted on (#491)
- The Privacy Policy gains a **GDPR compliance** section: data controller, legal basis per processing purpose, retention, data-subject rights including complaint to a supervisory authority, international transfers and safeguards (#490)
- **Deployment facts in the legal pages are configuration, not text.** The operator name and address, hosting region, public site URL and contact email are set with `REACT_APP_OPERATOR_NAME`, `REACT_APP_OPERATOR_ADDRESS`, `REACT_APP_HOSTING_REGION`, `REACT_APP_SITE_URL` and `REACT_APP_CONTACT_EMAIL` and substituted into the Privacy Policy and Terms when they render; unset values fall back to the evidencelab.ai reference deployment (Astrobagel, the United States). **Content Moderation** becomes its own admin docs page with a report-handling checklist, and the README gains a "Deployment settings" table (#495)
- The same deployment facts now reach every other place the app named its operator: the About, Technical Info and Data Sources pages, the Connecting to AI Platforms page (its MCP and A2A endpoint URLs are built from the site URL), the Contact dialog, and the deep links in the Word export of search results, which previously pointed at evidencelab.ai whatever the deployment. The docs sources carry `{{OPERATOR}}`, `{{SITE_URL}}`, `{{CONTACT_EMAIL_LINK}}` placeholders instead of literal values (#496)
- The Customization & Branding admin page names its deployment-facts section for everything it covers (operator, contact, site URL and hosting region) and tabulates each variable with its default (#497)

### API & Deployment
- Large API responses are gzipped by a selective ASGI middleware that leaves `text/event-stream` and already-encoded responses untouched and flushes streamed files per chunk, so the assistant and AI-summary streams keep flowing; compression runs in the threadpool so the event loop keeps serving other requests. Settable with `API_GZIP_ENABLED`, `API_GZIP_MIN_BYTES` and `API_GZIP_LEVEL` (#476)
- Aligned the backend requirement pins with the root file so the API image no longer downgrades FastAPI on build (the image now runs FastAPI 0.135.1, uvicorn 0.49.0, SQLAlchemy 2.0.49, Starlette 1.6.0, the versions CI tests), with a test that fails if a package pinned in both files ever differs again (#476)

### Pipeline
- Re-scanning a data source whose documents have changed is now safe: an existing document's metadata is merged into its point instead of replacing it (keeping the document embedding, tags and duplicate flag), metadata changes propagate to every chunk's search payload, and a changed file has its chunks removed and its status reset so it is parsed again (#475)
- Fixed Word documents being indexed with no text. Chunk post-processing rebuilt each chunk's text from its page elements, which are only built for provenance entries carrying a bounding box; a `.doc` or `.docx` has no page geometry, so the rebuild returned an empty string and discarded the text the chunker had produced, and the chunks then collapsed to one because de-duplication keys on page number and text. The chunker's text is now kept whenever the rebuild contributes nothing. A document that indexed zero chunks is also no longer recorded as `indexed` — it now fails, so it is visible and can be reprocessed instead of silently answering no search (#493)
- Pruning orphaned documents now deletes their chunks explicitly, and before the document, instead of relying on a database cascade that a table restored by other means may not have; a final pass also removes Qdrant points whose document is no longer in Postgres, which the Postgres-outward scan could not see (#487)
- `reset_failed_statuses.py` can now reset two further classes of stranded document: `--include-stuck` for documents left mid-stage by an interrupted run (`parsing`, `summarizing`, `tagging`, `indexing`), which no stage picks up again, and `--include-empty-indexed` for documents marked indexed with no chunks. Both are opt-in, because resetting mid-stage documents during an active run would pull work out from under it (#494)

### Tests
- The translation integration test imports `translate_text` from its new module again; since the provider port it had failed at collection, and because the CI step is non-blocking the two real-service tests had silently stopped running (#498)

### Contributor docs
- Forbade suppressing or demoting type and lint errors in tooling and dev-server configuration, not only in source (#477)
- Described the working data location generically: the source documents, parsed output and database storage live outside the repository on a disk of the maintainer's choosing, set through `DATA_MOUNT_PATH`, `DB_DATA_MOUNT` and `CACHE_MOUNT_PATH`, with guidance on filesystem choice and on sizing for parsed output rather than source documents. No machine-specific paths are named (#488)
- Added a contact address for reporting Code of Conduct violations, replacing the placeholder (#484)

### Upgrade Notes
- **Word documents already in a deployment need reprocessing.** The indexing fix (#493) applies when a document is next processed; it does not repair rows already written. Any `.doc` or `.docx` indexed before this release may hold no text and will answer no search. Find them with `python scripts/pipeline/reset_failed_statuses.py --data-source <name> --include-empty-indexed --dry-run`, then re-run without `--dry-run` to queue them, and run the pipeline. Run it only when no pipeline run is active.
- **Database migrations apply automatically on deploy.** This release adds `0033_rename_trace_url`, which renames `user_activity.langsmith_trace_url` to `trace_url` (values are kept).
- **`config.json`: new required key** `application.brief.target_words` with `presets`, `min`, `max` and `tolerance` (see the repository `config.json` for the values). The UI image still builds without it, but the app then stops at startup with a blank page and a console error naming the key, so deployments that maintain their own `config.json` must add the block before deploying this release.
- **New optional env vars** `API_GZIP_ENABLED` (default `true`), `API_GZIP_MIN_BYTES` (`1024`) and `API_GZIP_LEVEL` (`6`) — see `.env.example`. Deployments that added Starlette's `GZipMiddleware` locally should remove it, otherwise their event streams stay buffered until the stream closes.
- **API image dependency versions change on rebuild** (FastAPI 0.115.6 → 0.135.1, Starlette 0.41.3 → 1.6.0). No code changes are needed, but rebuild and smoke-test the API image rather than reusing a cached one.
- **New team default** under Admin → Group Settings → Brief: **Default section length**.
- **New optional env vars** (leave unset for the previous behaviour), all documented in `.env.example` and on the Optional Third-Party Services docs page:
  - Translation: `TRANSLATION_PROVIDER` (`google` default; `libretranslate`, `llm`, `off`), `LIBRETRANSLATE_URL`, `TRANSLATION_LLM_MODEL`, and a LibreTranslate key variable for servers that require one.
  - Tracing: `TRACING_PROVIDER` (`none`, `langsmith`, `opentelemetry`; unset keeps LangSmith when a LangSmith key is configured), `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `TRACE_URL_TEMPLATE`.
- **API:** the AI summary and assistant completion events now carry `trace_url`; `langsmith_trace_url` is still emitted alongside it for this release only and will be dropped in the next.
- **Content-Security-Policy:** `script-src` no longer contains an inline-script hash. Deployments that set their own `CSP_POLICY` can drop the `sha256-…` entry; the Google Analytics hosts remain in the default policy.
- **New Python dependencies:** `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http` (pinned in `requirements.txt`); rebuild the API and pipeline images.
- **Heatmapper rate limits:** check `RATE_LIMIT_SEARCH` in the production `.env`; with the compose default of `30/minute`, large grids complete but slowly, because each rate-limited cell now waits for the window to reset (#482).
- **Legal pages name the operator from the build:** set `REACT_APP_OPERATOR_NAME`, `REACT_APP_OPERATOR_ADDRESS`, `REACT_APP_HOSTING_REGION`, `REACT_APP_SITE_URL` and `REACT_APP_CONTACT_EMAIL` in `.env` and rebuild the `ui` image; a deployment that leaves them unset publishes Astrobagel as its data controller and the United States as its hosting region.
- **Hidden documents** use a new `sys_hidden` payload key on both Qdrant collections; the payload index for it is created the next time collections are initialised, and queries work without it. No database migration.

## [1.6.1] - 2026-09-06

Evidence Lab v1.6.1 turns **Brief** into a collaborative, server-side workspace — Brief Central with sharing, templates, voice & tone profiles, threaded comments, AI Edit / Get Updates and change diffs — and gives **Search** two new ways to read results: **Group by document** rows and **Wide Search**. It also adds the admin **TOC Validator**, config-driven evaluation-case filters, LLM token-usage tracking on every surface, and a set of auth, UI, translation and CI fixes.

### Brief
- Added **Brief Central**: server-side briefs with a landing page (My briefs, Shared with me, Templates, Voice & tone), viewer-only sharing by email or group, `/brief/<id>` deep links, templates saved from a brief, per-user voice & tone profiles applied at outline, research, regenerate and edit time, a live outline-generation panel, and responsive layout; anonymous users keep the local-only flow (#422)
- Added **threaded comments** anchored to the passage they discuss, open to everyone with access to the brief, with inline markers, a comments rail and per-reader show/hide; the share dialog now suggests matching people and groups (#436)
- Added per-section **AI Edit** and **AI Get Updates** (re-research restricted to sources published since the last run), a per-section **research log**, and a word-level **change diff** with Keep / Reject; **Regenerate All** and **Get All Recent Updates** on the toolbar (#401)
- Per-section research **instructions**, an inline Research panel, and a confirmation before **Regenerate All**; made citation highlights actually visible (backfill no longer starts with a null model, no longer cancels itself, runs 6 excerpts concurrently newest-section first, highlights on hover, runs only in the visible tab); footnote markers render as superscripts (#424)
- Per-claim citation snippets, so a source cited from several sentences shows the passage supporting each; stable `/brief/<id>` URLs across tab navigation (#423)
- **Export to Word** links citations to the source PDF or report URL and offers a **Footnotes on page** format alongside the References list (#420)

### Search
- Added **Group by document**: one collapsed row per document with its thumbnail, title, source, year and excerpt count; expand a row (or Expand all) to its excerpt cards, with the row's semantic highlights requested at once; **Sort by** Relevance (cumulative score) or Publication Date; a matching checkbox in the results header; the Word export gains a **Document List** of cited documents and a **Raw Search Results** table (#459)
- Added **Wide Search**: return a set number of documents with at most a few excerpts each, ranked by each document's best match (Qdrant grouped queries, hybrid fused at document level); applies to Search, Chat, Brief research and Map cells; **Max results per document** and **Number of documents** settable as team defaults (#458)
- Added result-count badges to the document carousel, and made the AI summary's result cap a setting (**Limit Results Used**, **Max results for summary**) with a **Response variability** (temperature) slider; in wide mode the summary is built from the best excerpt of each document first (#458)
- Added tooltips on the main navigation tabs and an explanation of what the organization result counts mean (#404)
- Fixed translation of long AI summaries: texts over Google Translate's 5000-character cap are translated in paragraph-sized pieces instead of silently coming back untranslated (#403)

### Map
- Added an × next to the Generate button to stop a heatmap run in progress (#457)

### Admin: TOC Validator, Evaluation & Usage
- Added the admin **TOC Validator** screen, which flags documents whose body sections carry types that Search excludes by default (#398)
- TOC Validator shows a **Human-approved** badge, lets admins approve from its own Contents modal, and reads the default-included section list from `config.json` (`application.search.default_included_section_types`), shared with Search (#437)
- Evaluation cases can be filtered by document title, country/region and publication year (#405), with the case builder driven by the datasource's filter configuration and the harness resolving the same filters as `/search` (#440)
- Evaluation AI-summary references now carry page numbers and match the on-screen References layout (#418)
- **LLM token-usage tracking** now covers evaluations, briefs, search drill-downs, semantic highlighting, MCP/A2A and the pipeline through server-side recording (migration `0032`), with per-run totals in the experiment view (#443)

### Auth & UI fixes
- Sign Out always works, even with a stale session or a dead connection (#402)
- Dropdown menus no longer swallow slow clicks: menus close on outside click instead of a 200 ms blur timer, keyboard users can tab into them, and always-on click diagnostics explain unusual presses in the console (#454)

### Deployment, Sync & CI
- Added `scripts/sync/repo/sync_repo_to_azure_devops.py` to mirror branches and tags to an Azure DevOps repository with git alone (#406)
- Moved the Hugging Face model combo and the demo to `Qwen/Qwen2.5-72B-Instruct` via novita after Together AI retired serverless access to the 7B model (#460)
- Fork pull requests skip the steps that need repository secrets (#462); the two Google Translate integration tests run in their own non-blocking CI step, so an outage of that free endpoint no longer blocks a merge (#466)
- Pointed Dependabot at `rc/v1.6.1` (#400); pinned `docx` to 9.6.1 so the production build compiles (#435), re-pinned it after a Dependabot bump undid the fix, and told Dependabot to leave it (#465)
- Documented the release flow as practised, with a production-image build on the checklist (#464)
- Dependency bumps: langchain 1.3.18 / langchain-core 1.6.1 / langchain-openai 1.6.0 / langchain-anthropic 1.7.0 / langgraph 1.2.11 (#441), langchain-community 0.4.2 (#428), aiosmtplib 5.1.2 for CVE-2026-55558 (#442), nltk 3.10.3 (#439), requests 2.34.2 (#448), beautifulsoup4 4.15.0 (#445), pymupdf 1.28.2 (#446), docling-hierarchical-pdf 0.1.8 (#449), fastapi-users 15.0.5 (#450), psycopg2-binary 2.9.12 (#426), mcp ≥1.29.0 (#425), axios 1.20.0 (#434, #452), docx 9.7.1 (#429, #453), yaml 2.9.0 (#433), @playwright/test 1.62.1 (#432), @testing-library/react 16.3.3 (#447), @types/node 25.9.5 (#431), @typescript-eslint/parser 8.68.0 (#451), actions/setup-node v7 (#407), actions/setup-python v7 (#414), hadolint-action 3.5.0 (#427, #444)

### Upgrade Notes
- **Database migrations apply automatically on deploy.** The API container runs `alembic upgrade head` on startup, so redeploying picks up this release's migrations (`0030_add_brief_central`, `0031_add_brief_comments`, `0032_add_eval_token_usage`).
- **Briefs move to the server.** On first login after the upgrade, a user's locally stored briefs are migrated to the server once; anonymous use keeps the local flow.
- **`config.json`: new key** `application.search.default_included_section_types` (the seven current defaults) is read by Search and the TOC Validator. Deployments that maintain their own `config.json` should add it.
- **`config.json`: Hugging Face combo model change.** The `Huggingface` combo and the demo now use `Qwen/Qwen2.5-72B-Instruct` via the novita provider; the retired `qwen2.5-7b-instruct` entry is removed. Deployments on the Google Vertex or Azure combos are unaffected.
- **New optional env vars** (leave unset unless mirroring the repository): `AZURE_DEVOPS_REPO_URL`, `AZURE_DEVOPS_USERNAME`, `AZURE_DEVOPS_PASSWORD` — see `.env.example`.
- **New team defaults** under Admin → Group Settings: Wide Search and its two sizes, Group by document, and the AI Summary result cap and response-variability settings.

## [1.6.0] - 2026-07-21

Evidence Lab v1.6.0 is a feature release headlined by the new **Brief** tab — a header-driven deep-research document builder — and an admin **Testing** harness for evaluating Search and AI-Summary quality with LLM-judge experiments. It also adds exact in-document PDF search, Docker-native deployment branding, per-group feature-tab toggles, and a long list of search, heatmapper, and export fixes.

### Brief (Document Builder)
- Added the **Brief** tab — header-driven deep-research authoring: define a document outline and have deep research fill in each section (#365)
- Promoted Brief to a core tab and removed the `brief.enabled` feature flag (#366)
- Brief uses the logged-in user's group search settings (#369)
- Brief citations show the heading breadcrumb as an italic section path (#370)
- Citation hover excerpts use Search's text formatter (#367)
- Logged Brief as a new activity type, upserted on each save (#372)

### Admin Testing & Evaluation
- Added a Search & AI-Summary evaluation harness — admin-only **Testing** tab with datasets, experiments, and LLM-judge runs (#353)
- Added CSV import to create a dataset plus a paired LLM-judge experiment in one step, then simplified the upload flow (#374, #375)
- Added an expectation modal and live run progress (#363)
- Added a pass-rate line chart to the experiment runs view (#395)
- Renamed user-facing "assertion" to "expectation" (#394)
- Scoped Create-Dataset+Experiment model combos to the data source (#376)

### Search & Heatmapper
- Fixed Heatmapper attribute filters for Postgres-sourced fields (language, evaluation category, …) (#371)
- Fixed query-mode `src_*` filters — code safety net plus a chunk backfill script (`scripts/fixes/backfill_chunk_doc_fields.py`) (#373)
- Dropped hallucinated AI-summary citations that have no backing source (#393)
- Fixed region filtering via doc_id resolution (#356)
- Split multi-value country/region facets in the typeahead (#351)
- Sorted country filters alphabetically in Search and Heatmapper (#379)
- Fixed Heatmapper filter modal scrolling and added full-value hover tooltips (#362)

### Document Viewer & Export
- Added an exact (literal) in-document search mode to the PDF viewer with in-document highlighting (#354)
- Aligned Word (.docx) export citations with the on-screen summary (#355)
- Embedded table and figure screenshots in the Word export (#378)

### Groups & Auth
- Added per-group feature-tab toggles and label overrides (#377)
- Fixed logout and made session refresh robust for OAuth-only deployments (#396)

### Deployment & Customization
- Added Docker-native branding customization via a `CUSTOMIZE_ASSETS` overlay folder (theme, logo, favicon, footer, fonts) (#357)
- Sourced `config.json`, Caddyfile, and GCP credentials from outside the repo via `CONFIG_SRC`, `CADDYFILE_PATH`, and `GCP_CREDS_PATH` (#360)
- Passed the `REACT_APP_USER_FEEDBACK` build arg in the production compose file (#368)

### UI Polish
- Made the logo and title link to the home page (#352)
- Enlarged dropdown chevrons and streamed the AI summary as markdown (#359)

### Data
- Reconciled WFP document metadata with the corrected Phase 1 sheet (#350)

### CI & Dependencies
- Fixed a demo-e2e `alembic_version` race by migrating before app services start (#361)
- Pinned `docx` to 9.6.1 to unblock the production build (#397); reverted the langgraph-prebuilt 1.1.0 bump to restore the deliberate pin (#347)
- Dependency bumps: axios 1.18.1 (#324, #392), uvicorn 0.49.0 (#383), langchain 1.3.7 (#343), langgraph 1.2.4 (#338), docling-core 2.81.0 (#344), pymupdf 1.28.0 (#388), plotly 5.24.1 (#385), mypy 1.20.2 (#335, #386), requests 2.34.2 (#336), psycopg2-binary 2.9.12 (#334), yaml 2.9.0 (#341), @playwright/test 1.61.1 (#391), @types/node 25.9.4 (#340, #390), @typescript-eslint/parser 8.61.0 (#339, #346), http-proxy-middleware 2.0.10 (#384), actions/checkout v7 (#380), actions/cache v6 (#382), dependabot/fetch-metadata v3 (#333, #381)

### Upgrade Notes
- **Database migrations apply automatically on deploy.** The API container runs `alembic upgrade head` on startup, so redeploying picks up this release's new migrations (`0028_add_testing_harness`, `0029_add_test_runs`) — no manual step required.
- **New optional env vars** (leave unset for stock behaviour): `CUSTOMIZE_ASSETS`, `CONFIG_SRC`, `CADDYFILE_PATH`, `GCP_CREDS_PATH` — see `.env.example`.
- **Brief is now a core tab** — the `brief.enabled` feature flag has been removed; use the new per-group feature-tab toggles to hide it for specific groups.

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.5.1...v1.6.0

---

## [1.5.1] - 2026-06-11

Evidence Lab v1.5.1 is a hotfix release that repairs the host-mode demo (`scripts/demo/run_demo.py --mode host`) following the README quickstart. Two bugs made a vanilla host run fail before any documents were indexed; both are now fixed and covered by regression tests.

### Fixed
- **Summarizer no longer requires a HuggingFace token for non-HuggingFace providers.** `SummarizeProcessor.setup()` demanded `HUGGINGFACE_API_KEY` unconditionally, even though the token is unused unless the LLM provider is HuggingFace. This blocked the demo's default **Azure Foundry** provider (and Google Vertex) for users supplying only their provider's own credentials. The requirement is now scoped to `provider == "huggingface"`.
- **Empty `DATA_MOUNT_PATH` no longer breaks host-mode document scanning.** `.env.example` ships `DATA_MOUNT_PATH=` (empty); in host mode `os.getenv("DATA_MOUNT_PATH", "./data")` returned `""` (a present-but-empty var defeats the default), collapsing the scan path to an absolute `/<source>/pdfs` so no documents were found. Added `resolve_data_mount_path()` (treats empty as the `./data` default) and routed all host path-resolution sites through it. Docker mode was unaffected (it sets `DATA_MOUNT_PATH=/app/data` explicitly).

### Tests
- Added regression tests for `resolve_data_mount_path()` (empty/unset/set) and for the summarizer's provider-scoped HuggingFace requirement.

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.5.0...v1.5.1

---

## [1.5.0] - 2026-06-11

Evidence Lab v1.5.0 is a feature release focused on admin observability, research and assistant quality, and operational tooling. It adds LLM token/cost tracking and an admin usage dashboard, a page feedback button with screenshot capture, a polished Word export, sliding auth sessions, and a number of search/facet/research fixes.

### Admin & Observability
- Added an **LLM Usage** admin tab with per-user and per-group token and cost rollups (#310)
- Tracked LLM model, token usage, and cost in the admin Activity tab (#310)
- Added an admin response field to ratings for triage tracking (#308)
- Added a **See more / Show less** toggle to the ratings comment column (#300)
- Rendered screenshot data URLs as images in the activity table, robust to inline span layout (#292)

### Feedback & Export
- Added a page feedback button with screenshot capture — captures viewport only and freezes animations during capture, excludes modal/loading overlays (#284, #292)
- Polished the Word export: bigger blue H1, numbered references, clickable citations, and a gated export button (#293, #295)

### Research & Assistant
- Split drilldown into **sub-topic** vs **new-topic** modes — new-topic resets the drilldown chain instead of nesting, and the breadcrumb now shows the full ancestor path (#299)
- Inherited parent context into the search query (not just the summary) for "find out more" drilldowns (#299)
- Preserved assistant citations across follow-up turns (#303)
- Picked up Gemini synthesis when emitted alongside `write_todos` in the deep-research path (#294)

### Search & Facets
- Resolved `src_*` filter values and counts via Postgres JSONB on query-narrowed search (#298)
- Used backend query-narrowed counts for the sidebar facets instead of re-counting visible results (#296)
- Collapsed `en` and `English` into a single Language facet entry (#296)
- Fell back to no-rerank when the Vertex Discovery Engine returns 503 (#301)

### Authentication
- Added sliding session refresh — active users are re-issued their auth cookie every half-lifetime (`POST /auth/refresh`) so they are never logged out mid-session; idle sessions still lapse at `AUTH_TOKEN_LIFETIME` (#328)
- Preserved search URL params across the OAuth login round-trip (#303)

### Operational Tooling & Data
- Added a global backup orchestration script (#283)
- Validated the Postgres dump archive with `pg_restore` before declaring a backup successful (#307)
- Added a `fix_duplicate_countries` cleanup script (#327)
- Scripted rename of country `Syria` to `Syrian Arab Republic` (#297)

### CI & Dependencies
- Auto-merge Dependabot patch and minor bumps (#326)
- Updated dependabot target-branch to `rc/v1.5.0`
- Dependency bumps: sqlalchemy 2.0.49 (#277), uvicorn 0.44.0 (#282), ajv 8.20.0 (#289, #320), @playwright/test 1.60.0 (#279, #314), @typescript-eslint/parser (#287, #321), pytest-playwright 0.8.0 (#316), google-cloud-aiplatform (#313), langgraph-checkpoint-postgres (#312), gitleaks-action v3 (#311)

### Upgrade Notes
- **Database migrations apply automatically on deploy.** The API container runs `alembic upgrade head` on startup (before uvicorn), so redeploying picks up this release's new migrations (`0026_add_activity_token_usage`, `0026_add_rating_response`, merged by `0027_merge_0026_heads`) — no manual step required.
- **New optional env vars** (defaults preserve current behaviour): `AUTH_TOKEN_LIFETIME` (default 3600s) and `AUTH_IDLE_TIMEOUT` (default 3600s) — see `.env.example`.

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.4.0...v1.5.0

---

## [1.4.0] - 2026-04-12

Evidence Lab v1.4.0 is a security and authentication release. It fixes a SQL injection vulnerability in the documents API, adds conditional OAuth login buttons, and improves deployment configuration for OAuth callbacks.

### Security
- Fixed SQL injection via `sort_by` parameter interpolated into raw SQL — replaced f-string interpolation with whitelist dictionary lookup (#264, #266)
- Fixed SQL injection via taxonomy filter codes interpolated into `jsonb_path_exists` — replaced with parameterized `vars` argument (#264, #266)
- Added `_ALLOWED_TAXONOMY_KEYS` frozenset to validate taxonomy keys before use in JSONB path expressions (#266)
- Added "SQL Injection Prevention" section to SECURITY.md documenting all dynamic SQL controls (#266)
- Updated CLAUDE.md SQL guidance to cover dynamic SQL fragments (ORDER BY, JSONB paths) (#266)
- Added 15 regression tests for SQL injection prevention (#266)

### Authentication
- Added conditional OAuth buttons — Google and Microsoft SSO buttons only appear when the corresponding secrets are configured (#265)
- Added `DISABLE_EMAIL_LOGIN` environment variable to hide email/password login when only OAuth is desired (#265)
- Fixed OAuth secrets to be read solely from `.env` file in the API service (#265)
- Pinned langgraph and langgraph-prebuilt to working versions (#265)

### Documentation & CI
- Added `OAUTH_CALLBACK_BASE_URL` to `.env.example` and auth documentation (#261)
- Updated dependabot target-branch to `rc/v1.4.0` (#263)
- Skipped container-scan for dependabot PRs to reduce CI costs

### What's Changed
- fix: prevent SQL injection via sort_by and taxonomy filter parameters (#266)
- feat: conditional OAuth buttons and DISABLE_EMAIL_LOGIN (#265)
- ci: update dependabot target-branch to rc/v1.4.0 (#263)
- docs: add OAUTH_CALLBACK_BASE_URL to .env.example and auth docs (#261)
- ci: skip container-scan for dependabot PRs

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.3.0...v1.4.0

---

## [1.3.0] - 2026-03-30

Evidence Lab v1.3.0 is a security and code quality release focused on achieving the [OpenSSF Best Practices](https://www.bestpractices.dev/projects/12335) baseline badge. It hardens the CI pipeline, enforces stricter static analysis, documents cryptographic practices, and raises the bar on code quality tooling throughout the project.

### OpenSSF Best Practices
- Achieved OpenSSF Best Practices baseline badge (#246)
- Added OpenSSF Best Practices badge to README
- Added coverage reporting to CI unit test runs (#246)
- Upgraded Bandit to 1.9.4 and raised severity threshold to MEDIUM+HIGH (#247)
- Added explicit contribution standards section to CONTRIBUTING.md (#247)
- Documented cryptographic algorithms in SECURITY.md — TLS, Argon2id, bcrypt, Fernet, SHA-256, HS256 (#247)
- Updated SECURITY.md to reflect Bandit 1.9.4 and medium severity enforcement (#247)
- Corrected mypy documentation across CLAUDE.md and CONTRIBUTING.md (#247)

### Security & CI Hardening
- Explicitly enforce TLS 1.2+ minimum in Caddyfile — rejects TLS 1.1 and below (#249)
- Set `permissions: {}` default at workflow level in CI — all jobs now default to no GitHub token permissions; jobs requiring access declare them explicitly
- Added request timeouts to all `requests` calls in scripts — fixes Bandit B113 (#247)

### Type Safety
- Removed `--no-strict-optional` from mypy configuration — full `Optional`/`None` checking now enforced across the entire codebase (#248)
- Fixed all resulting mypy errors across 44 files: `ws.active` None guards, `Sequence` vs `list` annotations, implicit Optional parameters, return type mismatches (#248)
- Extended mypy exclude to `scripts/` and `alembic/` in pre-commit config — fixes CI `--all-files` failures (#248)

### What's Changed
- feat: add coverage reporting to CI for OpenSSF badge (#246)
- docs: add explicit contribution requirements to CONTRIBUTING.md (#247)
- docs(security): update SECURITY.md for Bandit 1.9.4 and medium severity (#247)
- docs(security): document cryptographic algorithms for OpenSSF compliance (#247)
- ci: upgrade Bandit to 1.9.4, raise severity to medium+high (#247)
- fix(ci): add request timeouts to fix Bandit B113 (#247)
- fix(types): remove --no-strict-optional, fix all mypy strict-optional errors (#248)
- fix(ci): exclude scripts/ and alembic/ from mypy (#248)
- fix(tls): explicitly enforce TLS 1.2+ minimum in Caddyfile (#249)
- ci: set default workflow permissions to none for least-privilege
- docs: add OpenSSF Best Practices badge to README

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.2.0...v1.3.0

---

## [1.2.0] - 2026-03-30

Evidence Lab v1.2.0 introduces native integration with external AI systems via the Model Context Protocol (MCP) and the Google Agent-to-Agent (A2A) protocol, enabling AI assistants and autonomous agents to search, retrieve, and reason over document collections directly. This release also adds a UN Mandates Registry data source, OCR support for scanned PDFs, and a range of fixes and performance improvements.

### MCP Server
- Integrated MCP server exposing document collections as tools callable by any MCP-compatible AI assistant (Claude, Cursor, etc.) (#236)
- Tools: `search`, `get_document`, `list_documents`, `get_chunk`, `search_chunks`
- API key authentication with full audit logging of every tool call
- Admin UI for browsing the MCP audit log with filtering and pagination
- OAuth 2.0 support for MCP client authentication

### A2A Server
- Google Agent-to-Agent (A2A) protocol endpoint on the same port as MCP (#240)
- Full protocol support: `tasks/send`, `tasks/sendSubscribe` (SSE streaming), `tasks/get`, `tasks/cancel`
- Research skill (full AI-assisted synthesis) and search skill (direct retrieval)
- Agent Card at `/.well-known/agent.json`
- Ownership enforcement: only the originating principal can cancel their own tasks

### New Data Source
- UN Mandates Registry data source with field mappings, filters, metadata panel, and SDG taxonomy (#226)

### OCR Fallback
- `--ocr-fallback` CLI flag and `parse.ocr_fallback` config option for scanned PDF support (#227)
- Documents parsing to fewer than 10 words are automatically retried with OCR
- Tracks `sys_ocr_applied` per document; re-processes previously failed documents

### Admin & API Keys
- API key values now stored encrypted with Fernet (AES-128-CBC) (#243)
- Copy-to-clipboard for newly generated keys in the admin panel
- `protocol` column on MCP audit log to distinguish MCP vs A2A calls

### Fixes & Improvements
- **Auth**: Added `credentials` and `X-API-Key` to all frontend fetch calls, fixing 401 errors on translate/highlight (#234, #235)
- **UI**: Fixed mobile search filter overlap (#233); removed duplicate scrollbar on document column filters (#224)
- **Stats**: Fixed bar chart showing only the first organisation (#225)
- **Vertex AI**: Added rate limiter to prevent 429 errors under load (#229)
- **Performance**: Tuned Postgres autovacuum and Qdrant write performance for large collections (#223)
- **Backups**: Fixed brotli-compressed Qdrant snapshot handling in dump/restore (#228)
- **CI**: Added Docker Hub authentication to prevent pull rate limiting (#230)
- **Docs**: Architecture diagrams, MCP and A2A connection guides (#221, #239)
- **Demo**: CI mode for automated end-to-end demo smoke tests (#242)

### Database Migrations
- `0020_add_ocr_columns` — `sys_parsed_folder` and `sys_ocr_applied` on all `docs_*` tables
- `0021_tune_autovacuum_tables` — autovacuum tuning for large document and chunk tables
- `0022_create_mcp_audit_log` — MCP/A2A tool call audit log table
- `0023_add_key_value_to_api_keys` — key value column for admin copy support
- `0024_encrypt_api_key_values` — widens key_value to 512 chars for encrypted tokens
- `0024_mcp_audit_protocol` / `0025_merge_0024_heads` — protocol column and branch merge migration

### Dependency Updates
FastAPI, Docling, PyMuPDF, RapidOCR, LangChain Core, Uvicorn, Selenium, and frontend TypeScript tooling (#206–#219).

### What's Changed
- feat: A2A agent server with research and search skills (#240)
- feat(admin): MCP/A2A audit log tab with protocol distinction (#243)
- feat: Add MCP server with search, document, and assistant tools (#236)
- feat: add UN Mandates Registry data source configuration (#226)
- feat: Add --ocr-fallback for scanned PDF support (#227)
- feat(demo): CI mode, e2e smoke tests, and demo-e2e workflow (#242)
- fix(security): harden auth, API keys, MCP/A2A, nginx — full audit remediation (#241)
- fix(auth): add credentials and API key to all frontend fetch calls (#235)
- fix: translate and highlight 401 errors with auth credentials (#234)
- fix: mobile search filter overlap (#233)
- fix(ui): remove duplicate scrollbar on document column filters (#224)
- fix(stats): show all organizations in stats bar chart (#225)
- fix: add Vertex AI rate limiter to prevent 429 errors (#229)
- fix: handle brotli-compressed Qdrant snapshots in dump/restore (#228)
- fix(ci): add Docker Hub authentication to avoid rate limiting (#230)
- fix(db): add Alembic migration for OCR fallback columns (#231)
- fix(docs): add MCP docs to root docs/ so they survive the build (#239)
- fix: miscellaneous fixes and project rename (#237)
- docs: add application architecture diagram (#221)
- docs: add UN Mandates Registry to data source pages (#232)
- docs: update SECURITY.md with missing CI security practices (#222)
- docs: comprehensive CLAUDE.md with architecture, commands, and patterns (#244)
- perf: tune Postgres autovacuum and Qdrant write performance (#223)

**Full diff:** https://github.com/dividor/evidencelab/compare/v1.1.0...v1.2.0

---

## [1.1.0] - 2026-03-18

Evidence Lab v1.1.0 brings a full user authentication and permissions system, an experimental research assistant with deep research mode, a guided interactive demo, in-system documentation, and some security hardening.

### Highlights

- **User authentication and permissions module** with groups, settings, and activity monitoring. Includes registration and sign-in via email/password, Microsoft OAuth, and Google OAuth.
- **Granular user ratings and feedback** on any AI output (search results, summaries, taxonomy tags, assistant responses) to generate evaluation and training data.
- **Experimental research tree feature** allowing users to drill down into sub-topics and build a saved research tree linked to their profile.
- **Conversational research assistant** with a deep research mode using LangGraph-based coordinator/researcher sub-agents.
- **Guided interactive demo setup** to help new users get started quickly with provider selection and API key configuration.
- **In-system help documentation library** with searchable sidebar navigation and markdown rendering.
- **Security hardening** focused on self-assessed OWASP ASVS L2 compliance, including CSRF protection, cookie-based sessions, API key enforcement, rate limiting, and audit logging.

### Research Assistant
- New Research Assistant tab with chat-based AI agent, inline citations, and expandable references (#165, #167–#173)
- Deep Research mode using LangGraph coordinator/researcher sub-agent architecture (#165, #167–#173)
- Real-time streaming via Server-Sent Events with search progress indicators
- Multi-turn conversations with thread history (save, rename, search)
- Animated typing dots and improved UX (#197)
- Citation range validation and unauthenticated chat history preservation (#176)
- Config-driven parameters for `max_queries`, `recursion_limit`, and `max_search_results`

### Research Trees (Drilldown Research)
- AI Summary drilldown — highlight text or click "Find out more" to explore sub-topics (#88)
- Tree-based navigation with branching graph view
- Save and load research trees (#135)
- PDF export with global summary (#118)
- Batch research — "Find out more" for all key facts at once

### User Authentication & Permissions
- Full user module with email/password registration and email verification (#101, #111–#116)
- OAuth single sign-on with Google and Microsoft (#178, #183)
- Three authentication modes: `off`, `on_passive`, `on_active` (#121, #188)
- Cookie-based sessions with CSRF protection (#111, #133)
- Account lockout, rate limiting, and brute-force protection (#166)
- Group-based data-source access control with admin panel (#112, #113, #116)
- Domain restriction for registration
- Privacy policy, Terms of Service, and cookie consent (#179, #181, #182)
- Branded email templates for verification and password reset

### User Feedback & Activity
- Star ratings (1–5) on search results, AI summaries, taxonomy tags, and assistant responses (#113, #164)
- Activity logging for search queries, results, and assistant interactions (#113, #164)
- Admin views with search, sort, pagination, and XLSX export
- Anonymous ratings support (#170)

### Security & API Hardening
- OWASP ASVS L2 hardening — secure headers, CSRF, cookie flags, audit logging (#166)
- API key enforcement in all auth modes (#186, #192, #193)
- Admin API key management (#186)
- Swagger UI always enabled with API key auth (#185, #187, #190, #191)
- Remove API key from browser bundle (#133)
- Mandatory `API_SECRET_KEY` (#192)

### Search Enhancements
- Field boosting for countries/organizations in queries (#122)
- Config-driven filter fields with `default_filter_fields` (#122, #139)
- Facet counts now reflect search results (#201)
- Multi-select document table filters (#173)
- Configurable metadata panel fields (#125)

### Documentation
- Built-in documentation area with searchable sidebar and table of contents (#162)
- About, Tech, and Data pages rendered in the doc viewer
- AI Prompts documentation covering Jinja2 templates and group-level overrides
- Terms of Service page (#179)

### Demo & Getting Started
- Interactive demo script with provider selection (Azure/HuggingFace/Google) (#203, #204)
- Guided API key and `.env` configuration
- Host mode (hardware acceleration) and Docker mode support
- Updated README and Getting Started docs with setup instructions

### Pipeline Improvements
- Tagger auto-split for oversized TOC/summary payloads (#86)
- Indexer: truncate oversized chunks to token limit (#87, #109)
- Parser: pypdf fallback for glyph-contaminated PDFs (#108, #160)
- Summarizer: token-aware chunk sizing (#171)
- Scanner: auto-split semicolon multi-value fields (#144)
- Centralized embedding model access via EmbeddingService (#131)
- Coerce list map_field values to strings for PostgreSQL (#199)
- LLM retry with backoff for transient API errors (#107, #137, #138)
- Google Vertex AI support for embeddings and LLMs (#158, #159)
- World Bank datasource with SDG taxonomy and field mapping (#136, #146–#149)

### Infrastructure & CI
- Google Cloud Vertex AI model support (#158)
- Dynamic model combos filtered by indexed models
- CI on release candidate branches (#91)
- Concurrent user login and search tests (#198)
- API auth unit tests (#189)
- Dependency updates (docling, flask, axios, sqlalchemy, and others)

## [1.0.0] - 2025-12-01

Initial release of Evidence Lab with document processing pipeline, hybrid search, AI summaries, heatmapper, and administration tools.
