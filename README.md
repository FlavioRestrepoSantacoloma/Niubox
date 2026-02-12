# NIUBOX Intel – Media & Regulatory Monitoring

Production-ready monorepo for tracking Colombian regulatory changes and media coverage relevant to [NIUBOX](https://niubox.legal/) clients (tech, digital business, data privacy, fintech, transport, health, and more).

## Architecture

```
┌─────────────────────┐     ┌──────────────────────┐
│  Gmail (Alerts)     │     │  Gov Sources (15+)   │
│  niuboxalerts@      │     │  DAPRE, MinTransporte│
│  gmail.com          │     │  SuperTransporte...  │
└────────┬────────────┘     └──────────┬───────────┘
         │                              │
    ┌────▼────┐                   ┌─────▼─────┐
    │  Media  │                   │Regulatory │
    │Pipeline │                   │ Pipeline  │
    └────┬────┘                   └─────┬─────┘
         │                              │
    ┌────▼──────────────────────────────▼────┐
    │         Core Processing                │
    │  Fetch → Extract → Dedupe/Cluster      │
    │  → Classify (OpenAI) → Summarize       │
    └────────────────┬───────────────────────┘
                     │
         ┌───────────┼───────────┐
         ▼           ▼           ▼
    ┌─────────┐ ┌─────────┐ ┌───────────┐
    │Postgres │ │Supabase │ │   SMTP    │
    │  (DB)   │ │Storage  │ │  Email    │
    └─────────┘ │(JSON)   │ │ Digests   │
                └────┬────┘ └───────────┘
                     │
              ┌──────▼──────┐
              │  Dashboard  │
              │GitHub Pages │
              └─────────────┘
```

## Quick Start (Local Development)

```bash
# 1. Clone and install
git clone <repo-url> && cd Niubox
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 2. Install Playwright (for regulatory adapters that need it)
playwright install chromium

# 3. Configure
cp config.example.yaml config.yaml
# Edit config.yaml with your credentials

# 4. Run migrations
export DATABASE_URL="postgresql://user:pass@localhost/niubox_intel"
alembic upgrade head

# 5. Run a pipeline
python -m src.pipelines.media_pipeline
python -m src.pipelines.regulatory_pipeline
python -m src.pipelines.digest_runner media
```

## Supabase Setup

### Database (Postgres)

1. Create a Supabase project at [supabase.com](https://supabase.com)
2. Get your database connection string from Settings → Database
3. Run Alembic migrations:
   ```bash
   DATABASE_URL="postgresql://postgres:PASSWORD@db.PROJECT.supabase.co:5432/postgres" alembic upgrade head
   ```

### Storage (for JSON dashboard data)

1. In Supabase dashboard, go to **Storage** → **Create bucket**
2. Bucket name: `niubox-intel`
3. Set bucket to **Public** (for GitHub Pages read access)
4. CORS configuration (under bucket settings):
   ```json
   [
     {
       "origin": ["https://YOUR-ORG.github.io", "http://localhost:*"],
       "methods": ["GET", "HEAD"],
       "headers": ["*"],
       "maxAgeSeconds": 300
     }
   ]
   ```

### Edge Function (Feedback API)

```bash
# Install Supabase CLI
npm install -g supabase

# Deploy the feedback function
cd src/core/feedback_api
supabase functions deploy feedback --project-ref YOUR_PROJECT_REF

# Set secrets for the function
supabase secrets set FEEDBACK_TOKEN=your-secret-token
supabase secrets set SUPABASE_URL=https://PROJECT.supabase.co
supabase secrets set SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
```

Security: The feedback endpoint is secured with a shared bearer token (`FEEDBACK_TOKEN`). Include it in the `Authorization` header.

## Gmail API Setup

To access niuboxalerts@gmail.com via the Gmail API:

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project (or use existing)
3. Enable **Gmail API**
4. Create **OAuth 2.0 Client ID** (Desktop application type)
5. Download the client credentials JSON
6. Use the [OAuth Playground](https://developers.google.com/oauthplayground/) or run:
   ```python
   from google_auth_oauthlib.flow import InstalledAppFlow
   flow = InstalledAppFlow.from_client_secrets_file(
       'credentials.json',
       scopes=['https://www.googleapis.com/auth/gmail.readonly']
   )
   creds = flow.run_local_server(port=0)
   print("Refresh token:", creds.refresh_token)
   ```
7. Store the **Client ID**, **Client Secret**, and **Refresh Token** as GitHub secrets

## GitHub Secrets & Variables

### Secrets (sensitive values)

| Secret | Description |
|--------|-------------|
| `OPENAI_API_KEY` | OpenAI API key for GPT-4o |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key |
| `DATABASE_URL` | PostgreSQL connection string |
| `GMAIL_OAUTH_CLIENT_ID` | Google OAuth client ID |
| `GMAIL_OAUTH_CLIENT_SECRET` | Google OAuth client secret |
| `GMAIL_REFRESH_TOKEN` | Gmail refresh token |
| `SMTP_HOST` | SMTP server host |
| `SMTP_PORT` | SMTP port (default: 587) |
| `SMTP_USER` | SMTP username |
| `SMTP_PASS` | SMTP password |
| `SMTP_FROM` | Sender email address |
| `MEDIA_DIGEST_TO` | Comma-separated media digest recipients |
| `REGULATORY_DIGEST_TO` | Comma-separated regulatory digest recipients |

### Variables (non-sensitive, adjustable)

| Variable | Default | Description |
|----------|---------|-------------|
| `TIMEZONE` | `America/Bogota` | Timezone for scheduling |
| `MEDIA_INTERVAL_HOURS` | `3` | Media pipeline interval |
| `REGULATORY_INTERVAL_HOURS` | `3` | Regulatory pipeline interval |
| `SUPABASE_STORAGE_BUCKET` | `niubox-intel` | Storage bucket name |
| `INCLUDE_MAYBE_IN_DIGEST` | `true` | Include "maybe" items in digests |
| `SEND_EMPTY_DIGEST` | `false` | Send digest even if no new items |

## Adjusting Schedules

All schedules are defined as cron expressions in `.github/workflows/*.yml`:

| Workflow | Default Schedule | How to Change |
|----------|-----------------|---------------|
| `media.yml` | Every 3h (`0 */3 * * *`) | Edit cron expression |
| `regulatory.yml` | Every 3h (`30 */3 * * *`) | Edit cron expression |
| `digest.yml` | Every 3h + 15m (`15 */3 * * *`) | Edit cron expression |
| `daily_recap.yml` | 18:00 COT = 23:00 UTC (`0 23 * * *`) | Convert desired time to UTC |

**No code changes required** – only edit the cron line in the workflow file or trigger manually via `workflow_dispatch`.

## GitHub Pages Dashboard

1. Go to repo Settings → Pages
2. Source: **Deploy from a branch** → `main` → `/public`
3. Update `public/config.js` with your Supabase Storage URLs
4. The dashboard will be available at `https://YOUR-ORG.github.io/Niubox/`

### Dashboard Features

- **Two tabs**: Media / Regulatory
- **Filters**: relevance, source, document type, tags/category, date range, search
- **"New" indicator**: highlights items since the last digest
- **Feedback buttons**: mark items as relevant/not relevant (stored in DB)
- **Auto-refresh**: fetches new data every 5 minutes

## Adding New Sources/Adapters

1. Create a new file in `src/adapters/` (e.g., `my_new_source.py`)
2. Extend `BaseAdapter`:
   ```python
   from src.adapters.base import BaseAdapter, ScrapedDocument

   class MyNewSourceAdapter(BaseAdapter):
       name = "my_new_source"
       source_type = "regulatory"
       requires_playwright = False  # True if needs browser

       def get_urls(self) -> list[str]:
           return ["https://example.gov.co/normativa"]

       def fetch_documents(self) -> list[ScrapedDocument]:
           # Implement scraping logic
           return [ScrapedDocument(title="...", url="...", ...)]
   ```
3. Register in `src/adapters/registry.py`
4. Optionally add a config toggle in `config.example.yaml`

## How Deduplication Works

Items are clustered at the story/document level using three rules (any match → same cluster):

1. **Canonical URL match**: URLs are normalized (strip tracking params, fragments, trailing slashes) and hashed. Same hash = same document.

2. **Embedding similarity**: Text embeddings (OpenAI `text-embedding-3-small`) are compared via cosine similarity. Threshold: **≥ 0.90**.

3. **Fuzzy matching** (media only): If fuzzy title similarity ≥ 85 AND overlapping named entities AND published within 48 hours → same cluster.

## How Feedback Improves Classification

1. Users click "Relevant" / "Not relevant" on the dashboard
2. Feedback is stored in the `feedback_labels` table
3. The most recent feedback examples are included as few-shot examples in the LLM classification prompt
4. Over time, the classifier learns from human corrections

## Cost Considerations

| Component | Estimated Cost |
|-----------|---------------|
| **OpenAI GPT-4o** | ~$0.005–0.02 per classification + summary |
| **OpenAI Embeddings** | ~$0.0001 per embedding |
| **Supabase** | Free tier covers ~500MB DB + 1GB storage |
| **GitHub Actions** | ~2,000 free minutes/month for public repos |

With default settings (every 3h, ~50 new items/day):
- **OpenAI**: ~$5–15/month
- **Supabase**: Free tier likely sufficient
- **GitHub Actions**: Well within free limits

## Project Structure

```
src/
  pipelines/
    media_pipeline.py          # Gmail → extract → dedupe → classify → summarize
    regulatory_pipeline.py     # Gov sources → extract → dedupe → classify → summarize
    digest_runner.py           # Periodic + daily recap email sender
  core/
    config.py                  # Centralized config (env + YAML)
    db.py                      # SQLAlchemy models
    migrations/                # Alembic migrations
    gmail_client.py            # Gmail API OAuth client
    fetch.py                   # HTTP fetcher with retries/rate-limiting
    extract.py                 # HTML/PDF text extraction
    dedupe.py                  # URL canonicalization, hashing, clustering
    llm_openai.py              # OpenAI classify + summarize + embeddings
    notifiers.py               # SMTP email digest sender
    export.py                  # JSON builder + Supabase Storage upload
    feedback_api/              # Supabase Edge Function for feedback
  adapters/
    base.py                    # BaseAdapter + PlaceholderAdapter
    registry.py                # Adapter registry
    dapre.py                   # DAPRE (Presidencia)
    mintransporte.py           # Min. Transporte
    supertransporte.py         # SuperTransporte
    minhacienda.py             # Min. Hacienda
    mincit.py                  # MinCIT
    minvivienda.py             # Min. Vivienda
    minsalud.py                # Min. Salud
    supersalud.py              # SuperSalud
    supersociedades.py         # Supersociedades
    superfinanciera.py         # Superfinanciera
  tests/
    test_url_normalization.py
    test_dedupe.py
    test_llm_schema_validation.py
public/
  index.html                   # Dashboard (GitHub Pages)
  app.js                       # Dashboard logic
  styles.css                   # Dashboard styles
  config.js                    # Dashboard config (URLs)
.github/workflows/
  media.yml                    # Scheduled media pipeline
  regulatory.yml               # Scheduled regulatory pipeline
  digest.yml                   # Scheduled email digests
  daily_recap.yml              # Daily 18:00 COT recap
```

## Database Tables

| Table | Purpose |
|-------|---------|
| `sources` | Registered data sources with health tracking |
| `items` | Individual documents/articles with extracted data |
| `clusters` | Grouped items (deduplicated stories/documents) |
| `cluster_items` | Join table for cluster membership |
| `runs` | Pipeline execution logs |
| `digests` | Sent email digest records |
| `feedback_labels` | Human relevance feedback for classification improvement |
