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
| **Live voice with barge-in** | Hands-free streaming conversation: the mic streams continuously, the persona answers when you pause, its reply is spoken while it is still being written, and you can **interrupt it mid-sentence just by talking**. Push-to-talk remains available. |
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
| `SARVAM_STT_MODEL` | `saaras:v3` | Used for REST and streaming STT (`saaras:v4` also works) |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Speakers: priya, ritu, neha, kavya, simran, … / shubh, aditya, rahul, amit, rohan, … (old bulbul:v2 names are mapped automatically) |
| `SARVAM_WS_URL` | `wss://api.sarvam.ai` | Streaming endpoint base |
| `LIVE_END_OF_TURN_MS` | `700` | Pause length that ends the learner's turn in live mode |
| `LIVE_TTS_SAMPLE_RATE` | `22050` | PCM sample rate of streamed persona audio |
| `AALAI_SECRET_KEY` | – | JWT signing key, use 32+ random chars |
| `DATABASE_URL` | SQLite file | e.g. `postgresql+psycopg://user:pass@host/db` |

If you use a Sarvam model whose speaker names differ, update `SPEAKERS` in `backend/app/config.py`.
Check your key and the streaming endpoints with `python scripts/check_sarvam_streaming.py [hi-IN]`.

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

## Live streaming voice with barge-in

```
Browser (AudioWorklet, 16 kHz PCM16, echo-cancelled)
  ⇄ WS /api/v1/sessions/{id}/live?token=…
       ├─ Sarvam streaming STT  wss://…/speech-to-text/ws  (VAD START/END_SPEECH + transcripts)
       ├─ end of turn = END_SPEECH + LIVE_END_OF_TURN_MS of silence
       ├─ OpenAI streaming persona → sentence chunks → Sarvam streaming TTS wss://…/text-to-speech/ws
       └─ PCM audio chunks streamed back and played gaplessly
```

**Barge-in** happens two ways, whichever is first:
1. **In the browser:** if the mic hears the learner over the persona for about 120 ms, playback stops at once and the browser sends `barge_in`.
2. **On the server:** Sarvam's `START_SPEECH` event cancels the OpenAI stream and closes the TTS socket. The browser is told to drop audio already queued for the interrupted reply.

The persona's line is saved up to where it was cut off, ending in "—". The prompt tells the persona what that means, so it reacts like a person who was interrupted.

Messages sent from the server: `ready`, `vad`, `transcript`, `learner_final`, `persona_delta`, `audio`, `latency`, `interrupt`, `persona_done`, `error`.
Messages sent from the browser: binary PCM audio, `barge_in`, `playback` (started or ended), and `text` (typed input).
Use headphones for the best experience. The browser's echo cancellation stops the persona's own voice from counting as an interruption.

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
Covers live streaming turn-taking and barge-in (fake Sarvam sockets), the full learner/manager flow in demo mode (consent gate, access control, turns, hints,
evaluation, assignments, analytics, scenario generation, deletion) and the Sarvam request/response contract.

## Roadmap ideas
- SSO / LMS (SCORM/xAPI) export, certificates
- Alembic migrations for PostgreSQL
