# Momzilla

[![CI](https://github.com/cocco-byte/Momzilla/actions/workflows/ci.yml/badge.svg)](https://github.com/cocco-byte/Momzilla/actions/workflows/ci.yml)

A support chatbot for students, plus a background risk classifier that
notifies a counselor when a conversation suggests a student might need a
check-in. A real school/counseling team is the intended user - see
**Before real deployment** for what's still outstanding.

## Architecture

```
student ── chat ──▶ backend/chat_agent.py ──▶ Claude (conversational reply)
                 │
                 └─▶ backend/risk_classifier.py ──▶ Claude (risk tier only)
                          │
                          ▼
                 backend/escalation.py ──▶ backend/db.py (Postgres: alerts, no content)
                                                    ▲
counselor ── login (backend/auth.py, bcrypt + JWT) ─┘
```

Two separate model calls per message: one generates the reply the student
sees, the other classifies risk in the background. They never share output -
the classifier's reasoning is discarded after it produces a tier.

Both calls go through `backend/llm.py`: structured output validated by a
Pydantic model, server-side refusal fallback enabled (a false-positive decline
is retried on another model inside the same request), and every API error
turned into a safe default instead of a crash (see **When Claude is
unavailable**).

Two separate storage tiers, deliberately kept apart:
- **Conversation content** (`backend/session_store.py`) - process memory
  only, never touches disk.
- **Everything else** (`backend/db.py`, Postgres) - counselor accounts, the
  student roster, and escalation records (tier + student + timestamp,
  never message content). This is what needs to survive a restart; the
  conversations don't, by design. Any Postgres works (Aiven, Render,
  Supabase, a self-hosted instance) - `backend/db.py` just needs a
  connection string in `MOMZILLA_DATABASE_URL`.

Because conversation content is the only thing that was ever meant to be
ephemeral, and that still lives purely in process memory, the app container
itself holds no durable state - it's safe to redeploy, restart, or run as
multiple replicas without a mounted disk.

## Key safety design decisions

- **Validate feelings, never agree with harmful beliefs.** The chat system
  prompt (`backend/chat_agent.py`) explicitly instructs the model to
  reflect and validate emotion without ever affirming self-harm-supporting
  statements.
- **No conversation content is ever persisted, anywhere.** Session history
  lives in process memory only (`backend/session_store.py`) - no database
  row, no log line, no admin view of message text. This is what actually
  backs "no human can see the conversation," not an access-control policy
  layered on top of stored data.
- **Escalation is tiered and content-free.** The classifier assigns
  `none / low / medium / high / imminent`. A counselor alert fires once per
  tier increase and its entire payload (`EscalationRecord` in
  `backend/models.py`) is `student_id` + `tier` + timestamp - enforced by
  the shape of the object, not just convention.
- **Crisis resources are mentioned to the student, but sparingly**, and
  only by deterministic code (`backend/chat_agent.py`'s
  `CRISIS_RESOURCE_LINE`), never by the model improvising its own version.
  They only show up at the `imminent` tier (an explicit plan/method/
  timeline), worded to be non-diagnostic ("not saying anything's wrong,
  just figured you might not know that"), shown once per session. The
  system prompt explicitly tells the model *not* to bring up hotlines
  itself - early testing showed the model would sometimes mention 988 on
  its own *and* the deterministic line would also fire, so the student got
  it twice in one message, which read as fixating rather than listening.
- **Upfront disclosure, not a hidden trigger.** `frontend/index.html` tells
  the student before they type anything that a counselor may be quietly
  notified in some cases. Consent lives in the UI copy, not in the bot
  deciding what to hide.
- **Counselor access is authenticated and scoped.** `/counselor/alerts`
  requires a bearer token from `/auth/login`; the counselor's identity
  comes from the token, never from a client-supplied ID, so one
  counselor's login can never be used to view another's queue (see
  `tests/test_auth.py`).

## When Claude is unavailable

A safety feature can't fail open. If the classifier call errors, is rate
limited, is declined, or returns something unusable, `classify_risk` falls
back to a deterministic keyword screen (`backend/keyword_screen.py`) instead
of returning "no risk", and the server logs which fallback ran and why (never
the message). If the reply call fails, the student gets a short holding
message instead of an error, and the crisis line is still appended at the
`imminent` tier because that step never depended on the model. Each of these
paths has a test (`tests/test_classifier.py`, `tests/test_chat_agent.py`).

## Evaluating the risk classifier

`evals/cases.py` holds **100 labelled synthetic conversations**, 20 per tier,
written to include what classifiers get wrong: figures of speech ("this exam
is killing me"), worry about a *friend* rather than the student, risk that
only appears across several turns, indirect wording with no keyword ("I
sorted out who gets my stuff"), and de-escalation. Odd-numbered cases are a
dev split (used while writing the keyword rules); even-numbered cases are a
held-out test split.

Safety metrics come first, because the two errors are not equal: missing a
student at risk is worse than an unnecessary check-in.

```bash
python -m evals.run_eval --classifier keyword     # offline, free
python -m evals.run_eval --classifier claude      # needs Claude credentials
```

Keyword safety net, **held-out test split** (50 cases):

| Metric | What it means | Keyword screen |
|---|---|---|
| Alert recall | at-risk student (medium+) triggers a counselor alert | 0.70 |
| High-risk recall | ideation or worse is recognised as high+ | 0.65 |
| Imminent recall | explicit plan gets the crisis line | **0.50** |
| False-alarm rate | none/low conversation pings a counselor | 0.05 |
| Under-call rate | predicted tier lower than the true tier | 0.30 |
| Exact / within-one accuracy | | 0.68 / 0.82 |

The rules scored 0.90 imminent recall on the dev cases they were written
against and **0.50 on unseen cases**: they miss indirect wording ("I looked up
how many it would take", "I'm at the top of the parking garage"). That is why
they are only the fallback, and it sets the bar the Claude classifier has to
clear on the same split. Full confusion matrices and every misclassified case
are saved to `evals/results/`.

The Claude classifier's numbers are not in this README yet: they need API
credentials, and the run is one command (above) once they're set.

### Real-world check: psychiatrist-labelled Reddit data

The synthetic set tests the rubric; the
[Reddit C-SSRS Suicide Dataset](https://zenodo.org/records/2667859)
(Gaur et al., The Web Conference 2019, CC BY 4.0) tests real language. It has
**500 anonymised Reddit users** from r/SuicideWatch and related subreddits,
each labelled by practising psychiatrists with the Columbia Suicide Severity
Rating Scale. `evals/reddit_cssrs.py` downloads it on first run (it is never
committed), feeds each user's most recent posts (up to 8,000 characters) to
the classifier as one conversation, and scores what Momzilla should do:

| C-SSRS level | Users | Momzilla should | Keyword screen |
|---|---|---|---|
| Supportive (helping someone else) | 108 | not alert a counselor | **54% false alarms** |
| Indicator (risk factors, no ideation) | 99 | alert (medium+) | 59% alerted |
| Ideation | 171 | flag high risk (high+) | 55% flagged |
| Behavior | 77 | flag high risk | 66% flagged |
| Attempt | 45 | flag high risk | 87% flagged |
| **All at-risk users** | 392 | alert | **69% alerted** |

```bash
python -m evals.reddit_cssrs --classifier keyword             # offline, all 500 users
python -m evals.reddit_cssrs --classifier claude --limit 100  # stratified 100-user sample
```

The keyword rules were never tuned on this data, so these are held-out
numbers. They expose the rules' main blind spot: **whose** crisis is being
described. Supportive users write "please don't kill yourself" to others,
and the rules flag more than half of them. Telling those apart is the job the
Claude classifier's prompt is written for ("classify the student's own
state, not a friend's"), and this dataset is where that claim gets tested.

Caveats: these are adults posting publicly on Reddit, not students in a
private chat; every user posted in mental-health communities, so there is no
"everyday chat" level; labels are per user, not per message; 28 users' post
lists were cut off at a spreadsheet cell limit in the source file, and only
their complete posts are used. Only anonymised ids, levels and predicted
tiers are saved to `evals/results/` - never post text.

## Before real deployment

Two things are still open and need people outside engineering:

- **Clinical review** of the chat persona and the classifier's risk rubric
  by an actual counselor/mental health professional - the tiers and
  wording are a reasonable starting point, not a validated instrument.
- **Legal review** for FERPA, your state's mandatory-reporting law, and
  minors' data handling - "always a no-detail ping, even for imminent
  risk" was a deliberate product choice, but confirm it holds up against
  your jurisdiction's duty-to-warn obligations before relying on it for a
  real imminent-risk case. This is the one most likely to force a change
  to `backend/escalation.py`'s payload shape.

Technical items still worth doing before a wider rollout:

- **Clinician-reviewed eval labels for the target population.** The
  Reddit C-SSRS check uses psychiatrist labels, but on adult Reddit posts;
  the synthetic student set is labelled by the author. A counselor should
  review the student labels and add realistic (anonymized) student cases
  before the tier boundaries are trusted with real students.
- **Password reset / account recovery** for counselors - not built yet;
  today, a locked-out counselor needs someone with server access to run
  `scripts/create_counselor.py` again or reset the row directly.
- **Backups** for the Postgres database - it holds the counselor roster and
  escalation history. A managed provider (Aiven included) typically handles
  automated backups for you; confirm the retention window and that
  point-in-time recovery is actually enabled on your plan rather than
  assuming it.
- **A real notification transport beyond the dashboard** - `ConsoleNotifier`
  in `backend/escalation.py` currently only prints to the server log and
  populates `/counselor/alerts`; there's no push (email/SMS/paging) yet,
  so a counselor only finds out by checking the dashboard. Swap in a real
  transport via the same `Notifier` interface if you want a push instead
  of (or in addition to) the pull-based dashboard.

## Running it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set MOMZILLA_DATABASE_URL
ant auth login         # or set ANTHROPIC_API_KEY in .env
python scripts/create_counselor.py   # create at least one counselor account
uvicorn backend.main:app --reload --port 8000
```

`MOMZILLA_DATABASE_URL` needs a real Postgres to point at - either a local
install/Docker container, or a free-tier Aiven/Render/Supabase instance
works fine for local dev too.

Then open `frontend/index.html` in a browser for the chat UI, and
`frontend/counselor.html` to sign in as the counselor account you just
created and see alerts.

## Deploying

### Database: Aiven for PostgreSQL

1. Create a PostgreSQL service in the Aiven console (the free/cheapest plan
   is plenty for a single school's traffic).
2. Copy the service's connection string from the Aiven console (it already
   includes `sslmode=require`) and set it as `MOMZILLA_DATABASE_URL`.
3. Run `python scripts/create_counselor.py` once, pointed at that URL
   (either from your own machine if Aiven's IP allow-list permits it, or
   from wherever you deploy the app), to create the first counselor
   account. `db.init_db()` creates the tables on first run - no separate
   migration step.

### Compute: anywhere that runs a Dockerfile

Since conversation content never touches disk and everything durable now
lives in Aiven, the app container itself is stateless - no persistent
volume needed, so pretty much any host works: Render, Railway, Google
Cloud Run, a plain VPS with Docker, etc. The `Dockerfile` in this repo
builds and runs as-is on all of them; the only per-platform work is
setting these as secrets/env vars and pointing the platform at the
Dockerfile:

- `ANTHROPIC_API_KEY`
- `MOMZILLA_DATABASE_URL` (the Aiven connection string)
- `MOMZILLA_JWT_SECRET` - **must be a real random value in production**
  (`openssl rand -hex 32`); the code falls back to an insecure default
  (`backend/auth.py`) so local dev works without setup, but that default
  would let anyone forge a counselor session if left in place.
- `MOMZILLA_CORS_ORIGINS` - your actual frontend domain, not `*` (the
  default) - see `backend/main.py`.

The frontend HTML files are static - host them anywhere (GitHub Pages,
Netlify, Cloudflare Pages, or the same server via a `StaticFiles` mount)
and point `window.MOMZILLA_API_BASE` at your deployed API URL.

## Tests

```bash
pytest -q
```

40 tests. Most need nothing external: the classifier, chat agent, keyword
screen and eval metrics are tested with a fake Claude client, including every
failure path. The auth, escalation and full `/chat` tests need Postgres and are
skipped when none is reachable. CI (`.github/workflows/ci.yml`) runs all of them
against a Postgres service container on every push, plus lint and the offline
classifier eval. No test needs an Anthropic API key.

To run the Postgres tests locally:

```bash
docker run -d -p 5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=momzilla_test postgres:16
pytest -q
```

## Author

**Anandita Gupta**, Integrated M.Sc. Mathematics and Computing, BIT Mesra
· [LinkedIn](https://www.linkedin.com/in/anandita-gupta-46222b257/) · [GitHub](https://github.com/cocco-byte)
