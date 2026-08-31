# Covasant Partner Outreach Agent

A local Python agent that discovers potential Covasant partner companies, researches them, classifies them by partner track, and drafts personalized partnership outreach emails using a local LLM. **Prototype mode — no emails are sent.**

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  config.yaml          All tunable settings                  │
├─────────────────────────────────────────────────────────────┤
│  main.py              CLI entry point (discover / review)   │
├─────────────────────────────────────────────────────────────┤
│  Phase 1: discover                                          │
│  ┌───────────┐  ┌───────────┐  ┌────────────┐  ┌────────┐  │
│  │ searcher  │→ │ enricher  │→ │ classifier │→ │drafter │  │
│  │ Tavily    │  │ Web scrape│  │ Rule+LLM   │  │Ollama  │  │
│  └───────────┘  └───────────┘  └────────────┘  └────────┘  │
├─────────────────────────────────────────────────────────────┤
│  Phase 2: review                                            │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ reviewer — Interactive CLI: Approve / Edit / Skip      │  │
│  └────────────────────────────────────────────────────────┘  │
├─────────────────────────────────────────────────────────────┤
│  state.json           Persistent candidate state            │
└─────────────────────────────────────────────────────────────┘
```

## Prerequisites

- **Python 3.10+**
- **Ollama** installed and running locally with `qwen3:8b` model pulled
- **Tavily** account (free tier: 1,000 API credits/month, no credit card required)

## Setup

### 1. Install Ollama & Pull Model

```bash
# Install Ollama: https://ollama.com/download
# Then pull the model:
ollama pull qwen3:8b

# Verify it's running:
ollama list
```

### 2. Get a Tavily API Key

1. Go to [tavily.com](https://tavily.com) and sign up (free, no credit card needed)
2. From the dashboard, copy your **API Key** (starts with `tvly-`)

### 3. Install Python Dependencies

```bash
cd Covasant
pip install -r requirements.txt
```

### 4. Configure Environment Variables

```bash
# Copy the template
copy .env.example .env

# Edit .env with your actual credentials:
# TAVILY_API_KEY=tvly-your_api_key_here
```

### 5. (Optional) Tune Configuration

Edit `config.yaml` to customize:
- **Search queries** — what terms to search for each partner track
- **Partner criteria** — keywords/signals for classification
- **LLM settings** — model, temperature, max tokens
- **Email templates** — subject lines, CTA options, pitch copy
- **Crawling settings** — delay, timeout, target pages

## Usage

### Phase 1: Discover & Draft

```bash
python main.py discover
```

This runs the full pipeline:
1. **Search** -- Queries Tavily for candidate companies
2. **Enrich** — Scrapes candidate websites for contact info and context
3. **Classify** — Assigns each candidate to Startup Partner or SI Partner track (or skips)
4. **Draft** — Generates personalized outreach emails via local LLM

### Phase 2: Review Drafts

```bash
python main.py review
```

Interactive CLI that shows each draft one-by-one:
- **[A]pprove** — Mark the draft as approved
- **[E]dit** — Open in your text editor, then approve
- **[S]kip** — Skip this candidate
- **[Q]uit** — Save and exit

### Check Status

```bash
python main.py status
```

### Export Drafts

```bash
python main.py export
```

Exports all approved/drafted emails to `exported_drafts.txt`.

### Verbose Mode

```bash
python main.py discover -v
```

## Quota & Bottleneck Notes

| Resource | Limit | How It's Handled |
|---|---|---|
| Tavily free tier | 1,000 credits/month | Tracked in `state.json`; daily cap (default 50) stops early |
| Ollama generation speed | ~20-40 tok/s (GPU) | Each email ~30-60s; 10 emails = ~5-10 min |
| qwen3:8b context window | ~128K tokens | Prompts are <2K tokens -- well within limits |
| Website scraping | Politeness: 2s delay | Configurable in `config.yaml`; respects robots.txt |

**Re-runs are safe**: The agent deduplicates by domain, so running `discover` multiple times won't re-process existing candidates.

## CAN-SPAM / GDPR Compliance Note

**Before using this beyond a demo**, ensure each outgoing email includes:

1. **Physical mailing address** of the sender (CAN-SPAM §7704)
2. **Clear opt-out mechanism** — unsubscribe link or reply-to-opt-out (CAN-SPAM §7704(a)(3))
3. **Honest subject lines** — no deceptive headers (CAN-SPAM §7704(a)(1-2))
4. **GDPR (EU contacts)**: Requires "legitimate interest" basis; include easy opt-out and privacy notice
5. **CASL (Canada)**: Stricter — requires implied or express consent

The email templates include a placeholder for physical address and opt-out text.

## File Structure

```
Covasant/
├── config.yaml          # All tunable settings
├── .env.example         # Environment variable template
├── .env                 # Your actual credentials (git-ignored)
├── .gitignore
├── requirements.txt
├── main.py              # CLI entry point
├── searcher.py          # Tavily search discovery
├── enricher.py          # Website scraping & contact extraction
├── classifier.py        # Partner track classification
├── drafter.py           # LLM email drafting (Ollama)
├── reviewer.py          # Interactive draft review
├── state.py             # JSON state persistence
├── utils.py             # Shared helpers
├── state.json           # Persistent state (git-ignored, auto-created)
├── exported_drafts.txt  # Exported drafts (auto-created)
└── README.md
```
