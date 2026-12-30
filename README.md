# Voice AI Patient Registration

A phone agent that registers U.S. patients by voice, saves them to a persistent database,
and exposes the records through a REST API and a small dashboard.

**Live links (fill in before submitting)**
- Phone number: `+1 (XXX) XXX-XXXX`
- API base URL: `https://your-app.onrender.com`
- Dashboard: `https://your-app.onrender.com/`
- API docs: `https://your-app.onrender.com/docs`

## Architecture

```
Caller ──phone──▶ Vapi (telephony, STT, TTS, turn-taking)
                    │
                    ├── LLM (Groq / Llama)  ── prompt in prompts/system_prompt.md
                    │        │ tool calls
                    ▼        ▼
              POST /vapi/webhook  (voice.py: maps tool calls to the service layer)
                    │
                    ▼
              services.py  ◀── REST routes (main.py) ◀── Dashboard (static/index.html)
                    │
                    ▼
              schemas.py (validation) + models.py (schema)
                    │
                    ▼
              Postgres on Supabase (persistent)
```

Separation of concerns:
- **Telephony and speech:** Vapi. We don't build STT or TTS ourselves.
- **LLM behavior:** the prompt file, plus the tool definitions created by `scripts/create_assistant.py`.
- **Tool execution:** `voice.py`. It validates the arguments and calls the service layer.
- **Business logic and persistence:** `services.py` and `models.py`. The REST API and the voice agent share this layer.
- **Validation:** `schemas.py`. Every write is validated on the server, whether it came from the API or the voice agent.

## Tech stack and why

| Choice | Reason |
|---|---|
| Vapi | Handles phone numbers, speech recognition, and speech synthesis. The assessment encourages it, and it leaves time for the prompt and the backend. |
| Groq + Llama 3.3 70B | Free tier with low latency. Latency matters most on a live call. |
| FastAPI + Pydantic v2 | Typed request models, automatic 422 errors, and a `/docs` page for free. |
| SQLAlchemy 2.0 | One code path for SQLite locally and Postgres in production. |
| Supabase Postgres | Free and persistent. Render's free disk is wiped on redeploy, so a database outside the host is required. |
| Vanilla HTML dashboard | Covers the dashboard request with no build step. |

## Setup (local)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # defaults use SQLite and seed demo data
uvicorn main:app --reload
```
Open http://localhost:8000 for the dashboard and http://localhost:8000/docs for the API.

Run the tests: `pytest -q`

## Connecting the voice agent

1. Deploy the app (see below) so Vapi can reach `PUBLIC_BASE_URL`.
2. Create a Vapi account and add a Groq API key under the Vapi dashboard's provider keys.
3. Set `VAPI_API_KEY`, `PUBLIC_BASE_URL`, and `VAPI_WEBHOOK_SECRET`, then run:
   `python scripts/create_assistant.py`
4. In the Vapi dashboard, buy or assign a US phone number and attach the assistant "Patient Registration Intake".
5. Call the number and register a patient. Call again and confirm the record is still there.

To change the agent's behavior, edit `prompts/system_prompt.md` and rerun the script (or update the assistant in the dashboard).

## Deployment (Render free tier, Supabase database)

1. Create a Supabase project. Copy the connection string from Project Settings → Database (use the pooler URI). Add `?sslmode=require`.
2. Create a Render Web Service from the repo.
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
3. Set environment variables in Render: `DATABASE_URL`, `VAPI_WEBHOOK_SECRET`, and optionally `SEED_DEMO=1`.
4. Hit `/health` before submitting. Free Render instances sleep when idle and wake slowly, so warm it up before a reviewer calls.

## Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | Yes in production | SQLAlchemy URL. Defaults to local SQLite. |
| `SEED_DEMO` | No | `1` inserts two demo patients into an empty table. |
| `VAPI_WEBHOOK_SECRET` | Recommended | Vapi sends it in `x-vapi-secret`. Requests without it get 401. |
| `VAPI_API_KEY` | Setup only | Used by `scripts/create_assistant.py`. |
| `PUBLIC_BASE_URL` | Setup only | Public URL of the deployed app, used for the webhook. |
| `LLM_PROVIDER`, `LLM_MODEL` | No | Defaults to `groq` and `llama-3.3-70b-versatile`. |

## API

All responses use the envelope `{"data": ..., "error": null}`. Errors return `data: null` and an `error` object with `code`, `message`, and `details`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/patients` | 200 | Filters: `last_name`, `date_of_birth` (MM/DD/YYYY), `phone_number` |
| GET | `/patients/{id}` | 200 / 404 | |
| POST | `/patients` | 201 / 422 | Full required set; duplicate phone returns 422 `duplicate_patient` |
| PUT | `/patients/{id}` | 200 / 404 / 422 | Partial update; empty body returns 422 |
| DELETE | `/patients/{id}` | 200 / 404 | Soft delete: sets `deleted_at` |
| POST | `/vapi/webhook` | 200 / 401 | Called by Vapi for tool calls |

Malformed JSON returns 400. Unexpected failures return 500 with a generic message, and the traceback goes to the logs.

## Validation rules

- Names: 1–50 characters, letters, spaces, hyphens, and apostrophes.
- Date of birth: real date, not in the future, not before 1900. Accepts MM/DD/YYYY or ISO.
- Phone: 10 digits after stripping formatting. A leading `1` is removed. Area code and exchange can't start with 0 or 1.
- State: one of the 50 states or DC.
- ZIP: 5 digits or ZIP+4.
- Sex: Male, Female, Other, or Decline to Answer.
- Email: basic format check. Optional.
- Free text: whitespace is collapsed and characters like `< > { } [ ] \ ; \`` are rejected.
- Unknown JSON fields are rejected by the REST API, but the voice webhook drops them so a stray key doesn't block a save.

## Observability

- Each created or updated record is logged to stdout as `PATIENT_CREATED` or `PATIENT_UPDATED` with the full payload.
- Each tool call logs its name and result status.
- When a call ends, Vapi's end-of-call report is logged with the transcript.
- Logs contain patient data. That is acceptable for this assessment with test data. In production, you would redact or store logs securely.

## Known limitations and trade-offs

- **No authentication on the REST API.** Anyone with the URL can read, change, or delete records. For this assessment that's a deliberate shortcut. The fix is an API key or OAuth on the write routes.
- **Phone number is the duplicate key.** Two family members sharing one phone number can't both register. A fix would add a name-plus-DOB check.
- **Call transcripts are logged, not stored.** The bonus feature would store them in a `call_logs` table linked to `patient_id`.
- **LLM errors are possible.** Phone numbers and names spoken on a noisy line can be misheard. The read-back step is the safeguard, and the validation rules catch the rest.
- **No HIPAA controls.** Encryption at rest, audit trails, and BAAs are out of scope. The assessment says not to store real patient data.
- **Cold starts on the free host.** The first request after idle can take 30–60 seconds.
- **Partial calls are not saved.** A record is written only after the caller confirms, so a dropped call leaves nothing half-written.

## Next steps

- Add API-key auth on write routes and rate limiting on the webhook.
- Store call transcripts and summaries in a `call_logs` table linked to patients.
- Add appointment scheduling as a tool backed by a mock calendar.
- Add Spanish prompt variants and a language switch.
- Add a duplicate check on name plus DOB, so shared phone numbers are handled.
- Move to a managed host with persistent disks and no cold starts.
