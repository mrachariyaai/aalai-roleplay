# AALAI Roleplay — AI Roleplay Simulation Platform

Voice-first practice for real workplace conversations. Learners talk to realistic AI personas
(sales prospects, angry customers, interviewers, patients, borrowers, team members) and get an
instant, rubric-based scorecard with coaching. Managers build scenarios, assign practice and
track team skill gaps.

**Stack:** FastAPI + SQLModel (SQLite/PostgreSQL) · React + TypeScript (Vite) ·
**OpenAI** (persona, coach, evaluator, scenario generator) · **Sarvam AI** (speech-to-text `saarika`, text-to-speech `bulbul`),
or **OpenAI voice** (`gpt-4o-transcribe`, `gpt-4o-mini-tts`) when no Sarvam key is set.

## Features

| Area | What it does |
|---|---|
| Practice library | 9 seed scenarios across sales, service, negotiation, interviews, leadership, healthcare, collections — in English, Hindi and Tamil. Filter by category, difficulty, language. |
| AI personas | Personality, background, **hidden objections** revealed only when probed well, difficulty-dependent resistance, live **mood** tracking (hostile → convinced), natural end-of-conversation detection. |
| **Persona library & avatars** | Reusable customer types (angry customer, price-sensitive buyer, sceptical CFO…) linked to any scenario. Each gets a face, uploaded or generated in a 3D-cartoon style. One expression per mood follows the conversation, and the face moves while the persona speaks. **Curveballs** dropped in at random mid-call make every attempt different. |
| **Engagement** | Practice **streaks** (days in a row, in the organisation's timezone), a **weekly goal** each learner sets, XP and levels, and 17 **badges**: first pass, 7-day streak, comeback, curveball catcher, polyglot, path finisher, champion and more. **Leaderboards** are opt-in, for the week, the month or all time, per team or for everyone. Managers run **challenges** (most roleplays, most XP, best score or best average, optionally for one scenario or category, with an optional target) that learners join, and see a team-habits view with the quietest learners first. |
| **Compliance scenarios** | Mandatory phrases and forbidden claims per scenario (seeded: RBI collections, IRDAI ULIP selling, pharma detailing under UCPMP). Exact phrase matching plus an AI auditor that catches paraphrases and code-mixed speech, counting only quotes it can find in the transcript. A broken critical rule fails the attempt automatically and flags it to the manager. Live in-call warnings, manager dismiss/confirm with reasons, and a compliance dashboard with an audit CSV. |
| Voice roleplay | Push-to-talk mic → Sarvam STT → OpenAI persona → Sarvam TTS, played back in the persona's voice. Typed input also supported. 11 languages (en/hi/bn/ta/te/kn/ml/mr/gu/pa/od-IN); any scenario can be practised in another language. |
| **Live voice with barge-in** | Hands-free streaming conversation: the mic streams continuously, the persona answers when you pause, its reply is spoken while it is still being written, and you can **interrupt it mid-sentence just by talking**. Push-to-talk remains available. |
| Live coach | "Coach hint" whispers a tip + example line (usage is counted in the report). |
| Timer & limits | Per-scenario duration and max turns. |
| **Scoring system** | Composite 0–100 score = 60% conversation skills (rubric) + 25% delivery (measured) + 15% outcome, with hint penalty and a short-session cap; proficiency level (Beginner → Expert), pass/fail against the pass mark, and deltas versus your last attempt. |
| **Improvement plan** | Your 3 biggest gaps ranked, each with what happened (quoted), a personal tip and an example line, a named technique (SPIN, LAER, STAR…), a drill, and one-click "retry with this focus" / recommended scenarios. |
| Feedback report | Per-criterion score with quoted evidence & feedback, delivery scorecard against targets, strengths, key moments highlighted in the transcript, "say it better" rewrites. |
| **Multilingual** | Whole interface in 11 Indian languages (machine-translated once, cached), feedback / improvement plan / coach hints in the learner's language, code-mixed speech (Hinglish etc.) transcription, script-aware word counting and filler words per language. |
| Conversation metrics | Talk ratio, questions asked, filler words (11 languages + English fillers inside Indic speech), words/minute, longest monologue, interruptions, duration. |
| My progress | Level, competency profile with trend, a personal development plan, score trend, per-category scores, history. |
| Manager tools | Scenario Builder (full persona + rubric editor, Sarvam voice preview), **AI scenario generator** from a one-line brief, assignments with due date and pass score, team analytics (leaderboard, competency gaps, **skill heatmap** learner × competency, hardest scenarios, recent sessions → review any report). |
| **Coaching & review** | Managers get a review queue of their team's sessions. They comment on single transcript lines (comment, praise or improve), the learner replies, and the manager signs off with written feedback. A manager can adjust the AI score with a reason; the AI score is kept, and pass status, assignments, certificates and learning paths follow the new score. An in-app notification bell covers reviews, replies, paths and calls. |
| **Learning paths** | Ordered scenarios with a pass mark per step. Each step unlocks when the one before is passed, and practice done earlier counts. Self-enrol or manager-assign with a due date, follow team progress, and earn a path certificate (PDF, public verification, xAPI `completed`/`earned`) on completion. |
| **Real call analysis** | Upload a real call recording (MP3/WAV/M4A…, up to 60 min) or a transcript (TXT, or VTT/SRT from Zoom, Teams, Meet, Gong). It is scored on the same rubric as roleplays: improvement plan, customer profile, and each objection with how it was handled. One click turns the customer into a personal practice roleplay. Phone numbers, emails, UPI ids, card, Aadhaar and PAN numbers are masked; recordings are discarded after transcription. |
| **Certificates** | Issued automatically when a learner passes a scenario (upgraded if they later score higher): PDF with QR code, public verification page `/verify/<code>`, manager revocation. |
| **LMS export** | xAPI statements sent live to any LRS (completed, passed/failed, earned), JSON export, CSV completions for bulk upload, and a SCORM 1.2 package per scenario that runs inside any SCORM LMS and reports score + pass/fail back. |
| **Single sign-on** | OpenID Connect with Google Workspace, Microsoft Entra ID, Okta, Auth0, Keycloak or any OIDC provider: just-in-time accounts, roles and team from IdP groups/claims, domain allowlist, optional SSO-only mode; works inside LMS iframes via a popup. |
| **SAML & SCIM** | SAML 2.0 sign-in (Entra ID, Okta, ADFS, Ping, OneLogin…) and SCIM 2.0 provisioning: the identity provider creates, updates and deactivates accounts and pushes groups that set roles. Admin page with setup URLs and SCIM tokens. |
| **Data retention & privacy** | Retention policy per data type (practice transcripts, call transcripts, whole sessions, notifications, audit trail) with a scheduled purge, preview and run-now; a **scores-only** mode that deletes transcripts as soon as they are scored; **legal hold** on a person, a session or a call. Data-subject requests under DPDP / GDPR: anyone can download a ZIP of everything held about them, ask for erasure, and admins can export or erase any account. |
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
| `OPENAI_IMAGE_MODEL` | `gpt-image-2` | Generates persona avatars and their mood expressions |
| `OPENAI_IMAGE_QUALITY` | `low` | `low`, `medium` or `high`; low is quick and cheap and fine at 512 px |
| `APP_TIMEZONE` | `Asia/Kolkata` | Day and week boundaries for streaks and weekly goals (weeks start on Monday) |
| `RETENTION_INTERVAL_HOURS` | `6` | How often the retention purge runs (`0` = only when an admin clicks *Purge now*) |
| `SARVAM_API_KEY` | – | Enables Sarvam STT/TTS |
| `SARVAM_STT_MODEL` | `saaras:v3` | Used for REST and streaming STT (`saaras:v4` also works) |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Speakers: priya, ritu, neha, kavya, simran, … / shubh, aditya, rahul, amit, rohan, … (old bulbul:v2 names are mapped automatically) |
| `SARVAM_WS_URL` | `wss://api.sarvam.ai` | Streaming endpoint base |
| `VOICE_PROVIDER` | `auto` | `auto` uses Sarvam if `SARVAM_API_KEY` is set, otherwise OpenAI if `OPENAI_API_KEY` is set, otherwise the browser's own voice. Or force `sarvam`, `openai` or `browser` |
| `OPENAI_STT_MODEL` | `gpt-4o-transcribe` | OpenAI voice: speech-to-text for push-to-talk and live mode. `gpt-4o-mini-transcribe` answers ~0.2 s sooner |
| `OPENAI_TTS_MODEL` | `gpt-4o-mini-tts` | OpenAI voice: the persona's voice. Indian accent, and the tone follows the persona's mood |
| `LIVE_END_OF_TURN_MS` | `700` | Pause length that ends the learner's turn in live mode |
| `LIVE_TTS_SAMPLE_RATE` | `22050` | PCM sample rate of streamed Sarvam persona audio (OpenAI voice is always 24 kHz) |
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

**With OpenAI voice** (no Sarvam key) the same pipeline runs on OpenAI:

```
  ⇄ WS /api/v1/sessions/{id}/live?token=…
       ├─ OpenAI realtime transcription  wss://api.openai.com/v1/realtime?intent=transcription
       │    (mic audio resampled 16 → 24 kHz; server VAD speech_started/stopped + gpt-4o-transcribe)
       ├─ end of turn = OpenAI's VAD after LIVE_END_OF_TURN_MS of silence, answered as soon as the transcript lands
       ├─ OpenAI streaming persona → first sentence spoken at once, the rest in one request (one intonation)
       └─ gpt-4o-mini-tts streamed as 24 kHz PCM: a female or male voice to match the scenario's speaker,
          an Indian accent, and a tone that follows the persona's mood
```

Measured with OpenAI voice: about 3 s from the learner's last word to the persona's first sound
(silence detection 0.7 s, transcription ~0.5 s, first word ~0.9 s, first audio ~0.9 s).

**Barge-in** happens two ways, whichever is first:
1. **In the browser:** if the mic hears the learner over the persona for about 120 ms, playback stops at once and the browser sends `barge_in`.
2. **On the server:** the recognizer's start-of-speech event (Sarvam `START_SPEECH` or OpenAI `speech_started`) cancels the OpenAI stream and stops speech synthesis. The browser is told to drop audio already queued for the interrupted reply.

The persona's line is saved up to where it was cut off, ending in "—". The prompt tells the persona what that means, so it reacts like a person who was interrupted.

Messages sent from the server: `ready`, `vad`, `transcript`, `learner_final`, `persona_delta`, `audio`, `latency`, `interrupt`, `persona_done`, `error`.
Messages sent from the browser: binary PCM audio, `barge_in`, `playback` (started or ended), and `text` (typed input).
Use headphones for the best experience. The browser's echo cancellation stops the persona's own voice from counting as an interruption.

## Scoring model

| Part | Weight | How it is measured |
|---|---|---|
| Conversation skills | 60% | OpenAI scores each rubric criterion 0–10 with quoted evidence; weighted by the criterion weights. |
| Delivery | 25% | Deterministic, from the transcript: talk ratio (target per category), questions per turn, fillers per 100 words, longest monologue, pace, interruptions. |
| Outcome | 15% | Objective achieved 100 · partially 60 · not achieved 20. |

Adjustments: −2 per coach hint (max −6); fewer than 3 learner turns caps the score at 50.
Levels: Expert ≥ 90, Advanced ≥ 75, Proficient ≥ 60, Developing ≥ 40, Beginner. Pass mark 70, or the assignment's target.

Every rubric criterion maps to one of 8 shared competencies (rapport, discovery, listening, value, objections,
closing, professionalism, delivery) — set explicitly in the Scenario Builder or auto-detected from its name.
That is what lets the platform build a skill profile across different scenarios, rank gaps into an improvement
plan, attach a technique and drill to each, and recommend the next scenarios that train it. Learners can pick a
**practice focus** before a session; the coach and report then concentrate on it. See
`GET /api/v1/analytics/framework` and `backend/app/services/scoring.py`.

## Multilingual

- **Interface:** choose a language in the sidebar. The UI is written in English; strings are sent to
  `POST /api/v1/i18n/translate`, translated once by OpenAI, stored in the `translation` table and cached in the browser.
- **Feedback:** the learner's language (same setting, saved on the profile) is used for the report, the improvement
  plan, the development plan and coach hints. Example lines stay in the scenario's language.
- **Speech:** tick "I mix languages" on the briefing to use Sarvam's code-mix transcription (Hinglish, Tanglish…).
  Code-mixing is never penalised in scoring.

## Single sign-on

OpenID Connect (authorization code + PKCE). Configure one block per provider in `backend/.env`
(see `.env.example`), and register this redirect URI at the identity provider:

```
<PUBLIC_BASE_URL>/api/v1/auth/sso/<provider>/callback      e.g. https://roleplay.acme.com/api/v1/auth/sso/microsoft/callback
```

| Provider | Minimum settings |
|---|---|
| Google Workspace | `SSO_PROVIDERS=google`, `SSO_GOOGLE_CLIENT_ID`, `SSO_GOOGLE_CLIENT_SECRET` (+ `SSO_GOOGLE_ALLOWED_DOMAINS`) |
| Microsoft Entra ID | `SSO_PROVIDERS=microsoft`, `SSO_MICROSOFT_TENANT`, `_CLIENT_ID`, `_CLIENT_SECRET` |
| Okta / Auth0 / Keycloak / other | `SSO_PROVIDERS=okta`, `SSO_OKTA_ISSUER`, `_CLIENT_ID`, `_CLIENT_SECRET` |

- **Accounts:** first sign-in creates the account (turn off with `_AUTO_PROVISION=false`). An existing password
  account is linked only when the IdP confirms the email (`email_verified`), so nobody can take over an account
  by typing someone else's email into an IdP profile.
- **Roles & teams:** `_ADMIN_GROUPS` / `_MANAGER_GROUPS` map IdP groups to roles on every sign-in (the IdP is the
  source of truth); `_TEAM_CLAIM=department` sets the team.
- **SSO only:** `PASSWORD_LOGIN=false` disables sign-up and password sign-in except for admins (break-glass).
- **Security:** ID tokens are verified against the provider's published keys (signature, issuer, audience, expiry,
  nonce); state and the PKCE verifier live in a signed HttpOnly cookie; the browser gets a one-time 60-second
  ticket in the URL fragment, never the session token. Every sign-in, link, provisioning and role change is audited.
- **Inside an LMS:** identity providers refuse to load in iframes, so SCORM-launched sessions sign in through a popup.

### SAML 2.0

For IdPs where SAML is the standard (Entra ID enterprise apps, Okta, ADFS, PingFederate, OneLogin, JumpCloud…):

```
SAML_PROVIDERS=entra
SAML_ENTRA_LABEL=Microsoft
SAML_ENTRA_METADATA_URL=https://login.microsoftonline.com/<tenant>/federationmetadata/2007-06/federationmetadata.xml?appid=<app>
#   or SAML_ENTRA_METADATA_FILE=/path/idp-metadata.xml
#   or SAML_ENTRA_ENTITY_ID + SAML_ENTRA_SSO_URL + SAML_ENTRA_CERT (PEM or file path)
```

Give the IdP these values (also shown, with copy buttons, on **Identity & provisioning** for admins):

| IdP field | Value |
|---|---|
| Entity ID / Audience / Identifier | `<PUBLIC_BASE_URL>/api/v1/auth/saml/<id>/metadata` |
| ACS / Reply / Single sign-on URL | `<PUBLIC_BASE_URL>/api/v1/auth/saml/<id>/acs` |
| SP metadata (to import) | `<PUBLIC_BASE_URL>/api/v1/auth/saml/<id>/metadata` |
| Name ID | email address |

- Email, display name and groups are read from the common Entra/Okta/ADFS attribute names; override with
  `_EMAIL_ATTRIBUTE`, `_NAME_ATTRIBUTE`, `_GROUPS_ATTRIBUTE`, `_TEAM_ATTRIBUTE`. Role and account options are the
  same as OIDC (`_ADMIN_GROUPS`, `_MANAGER_GROUPS`, `_ALLOWED_DOMAINS`, `_AUTO_PROVISION`, `_DEFAULT_TEAM`).
- **Security:** the response or assertion must be signed with the IdP's certificate, and only the signed XML is
  read, which defeats signature wrapping. The app also checks:
  - issuer, audience, destination and recipient;
  - the validity window (2 minutes of clock skew allowed);
  - `InResponseTo`, which must match a request this browser started;
  - replay: each assertion is accepted once.

  DTDs and encrypted assertions are rejected: set the IdP to sign, not encrypt. IdP-initiated sign-in (from the
  Okta/MyApps dashboard) is off unless `_ALLOW_IDP_INITIATED=true`.

## SCIM provisioning

SCIM 2.0 lets the identity provider create, update, deactivate and remove aalai accounts and push groups, so
joiners and leavers are handled in the directory.

1. As an admin, open **Identity & provisioning** and create a token. It is shown once; only its hash is stored.
2. In the IdP's provisioning settings enter:
   - **Tenant / base URL:** `<PUBLIC_BASE_URL>/scim/v2`
   - **Secret token:** the token you just created, sent as a bearer token. In Okta: *HTTP Header* auth; unique identifier `userName`.
3. Enable create, update and deactivate users, and push groups if you want roles from groups.

| Behaviour | Detail |
|---|---|
| Users | `userName` (email), name, `active`, `externalId`, `preferredLanguage`; enterprise `department` → team (default `SCIM_DEFAULT_TEAM`) |
| Deactivate | `active=false` blocks sign-in immediately, including tokens already issued and live voice sessions |
| Delete | The account is deactivated and hidden from SCIM, and its practice history is kept for audit. Re-creating the same email restores it |
| Groups | Full CRUD; PATCH `add`/`remove`/`replace` of members, including Okta's `members[value eq "…"]` path |
| Roles from groups | `SCIM_ADMIN_GROUPS` / `SCIM_MANAGER_GROUPS` (group display names); everyone else is a learner |
| Filters | `userName`, `externalId`, `emails.value`, `id` and `displayName` with `eq`; paging with `startIndex`/`count` |

Tested against the request shapes that Okta and Microsoft Entra ID send, which differ:
- Entra sends booleans as strings (`"False"`) and capitalises ops (`"Replace"`).
- Okta sends path-less `replace` operations whose `value` object holds the attributes.

Attributes the app does not store (`title`, phone numbers, passwords) are accepted and ignored. Errors use the
SCIM error schema; every change is audited with actor `scim:<token name>`. Admins can deactivate or reactivate
anyone from the same page, but the IdP's next sync wins for SCIM-managed users.

## Coaching, learning paths and real calls

- **Review & coaching:** the **Review queue** page (managers/admins) lists completed sessions to review. On a report, managers
  can:
  - comment on any transcript line, or on the session as a whole;
  - sign off with written feedback;
  - set their own score. A reason is required, and the AI score stays visible next to it.

  Changing the score re-runs pass/fail, the assignment status, the scenario certificate (issued, updated, or revoked if
  the session no longer passes) and learning-path progress. xAPI statements already sent to an LRS are not re-sent.
- **Learning paths:** managers build paths from published scenarios on **Learning paths → New path** and assign them to
  learners with a due date. Progress comes from the learner's best completed score per scenario. Only the run of passed
  steps from step 1 counts; a step passed out of order shows as passed but doesn't unlock the next one.
  Finishing a path issues a path certificate scored on the average of the steps.
- **Real call analysis:**
  - **Transcripts:** `Name: text` lines, WebVTT `<v Name>`, SRT and Otter-style exports are parsed, and you choose which
    speaker you are (or let the AI decide).
  - **Recordings:** split into 25-second chunks with ffmpeg (which must be on the server), transcribed with Sarvam
    (code-mixed mode), then split into rep / customer turns by the LLM.
  - **Scoring:** against a chosen scenario's rubric or a general rubric for the call type, then an improvement plan
    and objection analysis.
  - **Practice:** *Turn into a practice roleplay* creates a scenario that is private to that learner (hidden from the
    library) and replays the customer and their objections.
  - **Access:** the learner's manager and admins can open the analysis.
  - **Consent:** the uploader must confirm consent.

## Persona library, avatars and curveballs

- **Library:** **Persona library** (managers/admins) holds reusable customer types: an angry customer, a price-sensitive
  buyer, a sceptical CFO, a busy founder, a confused customer and a tough negotiator are seeded. A persona without a team is
  shared and any manager can edit it; one with a team belongs to that team. In the **Scenario Builder**, *Start from library
  persona* copies its details into the scenario (still editable) and links it, so the scenario uses its avatar and curveballs.
- **Avatars:**
  - **Upload** a picture (PNG, JPEG or WebP, up to 8 MB), or **generate** a 3D-cartoon portrait from the persona's
    appearance with OpenAI (`OPENAI_IMAGE_MODEL`).
  - **Expressions:** the other six moods (hostile, frustrated, skeptical, curious, interested, convinced) are made as
    edits of the neutral portrait, so the face stays the same person. *Generate expressions from my picture* does this
    for an uploaded image.
  - **Timing and storage:** generation runs in the background and takes about 40 s at low quality. Images are stored in
    the database as 512 px WebP.
  - **During a call:** the face follows the persona's mood, cross-fading between expressions, and moves (head bob and
    halo) while the persona speaks. Motion is reduced when the browser asks for it.
  - **Fallback:** a mood that fails to generate falls back to the neutral picture.
- **Curveballs:**
  - **Source:** scenarios and personas each carry a list of twists, such as "demands to speak to a manager" or "a
    competitor quoted 25% less".
  - **Each attempt:** one is picked at random from both lists and the persona brings it in mid-call, so repeat attempts
    differ. The learner can switch this off on the briefing page.
  - **After the call:** the twist is hidden while the call runs, then shown on the report, and the evaluation knows
    which twist was thrown.

## Engagement

- **Streaks and goals:**
  - **Streak:** a streak counts the days in a row with at least one completed roleplay. It stays alive until the end of
    today, so a learner who practised yesterday still sees it.
  - **Weekly goal:** learners set it (default 3 roleplays). The goal-weeks count uses the current goal for past weeks too.
- **XP:** 10 per completed roleplay, plus up to 10 for the score (score ÷ 10) and 5 for passing, plus 25 per badge.
  Level *n* starts at 50·n·(n−1) XP.
- **Badges:**
  - **When:** awarded when a session is scored (or re-scored on review), and checked again whenever the learner opens
    *Goals & badges*.
  - **Notification:** each badge triggers one in-app notification.
  - **Kept:** a badge stays even if a later review lowers the score that earned it.
- **Leaderboards:**
  - **Opt-in:** only learners who switch on *Show me on leaderboards* are listed. The switch is audited.
  - **Ranking:** by XP earned in the period.
  - **Managers:** the team-habits view (streak, this week against goal, badges, days since last practice) covers the
    whole team regardless, since managers already see their team's sessions.
- **Challenges:**
  - **Who:** a manager's challenge is for their team; an admin's can be for one team or for everyone.
  - **Length:** up to three months.
  - **Counting:** every session in the window counts, including ones before joining.
  - **Winning:** the winner of an ended challenge with at least two people taking part, and no tie at the top, earns
    the *Champion* badge.
  - **Notifications:** creating a challenge notifies the team.

## Compliance scenarios

- **Rules:** add them in the Scenario Builder under *Compliance rules*.
  - **Kind:** *must say/do* (e.g. "tell the customer the call is recorded") or *must never say* (e.g. "guaranteed
    returns").
  - **Fields:** example phrases, a severity, and, for mandatory rules, an optional window ("within the first 2 turns").
  - **Phrase syntax:** `*` alone matches a gap of up to four words; a word ending in `*` matches any ending
    (`guarantee* * return*`). Matching ignores case and punctuation and works in every script.
  - **Seeded scenarios:** *Collections: Overdue Personal Loan EMI* (RBI fair practices), *Insurance: Selling a ULIP
    Without Mis-selling* (IRDAI) and *Pharma: Detailing a Type 2 Diabetes Drug* (UCPMP). Each persona tries to bait the
    learner into a breach.
- **Checking:**
  1. **Phrase matches** are conclusive.
  2. **AI auditor:** with `OPENAI_API_KEY`, it checks every rule a phrase didn't settle, so paraphrases and Hinglish
     count. A finding only counts if its quote can be found in the trainee's own turns; otherwise it is marked *needs
     review*.
  3. **Timing:** a mandatory line said after its window is *missed (too late)*.
  4. **Without a key:** mandatory rules that have no phrases are sent for review.
- **Result:**
  - **Status:** `pass`, `flagged` (major breach or something to review) or `fail` (a critical breach).
  - **On a fail:** the score is capped below the pass mark, so no certificate, assignment pass or path step comes from
    it.
  - **Manager reviews:** a review can't lift the cap while a critical breach stands.
  - **Notifications:** the learner's managers are notified and the event is audited.
- **During the call:** with *Warn the learner during the call* on, a forbidden phrase raises an in-call warning (typed,
  push-to-talk and live voice).
- **Review:**
  - **On the report:** managers can *dismiss* a finding (a reason is required), *confirm* one awaiting review, or undo.
    The status and score are recomputed and the learner is told.
  - **Dashboard:** **Compliance** shows breach rate per rule, results by learner and every flagged attempt.
  - **Export:** *Audit CSV* exports one line per rule per session, with verdict, evidence, source and reviewer note.

## Data retention & privacy

Audio is never stored: voice is transcribed in memory and discarded, for roleplays and for uploaded calls. What the
platform keeps about a person is transcripts, reports (which quote what they said), scores and account records.

- **Retention policy** (admin, **Data & privacy**). Each period is in days; 0 keeps the data.
  - *Practice transcripts*: deletes the transcript lines and blanks the quotes in the report (criteria evidence, key
    moments, "you said" rewrites, compliance quotes). Scores, feedback, metrics and coaching notes stay, and the report
    says when the transcript was removed.
  - *Real-call transcripts*: the same for uploaded calls.
  - *Whole sessions*: deletes sessions including scores. Certificates and badges stay.
  - *Read notifications*.
  - *Audit trail*: at least 365 days, or kept forever.
- **Scores only.** Transcripts and quotes are deleted as soon as a session or call is scored. The transcript exists only
  while the conversation runs, because the persona needs it. Reports keep scores and feedback without quotes, and
  managers cannot review what was said.
- **Purge.** A background job applies the policy every `RETENTION_INTERVAL_HOURS`. Admins can also *Preview*, which
  counts what would go without deleting anything, or *Purge now*. Every run is audited (`RETENTION_PURGE`) with counts.
- **Legal hold.** An admin can hold a person (from the people list), a session (from its report) or a call, giving a
  reason. Held data is skipped by the purge and cannot be deleted or erased, even by its owner.
- **Access and portability.** **My data** shows each person what is kept and for how long, and *Download my data*
  gives a ZIP:
  - profile (password hash excluded)
  - sessions with transcripts, reports, reviews and comments
  - calls
  - certificates
  - assignments, paths, badges and challenges
  - notifications
  - SSO identities
  - audit events about them

  Admins can download the same ZIP for anyone.
- **Erasure.** A learner can *Request erasure*, which notifies the admins. An admin confirms by typing the person's
  e-mail address. Erasure:
  - deletes their sessions, transcripts, calls, certificates, assignments, enrolments, badges, notifications and SSO
    links, plus private practice scenarios made from their calls;
  - anonymises the account ("Deleted user"; sign-in is impossible);
  - removes their name and e-mail from audit details. The audit events themselves stay, and `USER_ERASED` records only
    ids and counts.

  Erasure is refused for someone on legal hold, for yourself, and for the last administrator.

## Certificates & LMS

**Certificates.** One per learner and scenario, issued the moment a session passes (score ≥ pass mark).
A higher later score upgrades it in place; the code stays the same. Each has an unguessable code
(`AALAI-XXXX-XXXX-XXXX-XXXX`) and a public verification page that shows only name, scenario, score, level and date.
Managers can revoke (the verify page then says so). Deleting the session keeps the certificate.

**xAPI.** Set `LRS_ENDPOINT` (+ `LRS_USERNAME`/`LRS_PASSWORD`) and every scored session is sent to the LRS in the
background: `completed`, `passed` or `failed` (scaled score, duration, level, competencies), and `earned` when a
certificate was issued. Statement ids are derived from the session, so re-sending (LMS page → "Re-send") never
creates duplicates. Learners are identified by email (`mbox`).

**CSV.** One row per completed session (learner, email, team, scenario, score, level, pass/fail, breakdown,
certificate code) for LMS/HRIS bulk upload.

**SCORM 1.2.** LMS Integration → download a package per scenario and upload it to the LMS as a course. The package
embeds the app; the learner signs in, plays, and the result is sent back to the LMS (`cmi.core.score.raw`,
`lesson_status` passed/failed against the mastery score). Set `PUBLIC_BASE_URL` so packages point at the
right address, and serve the app over HTTPS when the LMS is HTTPS.

## API (all under `/api/v1`, responses wrapped as `{status, data, audit_ref?, session_id?}`)

- `auth`: `GET /sso/providers`, `GET /sso/{provider}/start`, `GET /sso/{provider}/callback`, `POST /sso/exchange`, `GET /saml/{id}/metadata`, `GET /saml/{id}/start`, `POST /saml/{id}/acs`, `POST /register`, `POST /login`, `GET|PATCH /me`, `GET /users`, `PATCH /users/{id}` (admin)
- `scenarios`: `GET /meta`, `GET /`, `GET /{id}`, `POST /`, `PUT /{id}`, `DELETE /{id}`, `POST /generate`, `POST /voice-preview`
- `sessions`: `POST /` (start, needs consent), `POST /{id}/turn`, `POST /{id}/turn/audio`, `POST /{id}/hint`, `POST /{id}/end`, `GET /`, `GET /{id}`, `DELETE /{id}`
- `assignments`: `POST /`, `GET /`, `DELETE /{id}`
- `analytics`: `GET /me`, `GET /team`, `GET /framework`, `GET /audit` (admin)
- `i18n`: `GET /languages`, `POST /translate`
- `certificates`: `GET /?scope=mine|team`, `GET /{id}`, `GET /{id}/pdf`, `POST /{id}/revoke`, `GET /verify/{code}` (public)
- `lms`: `GET /status`, `GET /xapi/statements`, `POST /xapi/sync`, `GET /completions.csv`, `GET /scorm/{scenario_id}.zip`
- `reviews`: `GET /reviews?status=pending|reviewed|all`, `GET /sessions/{id}/review`, `PUT /sessions/{id}/review`, `POST /sessions/{id}/comments`, `DELETE /sessions/{id}/comments/{cid}`
- `notifications`: `GET /`, `POST /{id}/read`, `POST /read-all`
- `paths`: `GET /`, `GET /{id}`, `POST /`, `PUT /{id}`, `DELETE /{id}` (unpublish), `POST /{id}/enroll`, `POST /{id}/assign`, `GET /{id}/progress`
- `calls`: `POST /` (multipart: recording, transcript file or text), `POST /speakers`, `GET /?scope=mine|team`, `GET /{id}`, `DELETE /{id}`, `POST /{id}/practice`
- `personas` (managers): `GET /`, `GET /{id}`, `POST /`, `PUT /{id}`, `DELETE /{id}`, `POST /{id}/avatar/generate?use_upload=`, `POST /{id}/avatar/upload`, `DELETE /{id}/avatar`, `GET /{id}/avatar/{mood}` (public, by unguessable id)
- `engagement`: `GET|PATCH /me` (weekly goal, leaderboard opt-in), `GET /leaderboard?period=week|month|all&scope=team|org`, `GET /team` (managers), `GET /challenges`, `GET /challenges/{id}`, `POST /challenges` (managers), `DELETE /challenges/{id}`, `POST /challenges/{id}/join`, `POST /challenges/{id}/leave`
- `compliance` (managers): `GET /overview?days=`, `GET /sessions?status=pass|flagged|fail`, `GET /export.csv`, `POST /sessions/{id}/rules/{rule_id}` (`dismiss` / `confirm` / `restore`)
- `privacy`: `GET /me`, `GET /me/export` (ZIP), `POST /me/erasure-request`; admin: `GET|PUT /policy`, `POST /purge?dry_run=`, `GET /users?q=`, `GET /users/{id}/export`, `POST /users/{id}/erase`, `PUT /users/{id}/hold`, `PUT /sessions/{id}/hold`, `PUT /calls/{id}/hold`, `GET /holds`
- `admin/identity` (admin): `GET /`, `POST /scim-tokens`, `DELETE /scim-tokens/{id}`
- SCIM 2.0 at `/scim/v2` (bearer SCIM token): `Users`, `Groups`, `ServiceProviderConfig`, `ResourceTypes`, `Schemas`

Interactive docs at `http://localhost:8000/docs`.

## Tests

```bash
cd backend && pytest -q
```
Covers live streaming turn-taking and barge-in (fake Sarvam sockets), the full learner/manager flow in demo mode (consent gate, access control, turns, hints,
evaluation, assignments, analytics, scenario generation, deletion), the scoring engine (delivery targets, composite weights,
penalties and caps, improvement-plan ranking, attempt comparison), multilingual metrics, UI translation, OIDC and SAML sign-in (including signature-wrapping, replay and audience attacks),
SCIM provisioning with Okta- and Entra-style payloads, manager review and score adjustment (certificate and path effects),
learning-path unlocking and certificates, retention purges with legal hold, scores-only mode, data export and erasure, transcript parsing, personal-data masking, audio chunking and real-call analysis, and the Sarvam request/response contract.

## Roadmap ideas
- cmi5 / SCORM 2004 packages, SAML encrypted assertions and single logout
- Alembic migrations for PostgreSQL
