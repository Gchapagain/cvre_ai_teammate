# CBRE AI Teammate

A prototype "AI Teammate" for commercial real estate brokers, built for CBRE as a TCU Business Information Systems capstone (INSC 40813). Project name: Agentic Broker Experience.

The AI Teammate does the document-heavy prep work a broker does before pricing a property: it reads the rent roll, checks the numbers, flags problems, and drafts a pricing narrative. **The AI drafts, flags and cites. A person always approves.** Nothing is ever sent to a client automatically.

> **Sample data only.** Every deal, tenant and number in this repo is made up. Do not upload real client files.

## What it does

| Area | What you can do |
|---|---|
| **Login** | Choose Administrator, Broker or Analyst, then give your email (an analyst also gives their broker's Broker ID). Links fill in a sample person. Prototype sign-in: no passwords, and Google and Microsoft are not contacted. |
| **Administrator** | The employee directory with search and filters, adding people, roles, disabling accounts, reassigning analysts, and an access log. People and access only: never deal content. |
| **Broker** | A simple Home, Memos (with an optional AI tidy-up), Connections (simulated apps), and each deal's OM and Recommendations. |
| **Analyst** | Every deal screen below, only for the deals of the broker they work for. Someone who is both can switch views in the top bar. |
| **Home** | The first page after sign-in. A greeting, a scrolling strip of your projects with a progress bar per deal (red, orange, yellow, green only at 100%), a feed of what needs you (open flags, things waiting, meetings, emails) with filters and read / snooze / dismiss, today's agenda, and a **Prep brief** button on meetings. A bell in the top bar shows what is unread. |
| **All deals** | Stat cards that filter the list, deals needing attention first, and **+ New deal** (upload a rent roll / T-12, or describe the deal to the AI). |
| **Review tab** | Decision card per flag: **fix it** (with a before/after preview) or **confirm it** (with a reason). Edit any extracted value, see the original, undo. Deal snapshot, key takeaways, sources, draft narrative, market research, activity timeline, and **approval**. |
| **Data tab** | Download the rent roll and T-12 as CSV or Excel, and the draft narrative as text. |
| **Recommendations tab** | Rule-based suggestions from the deal's data, plus AI suggestions from market research, each with its evidence. |
| **Ask AI** | A chat that answers only from that deal's data, every answer labelled. A floating AI button lets you ask about any deal or all deals. Voice input via recording or audio upload. |
| **Connections** | The data sources the research uses: web search, FRED, BLS, Census, imported market reports, and demo-only licensed sources. |

## Quick start (local)

Requires Python 3.11 or newer (developed on 3.14).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Add your keys (see below), then load the sample data and start the app
.venv/bin/python seed.py --reset
.venv/bin/streamlit run streamlit_app.py
```

Open http://localhost:8501 choose a role, click a sample person's name to fill in their details, then click **Continue with Google** (prototype sign-in).

`seed.py --reset` deletes the local database and rebuilds it from the sample files. Without `--reset` it does nothing. If you start the app with no database file at all, it builds the sample data itself the first time.

### Keys (`.env`)

Create a `.env` file in the project folder. It is git-ignored and must never be committed.

```
GEMINI_API_KEY=...      # required for any AI feature
TAVILY_API_KEY=...      # optional: web research (free tier: 1,000 searches a month)
FRED_API_KEY=...        # optional: official unemployment data
BLS_API_KEY=...         # optional: official employment data
CENSUS_API_KEY=...      # optional: population and income
```

Without a key, that feature shows "Not set up" and explains where to get one. Everything else still works.

## Deploying to Streamlit Community Cloud

1. Push this repo to GitHub and create an app with `streamlit_app.py` as the main file.
2. In the app's **Settings → Secrets**, add:
   ```toml
   CBRE_DB_PATH = "sample_data/demo.db"
   GEMINI_API_KEY = "your-key-here"
   ```
3. Reboot the app.

Streamlit Cloud installs `requirements.txt` (Python packages) and `packages.txt` (LibreOffice, for OM PDFs). If the database file is missing when the app starts, it builds the sample data itself (a few seconds, once); it never replaces a database that exists. Never add `.env` or `.streamlit/secrets.toml` to git: both are git-ignored, and keys belong in the app's Secrets.

The deployed app uses the committed sample database `sample_data/demo.db`. The schema has a version number (`SCHEMA_VERSION` in `db.py`); the app brings an older database up to date when it starts. To rebuild it after changing the sample data or the schema:

```bash
CBRE_DB_PATH=sample_data/demo.db .venv/bin/python seed.py --reset
```

## Things to know

**How the AI is kept honest**
- **Humans decide.** The AI never saves a deal, applies a correction, accepts research or approves anything on its own. Every one of those needs a person to click a button.
- **Flags are never hidden or deleted.** A flag is open until a person fixes the value or confirms it is right, and resolved flags stay visible with who decided and why.
- **Every change is audited:** who, when, why, the value before, and whether it was Manual or AI-assisted. Each save can be undone until the deal is approved.
- **Numbers are checked in code.** AI answers, drafts, recommendations and proposed corrections are compared with the deal's data; anything with a figure that cannot be found is labelled "Not verified" or dropped. These checks can't judge wording, only numbers.
- **Every claim shows its source**, its reliability tier (1 government, 2 brokerage or research firm, 3 news) and its date where one exists.
- **No scraping, ever.** Only official APIs, cited web search, free public data and files you import. LinkedIn, CoStar, LoopNet / Crexi, Zillow and Redfin are demo-only: their findings are fake, marked SIMULATED, and can never be accepted or used.

**AI usage and limits**
- Gemini is only called when you click a button. Opening pages never calls it.
- The free Gemini tier allows about **20 requests a day**. Each of these uses one: a chat message, a meeting **Prep brief**, Generate draft, Generate recommendations, Understand my correction, a transcription, drafting a new deal, reading an uploaded rent roll, and summarising research.
- Run research also uses up to 4 Tavily searches and a few official-data calls, and reuses results for 24 hours.
- **Rate limits** protect that quota. Before any AI request the app checks two limits, and if one is reached it shows the reason ("Try again in about 40 minutes") and does not contact Gemini:

  | Setting | Default | What it limits |
  |---|---|---|
  | `AI_DAILY_LIMIT` | 15 | AI requests in any 24 hours, everyone together |
  | `AI_SESSION_HOURLY_LIMIT` | 6 | AI requests per browser session in any 60 minutes |

  Change them in `.env` locally or in Streamlit Secrets when deployed (for example `AI_DAILY_LIMIT = "18"`). The chat shows how many requests are left. Each request is logged in the `ai_usage` table (session id and time only, never the question). Opening a new tab starts a new session, so the daily limit is the one that really protects the quota. On Streamlit Cloud the count also resets when the app restarts, because the disk is temporary.

**Known limits of the prototype**
- **Prototype sign-in:** anyone with the link can sign in as any sample person, including the Administrator. It shows how the roles work; it is not security. Use made-up data only.
- **T-12 files are saved but not read yet**; only rent rolls are extracted.
- **No real inbox or calendar yet.** Home's meetings and emails are made-up samples, each with a "Sample" chip, and they move with the calendar so there are always meetings today. "Add to deal" records an email's attachments as Received documents but downloads no file. Gmail and Calendar show "Not connected" on Connections.
- **Home refreshes from the database every 60 seconds**; the bell and the greeting count catch up on the next click.
- **No occupancy, cap rate, valuation or "time saved" figures are shown**, because none can be calculated from the data or has been measured.
- **Not tested live:** the outside APIs (Tavily, FRED, BLS, Census, Gemini web search) and Gemini's handling of real corrections have only been tested with simulated replies. Their request formats are the first thing to check with real keys.
- **Gemini web search** may not be available on a free Gemini key; if not, that source shows "Source unavailable" and the others still run.
- **Official data is set up for Fort Worth only** (`config/market_data.json`). Other locations get "No official series are set up".
- **The deployed copy resets.** Streamlit Cloud's disk is temporary, so edits, approvals and new deals return to the sample data when the app restarts.
- **Phones:** the layout adapts down to phone width (checked at 390px in Chrome's phone mode), but wide tables scroll sideways and there is no bottom navigation.
- **Accuracy against the 95% KPI has not been measured yet.**

## Project layout

```
streamlit_app.py        Entry point: settings, login, top bar, page routing
db.py                   SQLite schema and safe migrations
seed.py                 Loads the sample data (needs --reset)
app/views/              Screens (home, feed_view, dashboard, deal, review, recommendations, connections, ...)
static/property/        Drawn property illustrations (SVG) used until a real photo is added
app/style.py            Design system (8px grid, colours, fonts)
services/               Logic with no UI:
  extraction.py           rent roll -> Gemini -> checked JSON -> SQLite
  validation.py           plain-Python rules that raise flags
  corrections.py          audited edits, confirm, undo, approve, reopen
  correction_ai.py        "Tell me what is wrong" -> checked proposals
  drafting.py             draft pricing narrative + number check
  qa.py                   deal-only chat with answer labels
  recommendations.py      rule-based and AI recommendations
  research.py, connections/   market research sources (adapters)
  gemini.py               shared Gemini access, retries, quota handling
  progress.py             project progress steps and colours (thresholds in config/progress.json)
  feed.py                 the Home feed, built live from the database
  notifications.py        Home's writes: read / snooze / dismiss, meetings, emails
  briefs.py               meeting prep briefs (1 Gemini request) + number check
  ai_limits.py            rate limits on AI requests (daily for the app, hourly per session)
config/                 Trusted source tiers, official data series per market
sample_data/            Fictional rent roll and T-12, and demo.db for deployment
tests/                  Unit and screen tests (all external services simulated)
tools/screenshots.py    Drives the real app in a browser and checks the layout
```

## Tests

```bash
.venv/bin/python -m pytest                                # all offline tests, no API calls
RUN_LIVE_GEMINI=1 .venv/bin/python -m pytest -s -o log_cli=true   # also one real Gemini extraction
.venv/bin/pip install -r requirements-dev.txt             # then, for the browser checks:
.venv/bin/python tools/screenshots.py                     # (add "webkit" for Safari's engine, or "mobile" for phone width)
```

Every external service is simulated in the offline tests, and tests never use the real `.env`. The screenshot tool runs its own copy of the app on a throwaway database and saves images to `screenshots/` (git-ignored).

## Design

Fraunces for headings and Public Sans for body text. Background `#faf8fb`, primary dark green `#1d3c2f`, top bar `#13271e`, secondary green `#30654f`, gold accent `#c9a227` (used to mark AI features), amber for warnings, red for flags.

## More detail

[CLAUDE.md](CLAUDE.md) is the full project brief: rules, data model, screens and roadmap.
