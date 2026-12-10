# Night Watch

**Team:** 405 Found  
**Project:** Mission 01 — Night Watch  
**Service:** Event-driven banking fraud-rule evaluation API

## Setup instructions

Requires Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Add your `GEMINI_API_KEY` to `.env`. The compiler uses
`GEMINI_MODEL` when set and otherwise defaults to `gemini-3.5-flash-lite`.
Keep `.env` private and never commit credentials.

Run the API locally:

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

## Tech stack

- **Runtime:** Python 3.11
- **API:** FastAPI, Pydantic, and Uvicorn (ASGI)
- **HTTP client:** HTTPX
- **Deployment:** Docker on Render; UptimeRobot for health monitoring

## AI models and coding assistants

- **Runtime model:** Google Gemini 2.5 Flash compiles enabled spoken rules
  into the constrained rule format. Application code evaluates rules and
  applies decisions and ledger changes.
- **Development assistant:** GitHub Copilot using Copilot SDK in VS Code.
