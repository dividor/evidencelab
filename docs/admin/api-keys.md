## API

Evidence Lab provides a REST API for programmatic access to search, documents, and AI features. All API endpoints require authentication via an API key.

---

### API Documentation

Interactive API documentation is available via Swagger UI:

- **Local development**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Production**: `https://your-domain/api/docs`

The Swagger UI lets you explore all available endpoints, view request/response schemas, and test API calls directly from the browser. Click the **Authorize** button and enter your API key to authenticate.

---

### API Key Setup

#### Global API Key (Environment Variable)

Set a global key via the `API_SECRET_KEY` environment variable in `.env`:

```env
API_SECRET_KEY=your-secret-key-here
```

Generate a secure key:

```bash
openssl rand -hex 32
```

If `API_SECRET_KEY` is not set, the API starts with a warning and all unauthenticated requests are rejected.

#### Admin-Generated API Key

Administrators can generate an API key from the admin panel:

1. Open the **Admin** panel and select the **API Keys** tab.
2. Click **Generate** to create a new key.
3. The full key is displayed once — click **Copy** to copy it to your clipboard.
4. The key cannot be retrieved after leaving the page. Evidence Lab keeps only a fingerprint of the key (its SHA-256 hash), which is enough to check a key but not to show it again. If the key is lost, regenerate it.

To regenerate a key, click **Regenerate**. This revokes the current key and creates a new one. Any applications using the old key will immediately lose access.

---

### Using the API

Include your API key in the `X-API-Key` header with every request:

```bash
curl -H "X-API-Key: your-key-here" https://your-domain/api/search?q=climate+change
```

#### Example: Search

```bash
curl -H "X-API-Key: your-key-here" \
  "https://your-domain/api/search?q=food+security&data_source=uneg&limit=10"
```

#### Example: Filter

Filter parameters use the same field names as the search page's filters. To select several values, separate them with commas. A comma inside a value is written `\,` (and a backslash `\\`), so names such as `SDG16 - Peace, Justice and Strong Institutions` stay whole:

```bash
curl -G -H "X-API-Key: your-key-here" "https://your-domain/api/search" \
  --data-urlencode "q=food security" --data-urlencode "data_source=uneg" \
  --data-urlencode 'tag_sdg=SDG2 - Zero Hunger,SDG16 - Peace\, Justice and Strong Institutions'
```

#### Example: Get Document

```bash
curl -H "X-API-Key: your-key-here" \
  "https://your-domain/api/document/43a156c7-afb5-5409-b3dc-c3e2c697d54a"
```

---

### Errors

When a request fails on the server, the response gives a fixed message. The details go only to the API's log, because they can name database tables, file paths or servers.

| Status | `detail` | What it means |
|--------|----------|---------------|
| `500` | `Internal server error` | The request failed on the server. The API log has the cause. |
| `503` | `The service is busy. Please try again in a moment.` | The request waited too long for a database connection. Try again after a short pause. [Performance & Scaling](performance-and-scaling.md#connection-pools) explains the wait and how to size the pool. |

An answer that streams back piece by piece, such as an AI summary or the Research Assistant, can fail after it has started. It then ends with an error message instead of a status code. That message is either one written for you (for example, the day's AI spending limit has been reached), the busy message above, or `The answer could not be finished. Please try again.`; the cause is in the API log.

---

### Security Details

| Aspect | Implementation |
|--------|---------------|
| Key format | `el_` prefix + 32 bytes of `secrets.token_urlsafe` |
| Storage | Only the SHA-256 hash is stored. The full key is shown once, when it is made, and cannot be read back from the database or the admin panel. Earlier versions also stored keys encrypted so administrators could copy them later; upgrading deletes those copies, and the keys keep working. |
| Lookup | In-memory cache of active hashes, invalidated on create/revoke |
| Access control | Superuser-only (admin panel) |
| Audit logging | Making a key (`api_key_created`) and deleting one (`api_key_deleted`) are written to the audit log, with the administrator, the address the request came from, the key's label and its displayed prefix. The key itself is never logged |
| Cookie auth | Logged-in UI users authenticate via session cookies — no API key needed for browser use |

---

### API Key Management Endpoints

All endpoints require superuser authentication via session cookie.

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api-keys/` | List all keys (prefix, creator, timestamps) |
| `POST` | `/api-keys/` | Generate a new key (returns full key once) |
| `DELETE` | `/api-keys/{key_id}` | Revoke a key |
