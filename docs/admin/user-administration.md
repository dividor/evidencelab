## User Administration

Evidence Lab includes a full authentication and authorization system built on [fastapi-users](https://fastapi-users.github.io/fastapi-users/). This guide covers setup, authentication methods, user and group management, and the admin panel.

---

### Authentication Modes

Control authentication behavior with the `REACT_APP_USER_MODULE` environment variable in `.env`:

| Mode | Behavior |
|------|----------|
| `off` (default) | No authentication — everyone has full access |
| `on_passive` | Sign-in is available but optional; anonymous users can browse freely |
| `on_active` | All access requires login |

---

### Setting Up Authentication

#### 1. Email/Password Authentication

Email/password registration works out of the box once you enable the user module. Key environment variables:

```env
REACT_APP_USER_MODULE=on_active
FIRST_SUPERUSER_EMAIL=admin@example.com    # This account becomes the first administrator
```

`FIRST_SUPERUSER_EMAIL` doesn't create an account. Register that address (or sign in with Google or Microsoft as it), verify the address, and restart the API: the account is then made an administrator. An account that hasn't verified its address is not, so someone else who registers the address first can't become the administrator.

**Password requirements:** minimum 8 characters, at least 1 letter and 1 digit. Passwords are hashed with bcrypt.

**Domain restriction:** Optionally limit who can have an account to people whose email address is at one of these domains:
```env
AUTH_ALLOWED_EMAIL_DOMAINS=yourdomain.com,partner.org
```

It applies to registering with a password and to every Google or Microsoft sign-in. Someone whose account is at another domain is sent back to the sign-in screen, which says their account isn't from an approved organisation; no account is made for them. The domain must match exactly: `yourdomain.com` doesn't let in `team.yourdomain.com`. Accounts made before you set it are checked too, the next time they sign in with Google or Microsoft. Leave it empty to let anyone sign up.

On Microsoft, a guest in your organisation's directory signs in with their own address (for example `someone@partner.org`), so this setting refuses guests unless their domain is listed. To control exactly which people in your directory can sign in, also turn on **Assignment required** for the app in Microsoft Entra and assign the people or groups allowed.

#### 2. Setting Up Google OAuth

To enable "Sign in with Google":

1. Go to the [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
2. Create an **OAuth 2.0 Client ID** (Web application type)
3. Add the **Authorized redirect URI**:
   - Local development: `http://localhost:8000/auth/google/callback`
   - Production: `https://yourdomain.com/api/auth/google/callback`
4. Copy the Client ID and Secret into your `.env`:

```env
OAUTH_GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
OAUTH_GOOGLE_CLIENT_SECRET=your-client-secret
```

5. Set `OAUTH_CALLBACK_BASE_URL` to the public base URL that the browser uses to reach the API. In production behind a reverse proxy this includes the path prefix:

```env
OAUTH_CALLBACK_BASE_URL=https://yourdomain.com/api
```

   The redirect URI registered in Google must match: `{OAUTH_CALLBACK_BASE_URL}/auth/google/callback`. For local development the default (`http://localhost:8000`) is used when this variable is unset.

Evidence Lab requests the `openid`, `email`, and `profile` scopes. If a user registers with email/password first and then signs in with Google using the same email, the accounts are automatically linked. If that account never verified its email address, its password is replaced with a random one at that sign-in, so only Google (or Microsoft) sign-in opens it from then on: whoever registered the address may not have owned it.

#### 3. Setting Up Microsoft / Azure OAuth

To enable "Sign in with Microsoft":

1. Go to the [Azure Portal App Registrations](https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps)
2. Register a new application
3. Under **Authentication**, add a **Web** redirect URI:
   - Local development: `http://localhost:8000/auth/microsoft/callback`
   - Production: `{OAUTH_CALLBACK_BASE_URL}/auth/microsoft/callback` (e.g. `https://yourdomain.com/api/auth/microsoft/callback`)
4. Under **Certificates & secrets**, create a new client secret
5. Copy the values into your `.env`:

```env
OAUTH_MICROSOFT_CLIENT_ID=your-application-client-id
OAUTH_MICROSOFT_CLIENT_SECRET=your-client-secret
OAUTH_MICROSOFT_TENANT_ID=common
```

The **tenant ID** controls who can sign in:
- `common` — any Microsoft account (personal + work/school)
- A specific tenant ID (e.g., `your-org-tenant-id`) — restricts sign-in to that organization only

Evidence Lab requests the `openid`, `email`, `profile`, and `User.Read` scopes.

**How Google and Microsoft sign-in is protected.** Each sign-in is tied to the browser that started it, through a short-lived cookie that is only sent back to the sign-in callback, and uses PKCE, so a sign-in code is useless to anyone else. If the site sits behind a proxy or CDN, it must pass cookies through to the API and never cache `/api/` responses, as it already must for the session cookie.

**When a sign-in comes back too late, or to the wrong tab.** A sign-in must be finished within 10 minutes of the browser going to the provider. The browser also keeps only the newest sign-in, so a tab whose sign-in another tab has replaced cannot finish its own. Evidence Lab avoids both: after a timeout, a tab goes to the provider only once the person is back (see the list below). When a sign-in is refused anyway, Evidence Lab starts a new one by itself, once, with the provider's account picker, instead of showing an error, and the person lands on the page they were on. If that second sign-in is refused too, the sign-in screen says the sign-in could not be finished and shows its button. The API logs each refusal with its reason, for example `state expired` or `no sign-in cookie`, but never the sign-in's details.

#### 4. Disabling Email Login (OAuth-only mode)

To force all users to sign in via OAuth (Google and/or Microsoft) and remove email/password login and registration entirely:

```env
DISABLE_EMAIL_LOGIN=true
```

When this is set:

- The backend does **not** mount the `/auth/login`, `/auth/cookie-login`, `/auth/register`, `/auth/forgot-password` or `/auth/reset-password` endpoints — direct API calls to them return 404. Signing out (`/auth/cookie-login/logout`) still works. There is no password reset: nobody signs in with a password, and Google and Microsoft accounts have no Evidence Lab password.
- The login modal hides the email form and the **Register** tab. An old password reset link opens the ways to sign in, with a note that password reset is not available.
- Only the OAuth buttons for providers with credentials configured are shown.
- If only one provider is configured, the sign-in screen goes straight to that provider's sign-in page instead of showing a single button.
  - After someone signs out, or their session times out, it goes to the provider's account picker ("Pick an account"). The provider usually still knows them and would otherwise sign them straight back in without asking.
  - After a timeout, or a sign-out in another tab, the tab shows its sign-in screen and goes to the provider only once the person is back: they switch to the tab, click, press a key or move the mouse. They then pick their account and return to the page they were on. A tab left at the provider's page while they were away would have outlived its 10 minutes.
  - When a trip to the provider came back without signing in, it shows the button instead, so nobody is sent round in a loop.
  - None of this applies when email login is on or both providers are configured: the sign-in screen then shows its options.
- The sign-in screen only ever sends the browser to the provider's own sign-in page over HTTPS (`login.microsoftonline.com` for Microsoft, `accounts.google.com` for Google). Any other address from the backend is refused with a message, so another site can never be opened in its place.

The login modal also automatically hides any OAuth provider whose credentials are not configured. If both `OAUTH_GOOGLE_*` and `OAUTH_MICROSOFT_*` are unset, only the Google button would be missing — so ensure at least one OAuth provider is fully configured before enabling `DISABLE_EMAIL_LOGIN`, otherwise users will have no way to sign in.

#### 5. Setting Up Email (SMTP)

Evidence Lab sends two types of email: **account verification** (on registration) and **password reset**. Configure your SMTP server:

```env
SMTP_HOST=smtp.yourdomain.com
SMTP_PORT=587
SMTP_USER=noreply@yourdomain.com
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=noreply@evidencelab.ai
SMTP_USE_TLS=true
APP_BASE_URL=https://yourdomain.com    # Used in email links
```

If `SMTP_HOST` is left empty, emails are silently skipped (but logged to the container output so you can still see verification tokens during development).

**Token lifetimes** (optional, in seconds):
```env
AUTH_RESET_TOKEN_LIFETIME=86400      # Password reset: 24 hours (default)
AUTH_VERIFY_TOKEN_LIFETIME=604800    # Email verification: 7 days (default)
```

#### 6. Testing Emails with Mailpit

For local development, [Mailpit](https://mailpit.axllent.org/) provides a fake SMTP server with a web inbox — no real emails are sent.

**Step 1:** Start Mailpit (it uses a Docker Compose profile so it's not started by default):
```bash
docker compose --profile mail up -d mailpit
```

**Step 2:** Configure `.env` for Mailpit:
```env
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_USE_TLS=false
# Leave SMTP_USER and SMTP_PASSWORD empty
```

**Step 3:** Restart the API to pick up the new settings:
```bash
docker compose up -d api
```

**Step 4:** Open the Mailpit inbox at **http://localhost:8025** — all verification and password-reset emails will appear here.

> **Quick testing shortcut:** Set `DISABLE_EMAIL_CONFIRMATION=true` in `.env` to auto-verify accounts on registration (skips the email step entirely). **Never use this in production.**

---

### Security Features

| Feature | Description | Configuration |
|---------|-------------|---------------|
| **Account lockout** | Locks accounts after repeated failed logins | `AUTH_MAX_LOGIN_ATTEMPTS=5`, `AUTH_LOCKOUT_DURATION=900` (15 min) |
| **Rate limiting** | Throttles login, registration, and reset endpoints per IP | Built-in, no configuration needed |
| **Audit logging** | Records sign-ins, failed sign-ins, registrations and password resets, and what administrators change or download (below), in the `audit_log` database table | Automatic |
| **CSRF protection** | Double-submit cookie pattern prevents cross-site request forgery | Automatic |
| **Cookie-based sessions** | httpOnly, secure, SameSite cookies — no tokens in localStorage | Automatic |
| **Session limit** | Signs the person out this long after they signed in, however active they are, so a session can't be kept alive for ever. They sign in again, which with Google or Microsoft is usually one click. `0` turns the limit off. When a site starts using the limit, everyone signs in once more | `AUTH_SESSION_MAX_AGE=43200` (12 hours) |
| **Switching an account off** | Ends that person's sessions at once: their next request is refused, in the web app, MCP and A2A, and the web app shows the sign-in screen | Admin > Users |
| **Inactivity timeout** | Signs the person out after this long without activity in any of the browser's Evidence Lab tabs, so a tab left in the background never signs out a tab in use. A sign-out or timeout in one tab signs out every tab at once. To share activity, the tabs keep only times in the browser's localStorage, nothing about the person | `AUTH_IDLE_TIMEOUT=3600` (1 hour) |

---

### What the audit log records about administrators

Each entry names the administrator, the address their request came from, the time, and what changed. The table has no screen in the app; read it in the database (`audit_log`).

| Event | When |
|-------|------|
| `user_flags_changed` | An administrator switches an account on or off, makes or stops someone being an administrator, or marks an account verified. The entry lists each flag that changed, from and to |
| `admin_user_deleted` | An administrator deletes someone's account |
| `group_created`, `group_deleted` | A group is created or deleted |
| `group_updated` | A group's name, description, prompt or Group Settings change. The entry names the settings that changed, not their new values |
| `group_member_added`, `group_member_removed` | Someone is added to or removed from a group |
| `group_datasources_set` | A group's data-source access changes. The entry lists the data sources before and after |
| `document_edited`, `document_toc_edited` | A document's approval or its table of contents is edited |
| `document_reprocess_started`, `document_toc_reprocess_started` | A document, or only its table of contents, is sent back through the pipeline |
| `activity_exported`, `ratings_exported`, `llm_usage_exported`, `brief_check_exported` | An administrator downloads the activity log, the ratings, the LLM usage report or a Brief check's workbook |

Summary edits, hidden documents, API keys and administrators' copies of templates and voice profiles have their own events, described with those features.

### Managing Users

Access the Admin Panel by clicking your avatar in the top right, then selecting **Admin**. The **Users** tab shows all registered users.

![Admin Users panel](../images/admin/users-panel.png)

From the Users panel you can:

- **Search** for users by email or name
- **Create a new user** — click the "+" button to open the create modal. New users are auto-verified and added to the default group.
- **Toggle user flags** using the checkboxes in each row:
  - **Active** — enable or disable the account
  - **Verified** — manually verify or unverify
  - **Admin** — promote to or demote from superuser
- **Delete a user** — removes the account, group memberships, OAuth links, and anonymizes audit logs

---

### Content Moderation

Hiding a document that breaches the content policy, the reporting routes and the audit trail are described on their own page: [Content Moderation](content-moderation.md).

### Editing Document Summaries

Superusers can edit, regenerate and bulk-regenerate document summaries on the Documents screen; each save is recorded in the audit log as a `document_summary_updated` event. See [Document Summaries](document-summaries.md).

### Viewing Every Brief

Superusers get an **All Briefs (Admin)** tab in Brief Central listing every user's briefs, searchable by brief name or owner. They can open any brief read-only and copy any brief into their own Saved Briefs; they cannot edit, share or delete someone else's. When a superuser opens or copies a brief they neither own nor were sent, the audit log records a `brief_admin_viewed` or `brief_admin_copied` event with the brief, its owner, the superuser and their IP address. See [Brief](../using-evidence-lab/brief.md).

### Viewing Every Template and Voice & Tone Profile

Superusers also get **All Templates (Admin)** and **All Voice & Tone (Admin)** tabs in Brief Central. Each lists every user's templates or voice & tone profiles with the owner's name and email, searchable by name or owner. A superuser can copy any of them into their own library; they cannot edit, share or delete someone else's.

- A template's list card shows its headings and whether each has a prompt. The headings' text and prompts are not sent to the list.
- Copying a template also copies the voice & tone profiles it names that the superuser cannot use, so the copy works.
- When a superuser copies a template or profile they neither own nor were given, the audit log records a `brief_template_admin_copied` or `voice_profile_admin_copied` event with the item, its owner, the superuser and their IP address.

See [Brief](../using-evidence-lab/brief.md).

### Managing Groups

The **Groups** tab lets you create and manage user groups. Groups control which datasets users can access and provide default search settings.

![Admin Groups panel](../images/admin/groups-panel.png)

The panel has two sections:

**Left: Group list** — shows all groups with member count and dataset count. The **Default** group is marked with a badge and cannot be deleted.

**Right: Group detail** — select a group to see:

- **Group name and description** — editable
- **Dataset Access** — checkboxes for each configured datasource. Toggle which datasets this group can access.
- **Members** — table of current members. Add members from the dropdown picker, or remove existing members.

> New users are automatically added to the default group on registration.

A signed-in user can use only the datasets that at least one of their groups has under **Dataset Access**. Every part of Evidence Lab applies this: search and filters, documents with their images and PDFs, statistics, the Research Assistant, Brief, and the MCP and A2A tools. Asking for any other dataset gets the message "You don't have access to this data source" (HTTP status 403). This also applies when a request names no dataset and the site falls back to its only one. A user whose groups have no datasets can't use any.

These users are not limited by groups:

- superusers, who can use every dataset;
- visitors who haven't signed in, on a site where signing in is optional (`USER_MODULE=on_passive`);
- programs that call the API with an API key and no signed-in session.

A change to a group's datasets or members applies from the user's next request.

---

### Group Settings

The **Group Settings** tab lets you configure default search behavior for each group. Users inherit these defaults when they log in, and can still override most of them in the UI; the models chosen on the **LLMs** tab they can't.

You can refresh or bookmark an Admin page. In **Group Settings**, the address includes the selected group and settings tab. In **Testing → Experiments**, it can reopen the saved dataset or experiment. Back and Forward move between the pages you visited. Save any form changes before refreshing.

![Admin Group Settings](../images/admin/group-settings.png)

Select a group using the buttons at the top. The settings are grouped into tabs (Search Settings, Content Settings, Search AI Summary, Assistant, Brief, Document Summaries, LLMs, Features & Tabs, Appearance); **Save Settings** saves the changes on every tab at once.

#### When someone belongs to several groups

New users join the default group, so most people you add to another group are in both. When two of a person's groups set the same setting, Evidence Lab picks one of them in this order:

1. The person's named groups (every group except the default one), in alphabetical order. The first one that sets the setting decides it.
2. The default group, marked **(Default)** in the list of groups. Its setting is used only when none of the person's named groups sets it.

For example, someone is in Default, Analysts and Research. If Default and Research both set a document summary prompt, they get the prompt from Research. If Analysts sets one too, they get the prompt from Analysts. If only Default turns **Rerank** off, it is off for them.

Each setting is decided separately, so one person can get some settings from one group and some from another. Feature tabs are the exception: a tab shows when any of the person's groups turns it on. The order above then decides only which group's label the tab has, among the groups that turn it on and give it a label.

#### Search Settings

| Setting | Description | Default |
|---------|-------------|---------|
| **Search Mode** (dense weight slider) | Balance between Semantic (1.0) and Keyword (0.0) search | 0.8 |
| **Keyword Boost Short Queries** | Auto-boost keyword weight for 1–2 word queries | On |
| **Semantic Highlighting** | Use AI to highlight relevant phrases in results | On |
| **Auto Min Score** | Automatically determine minimum relevance threshold | Off |
| **Rerank** | Use a cross-encoder model to rerank results | On |
| **Recency Boost** | Prioritize recently published reports | Off |
| **Recency Weight** | How strongly recency affects ranking (0.05–0.5) | 0.15 |
| **Recency Scale** | Decay period from 6 months to 5 years | 365 days |
| **Deduplicate** | Remove duplicate content found across reports | On |
| **Field Boost** | Boost specific metadata fields in ranking | On |
| **Field Boost Fields** | Which fields to boost (Country, Organization, etc.) with weights | Country: 1, Org: 0.5 |
| **Wide Search** | Return a set number of documents with at most a few results each, instead of the flat top results, so one document cannot crowd out the rest | Off |
| **Max results per document** | Wide Search: the most results any one document can contribute | 5 |
| **Number of documents** | Wide Search: how many documents to return | 20 |
| **Group by document** | Search screen: show one collapsed row per document with its excerpt count; click a row to expand its excerpts. Display only, the search is unchanged | Off |

#### Content Settings

| Setting | Description | Default |
|---------|-------------|---------|
| **Min Chunk Size** | Filter out chunks smaller than this character count | 100 |
| **Section Types** | Which document sections to include in search results | 7 types selected |

A signed-in brief keeps its own copy of the Search and Content settings that change what research finds (all of the above except Semantic Highlighting, Auto Min Score, Deduplicate and Group by document). A new brief starts from the creator's Search page. A brief without its own settings, such as one made before briefs had them, uses its owner's group defaults from these tabs. Changing a group's defaults doesn't change settings a brief has already saved. See [Filters and settings](../using-evidence-lab/brief.md#filters-and-settings).

#### Appearance

| Setting | Description |
|---------|-------------|
| **Greeting Message** | Custom text for the search placeholder on the landing page |

#### Search AI Summary

These settings apply to the AI summary shown above search results, not to document summaries.

| Setting | Description |
|---------|-------------|
| **Summary Prompt** | Custom system prompt for AI summaries. If empty, uses the built-in default. |
| **Limit Results Used** | Build the summary from at most *Max results for summary* results. Off = every result on the page. Default: on. |
| **Max results for summary** | The cap, when the limit is on. Default: 20. |
| **Response variability** | Sampling temperature for the AI summary, from More Consistent (0: the same results always give the same summary) to Creative Insights (1: wording differs between runs). Overrides the model combo's configured temperature. Default: 0. |

Click **Save Settings** to apply, or **Reset to Defaults** to clear all group overrides.

---

#### Assistant

Choose **Assistant** in **Group Settings** to set defaults for the group's Assistant conversations.

- **Model**, **Response variability** and **Maximum output tokens** control the model used for planning and writing. Blank values use the selected model combination.
- **Starting research mode** controls whether Deep Research starts selected. Users can switch modes for a conversation.
- The search limits apply separately to a focused question and to each stream of a broad question. A broad question also starts with one search for the original question.
- **Planning prompt** controls how the Assistant chooses follow-up searches. **Answer prompt** guides the final cited answer. The editors show the current defaults, including the group's Search AI Summary instructions in the default answer prompt. Use **Reset to Default** to restore either prompt.
- The default planning prompt depends on the model. When `config.json` gives a model its own planning instructions, the editor shows those as the default for that model, and shows the built-in instructions for every other model. It uses the group's chosen **Model**, or the default model combination's model when **Model** is blank, and changes when you choose another model. A group's own planning prompt is used instead of the model's. See [A model's own planning prompt](pipeline-configuration.md#a-models-own-planning-prompt).

Click **Save Settings** to apply the settings to the group.

#### Brief

| Setting | Description |
|---------|-------------|
| **Default section length** | The section length target new briefs start with, in words per section (Short, Standard, Long, a custom number, or no target). Authors can change it per brief and per section; sections that overshoot by more than the configured tolerance are condensed automatically. Default: no target. |

Use **Section prompt** to guide the writing of researched Brief sections. The section still uses its target length and the rest of the Brief outline. Select **Reset to Default** to restore the site prompt, then **Save Settings**.

##### Writing rules

**Writing rules** lists the rules the Brief writer follows when it researches a section, each with a switch. Above the list, six steps explain how a section is written: search, pick sentences, write (the writer is the model chosen for Brief on the LLMs tab), check, review, and fit to length. The rules are grouped in the same order. Every rule is on until an administrator switches it off for the group. The line at the top says how many are on. **Activate all** and **Deactivate all** switch every rule at once, and **Save Settings** saves them.

A rule whose description says it runs only while another rule is on has no effect while that other rule is off. The automatic citation check is rule 9; it is the same setting as before. For a member of several groups, each rule is decided separately: the first of their named groups, in alphabetical order, that sets the rule decides it, and the default group decides it only when none of them does. See [When someone belongs to several groups](#when-someone-belongs-to-several-groups).

Switching off a rule that checks sources (rules 3, 5 and 9 especially) can let sentences into a brief that cite no source, or that their source does not support. Switching off rule 19 brings back a fault: models that number their headings ("### 1. Coverage") can get empty sections.

| Rule | When it is on | When it is off |
| --- | --- | --- |
| **What the writer is given** | | |
| 1. Give the writer picked sentences only | A first step picks the useful sentences from each passage, and the writer sees only those. | The writer sees every sentence of each passage the first step found relevant. Sections take longer and cost more. |
| 2. Start with 12 passages | The first draft uses the 12 best passages from the first search, two per report at most where it can. More passages are added only for a rewrite. | Every passage the first search returned goes to the first draft. That can be 200 passages, which makes a section much slower and costlier. |
| **What each sentence must pass** | | |
| 3. Drop sentences that have no citation | A sentence that does not cite a passage is removed from the section. | Sentences without a citation stay in the section. Readers cannot check them against a source. |
| 4. Try to add a missing citation first | Before a sentence without a citation is judged, a model call looks for the picked source sentence it came from and adds that citation. | Sentences are judged with the citations the writer gave them. |
| 5. Require the supporting words to be in the passage | When the citation check accepts a sentence, the words it gives as support must be found in the cited passage, or the sentence is removed. Runs only while “Check each sentence against its passage” is on. | A sentence the citation check accepts stays, even if the words it gave as support cannot be found in the passage. |
| 6. Drop a finding repeated inside the section | If the section states the same finding twice, the repeat is removed. A model call compares the findings. | Repeated findings stay. |
| 7. Drop a finding already written in another section | A finding that another section of the brief already states is removed, and the writer is told which findings other sections hold. | The same finding can appear in several sections. |
| **Checks by a second model call** | | |
| 8. Check that each finding belongs to this section | A model call checks each finding against the section's heading and prompts. A finding that answers another question is reworded to fit, or removed. Runs only while “Check each sentence against its passage” is on. | Findings stay even if they answer another section's question. |
| 9. Check each sentence against its passage | A model call reads each cited passage and keeps only the sentences it supports. This is the automatic citation check. | Sentences are not checked against their passages. |
| 10. Remove sentences that name the wrong country or report stage | A sentence that names a country, or a stage such as a baseline or final evaluation, that its cited report is not about is removed. Runs only while “Check each sentence against its passage” is on. | Such sentences stay. |
| **Editorial review** | | |
| 11. Review the draft against the author's prompts | A model call reads the draft against the document prompt, the section prompt and the voice, and can ask the writer for one rewrite. | The draft is not reviewed or rewritten. |
| 12. Require a cited finding as the opening sentence | The first sentence under the heading must cite a passage, or the review asks for a rewrite. Runs only while “Review the draft against the author's prompts” is on. | Any opening sentence is accepted. |
| 13. Withhold a section that fails the final review | If the rewrite still fails the review, the section is not written and the page says so. Runs only while “Review the draft against the author's prompts” is on. | The section is written anyway. The review's complaints are written to the server log. |
| 14. Try removing the sentences the review listed | Before a failed section is withheld, the sentences the review listed are removed and the rest is reviewed again. Runs only while “Review the draft against the author's prompts” is on. | A section that fails the final review goes straight to the rule above. |
| **Length** | | |
| 15. Cut the section at the word target | The section ends at the sentence nearest the word target. | The section keeps the length the writer gave it. |
| 16. Rewrite a draft that is more than 15% over the target | A first draft more than 15% over the word target goes back to the writer once, to shorten. Runs only while “Give the writer a second attempt” is on. | Long drafts are not sent back for length. |
| 17. Lengthen a section that is more than 15% under the target | A short section is rewritten once with more passages, and if it is still short, one paragraph is added. | Short sections stay short. |
| 18. Give the writer a second attempt | If the first draft has a citation that cannot be placed, or is too long or too short, the writer gets one more try. | The writer gets one attempt. |
| **Headings and lists** | | |
| 19. Keep numbered headings whole | A heading such as "### 1. Coverage" counts as one heading. | The heading is split at "1." and its title is read as a sentence without a citation. Sections from models that number their headings can come back empty. |
| 20. Treat a line that introduces a list as a label | A line such as "The programme should:" directly above a list is kept as a label, without a citation. | The line is treated as a finding: it gets a citation added, or it is removed. |
| 21. Remove a list introduction left without its list | If every item of a list was removed, the line that introduced the list is removed too. Runs only while “Treat a line that introduces a list as a label” is on. | The introduction stays without its list. |
| 22. Put an added paragraph under its own heading | A paragraph added to lengthen a section goes under the heading it continues, without repeating that heading. | The added paragraph is put at the end of the section with its headings repeated. |

The server applies the rules; the browser cannot change them for a request. When a section is written, the server log records the rules that were off, and the section's saved version records them too. [Brief experiments](evaluation.md#compare-generated-brief-sections) run with the group's rules, so two groups with different rules can be compared on the same brief.

#### Document Summaries

![Group Settings, Document Summaries tab](../images/admin/group-settings-document-summaries.png)

Defaults for document summaries that administrators regenerate on the Documents screen. Each setting can be left to the data source's configuration in `config.json`; they never change summaries written by the pipeline. See [Document Summaries](document-summaries.md).

| Setting | Description |
|---------|-------------|
| **Summary mode** | The data source's mode (shown beside the option), Map reduce or Single prompt. Default: the data source's `summarize.mode`. |
| **Sections** | **Use the data source's sections** lists each data source's sections; untick it to choose them for the group. Default: the data source's `summarize.section_types`, or every section type. |
| **Summary prompt** | What the summary must contain, shown ready to edit; **Reset to default** returns to the built-in prompt (`prompts/summary_instructions.j2`). |

#### LLMs

Choose the models used by members of the group. Each list offers the models in `config.json`’s `supported_llms`. **Use evaluation judge** makes automatic citation checking follow the judge for the current run. The other lists offer **Default from config**.

| Setting | What the model does | Default from config |
|---------|---------------------|---------------------|
| **Search AI summary** | Writes the AI summary above search results. | The model combo's `summarization_model`. |
| **Brief** | Writes a Brief's outline, its sections and edits. | The model combo's `assistant_model`, else its `summarization_model`. |
| **Evaluation judge** | Scores the LLM-judge checks of [evaluation](evaluation.md) runs, and the Brief citation check. | The model combo's `judge_model`, else its `summarization_model`. |
| **Automatic citation check** | Verifies cited passages while the Assistant or Brief writes. | Uses the run’s evaluation judge. Selecting a checker here overrides that choice. |

- **A choice here overrides `config.json`**, including the model combo a member picks. Members can't change it.
- **A member of several groups** gets the choice of the first of their named groups, in alphabetical order, that makes one. The default group's choice is used only when none of them makes one. See [When someone belongs to several groups](#when-someone-belongs-to-several-groups).
- **Evaluation runs** use the judge of the group they run as. A run that isn't run as a group uses the judge chosen by the groups of the administrator who clicked **Run**. A model a group chooses for the search AI summary is also the summary model of runs made as that group.
- **A model marked "ignores Response variability"** refuses a temperature, so it is called without one (`"supports_temperature": false` in `config.json`, see [Pipeline Configuration](pipeline-configuration.md#llm-models-supported_llms)).
- **If `config.json` stops offering a chosen model**, the tab shows the choice in red, and that job's requests from the group fail with a message naming the group and the model until you choose another. A group can only save models that `config.json` lists.

Judging an answer with the model that wrote it tends to favour that model's own style. Choose a judge that differs from the summary and Brief models.

With a [daily AI limit](system-monitoring.md#daily-ai-limit) set, every model a group can choose needs a price. See [Pipeline Configuration](pipeline-configuration.md#llm-models-supported_llms).

#### Features & Tabs

To control access to the [personal environmental impact summary](../using-evidence-lab/using-evidence-lab.md#your-environmental-impact), select a group and open **Features & Tabs**. Set **Personal environmental impact** to **On** or **Off**, then click **Save Settings**. **Use system default (On)** clears the group's explicit choice.

If someone belongs to several groups, the first of their named groups, in alphabetical order, that is set to **On** or **Off** decides whether they have access. The default group decides only when none of them is set. If none of their groups makes a choice, they have access by default. See [When someone belongs to several groups](#when-someone-belongs-to-several-groups). Turning the summary off for a user hides the menu item and blocks their access to the summary. Evidence Lab continues recording estimates for the admin LLM Usage report.

### User Self-Service

Users have access to a **Profile** modal (click avatar → Profile) where they can:

- **Edit their name** (first name, last name). The email address can't be changed, because it is the address the account signs in with. A password is changed with **Forgot password** on the sign-in screen, which emails a link to the account's address
- **View their group memberships** (read-only)
- **Delete their account** — requires typing "DELETE" to confirm. Permanently removes the account, group memberships, OAuth links, ratings, and activity logs.
