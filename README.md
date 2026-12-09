# AALAI Roleplay — AI Roleplay Simulation Platform

Voice-first practice for real workplace conversations. Learners talk to realistic AI personas
(sales prospects, angry customers, interviewers, patients, borrowers, team members) and get an
instant, rubric-based scorecard with coaching. Managers build scenarios, assign practice and
track team skill gaps.

**Stack:** FastAPI + SQLModel (SQLite/PostgreSQL) · React + TypeScript (Vite) ·
**OpenAI** (persona, coach, evaluator, scenario generator) · **Sarvam AI** (speech-to-text `saarika`, text-to-speech `bulbul`).

## Features

| Area | What it does |
|---|---|
| Practice library | 9 seed scenarios across sales, service, negotiation, interviews, leadership, healthcare, collections — in English, Hindi and Tamil. Filter by category, difficulty, language. |
| AI personas | Personality, background, **hidden objections** revealed only when probed well, difficulty-dependent resistance, live **mood** tracking (hostile → convinced), natural end-of-conversation detection. |
| Voice roleplay | Push-to-talk mic → Sarvam STT → OpenAI persona → Sarvam TTS, played back in the persona's voice. Typed input also supported. 11 languages (en/hi/bn/ta/te/kn/ml/mr/gu/pa/od-IN); any scenario can be practised in another language. |
| Live coach | "Coach hint" whispers a tip + example line (usage is counted in the report). |
| Timer & limits | Per-scenario duration and max turns. |
| Feedback report | Weighted 0–100 score, outcome, per-criterion score with quoted evidence & feedback, strengths, improvements, key moments highlighted in the transcript, "say it better" rewrites, next practice suggestion. |
| Conversation metrics | Talk ratio, questions asked, filler words (incl. Hinglish), words/minute, longest monologue, duration. |
| My progress | Score trend, skill averages, focus areas, per-category scores, history. |
| Manager tools | Scenario Builder (full persona + rubric editor, Sarvam voice preview), **AI scenario generator** from a one-line brief, assignments with due date and pass score, team analytics (leaderboard, skill gaps, hardest scenarios, recent sessions → review any report). |
| Trust & governance | Roles (learner / manager / admin), explicit consent before each session, audio never stored, learner can delete a session, managers see only their team, full audit log (admin). |

Without API keys the app runs in **demo mode**: a scripted persona + heuristic scoring, and browser
speech synthesis/recognition as the voice fallback, so you can try every screen.

## Quick start

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add OPENAI_API_KEY and SARVAM_API_KEY
uvicorn app.main:app --reload --port 8000
```

```bash
# Frontend (dev, proxies /api to :8000)
cd frontend
npm install
npm run dev                 # http://localhost:5173
```

Demo logins: `learner@aalai.local / learner123`, `manager@aalai.local / manager123`, `admin@aalai.local / admin123`
(disable with `SEED_DEMO=false`).

**Production:** `npm run build` in `frontend/` — FastAPI then serves `frontend/dist` itself at :8000.
Or `docker compose up --build` (app + PostgreSQL). Browsers allow microphone access only on HTTPS or localhost.

## Configuration (`backend/.env`)

| Variable | Default | Notes |
|---|---|---|
| `OPENAI_API_KEY` | – | Enables real personas/evaluation |
| `OPENAI_MODEL` | `gpt-4o-mini` | Persona + coach (fast) |
| `OPENAI_EVAL_MODEL` | = `OPENAI_MODEL` | Scoring & scenario generation (use a stronger model) |
| `SARVAM_API_KEY` | – | Enables Sarvam STT/TTS |
| `SARVAM_STT_MODEL` | `saarika:v2.5` | |
| `SARVAM_TTS_MODEL` | `bulbul:v2` | Speakers: anushka, manisha, vidya, arya, abhilash, karun, hitesh |
| `AALAI_SECRET_KEY` | – | JWT signing key, use 32+ random chars |
| `DATABASE_URL` | SQLite file | e.g. `postgresql+psycopg://user:pass@host/db` |

If you use a newer Sarvam model whose speaker names differ, update `SPEAKERS` in `backend/app/config.py`.

## How a voice turn works

```
Browser mic (MediaRecorder webm/opus)
  → POST /api/v1/sessions/{id}/turn/audio
     → Sarvam /speech-to-text  (transcript, language)
     → OpenAI persona (JSON: reply, mood, end_conversation) with full history + hidden goals
     → Sarvam /text-to-speech  (chunked ≤450 chars → base64 WAV clips)
  ← {learner_text, reply, mood, audios[], conversation_over}
Browser plays clips in order; transcript + mood update live.
POST /sessions/{id}/end → metrics + OpenAI rubric evaluation → report
```

## API (all under `/api/v1`, responses wrapped as `{status, data, audit_ref?, session_id?}`)

- `auth`: `POST /register`, `POST /login`, `GET|PATCH /me`, `GET /users`, `PATCH /users/{id}` (admin)
- `scenarios`: `GET /meta`, `GET /`, `GET /{id}`, `POST /`, `PUT /{id}`, `DELETE /{id}`, `POST /generate`, `POST /voice-preview`
- `sessions`: `POST /` (start, needs consent), `POST /{id}/turn`, `POST /{id}/turn/audio`, `POST /{id}/hint`, `POST /{id}/end`, `GET /`, `GET /{id}`, `DELETE /{id}`
- `assignments`: `POST /`, `GET /`, `DELETE /{id}`
- `analytics`: `GET /me`, `GET /team`, `GET /audit` (admin)

Interactive docs at `http://localhost:8000/docs`.

## Tests

```bash
cd backend && pytest -q
```
Covers the full learner/manager flow in demo mode (consent gate, access control, turns, hints,
evaluation, assignments, analytics, scenario generation, deletion) and the Sarvam request/response contract.

## Roadmap ideas
- Streaming (WebSocket) STT/TTS for barge-in and lower latency
- Hands-free mode with voice-activity detection
- SSO / LMS (SCORM/xAPI) export, certificates
- Alembic migrations for PostgreSQL
