# Juniper

Juniper is the Python orchestrator behind a multi-agent system that one operator
uses to run a small holding company, Juniper Rose, and the youth nonprofit it
funds, Heart of Juniper.

It is public as a working reference for one question: how do you keep agents
safe to leave running when there is no team watching them? The answer in this
repo is a set of small parts: a calibrated human-approval gate, a write-ahead
log, a circuit breaker, PII redaction, permission guards and capability-based
routing.

## Status

- It runs one system: mine, deployed on Railway.
- It is not packaged. There are no releases and nothing is published to PyPI
  or npm. Most of the code expects a specific Supabase schema.
- The parts listed under [Reusable parts](#reusable-parts) have no third-party
  dependencies and can be lifted out today.
- Test coverage is thin: one test file, covering the approval gate's math.

See [Known limitations](#known-limitations) before you build on it.

## Try it without credentials

These need Python 3.11 or newer and nothing else. No install, no database.

Run the approval gate's checks (14 checks, standard library only):

```sh
git clone https://github.com/bkal169/juniper.git
cd juniper
python agents/test_decision_gate.py
```

Redact PII from a string:

```sh
python -c "from src.utils.pii_redactor import redact_pii; print(redact_pii('Call 941-555-0182 or mail jane.doe@example.com'))"
# Call [PHONE] or mail [EMAIL]
```

Ask the router which agent owns a capability:

```sh
python -c "
from src.manifest_router import route_capability
d = route_capability('kill-case-builder', manifest_path='workflows/agents/MANIFEST.json')
print(d.agent_id, d.cost_tier, d.governance_gates, d.requires_hitl)
"
# junior opus-required ['junior-kill-case'] True
```

## Reusable parts

### Calibrated approval gate

`agents/decision_gate.py` and `agents/recalibrate_gate.py`

Decides whether an agent action runs on its own or waits for a human.

```
z  ->  p = sigmoid(A*z + B)  ->  p > tau ? auto-execute : queue for a human
```

- The score stays in log-odds until the final step, so the threshold reads as
  odds. `tau = 0.95` means "act alone only above 19:1 odds of being right."
- The human's approve or reject on a queued item is the training label. There
  is no separate labelling step.
- A nightly job refits `A` and `B` with Platt scaling on resolved decisions,
  then re-derives `tau` from a target precision.
- Guardrails on the refit: a minimum sample count, a floor that `tau` cannot
  drop below, and a cap on how far `tau` can move in one run.
- A batch with only approvals or only rejections falls back to the identity
  calibration instead of producing infinities.

The math functions are pure. The module imports a Supabase client when loaded,
so to use the math alone you either lift the functions or stub `config` the way
`agents/test_decision_gate.py` does.

### Resilience utilities

`src/utils/` — standard library only.

| File | What it does |
|---|---|
| `circuit_breaker.py` | Thread-safe breaker with closed, open and half-open states. Defaults: 3 failures inside 60 s opens it, 30 s before a probe call, 3 s call timeout. |
| `wal.py` | Write-ahead log in a JSONL file. Append before a write, commit after it, replay uncommitted entries at startup. |
| `pii_redactor.py` | Scrubs emails, phone numbers, SSNs and similar patterns from strings, dicts and lists before they are stored. Uses Presidio for name detection if it is installed, regex alone if not. |
| `permission_guard.py` | Per-agent allowlists for data namespaces and environment variables. Violations raise and are written to an audit log. |
| `fallback_search.py` | BM25-style keyword search over a local JSONL cache, for when vector search or the database is down. |

### Capability router

`src/manifest_router.py` with `workflows/agents/MANIFEST.json`

The manifest declares 17 agents, 66 capabilities and 7 governance gates. Given
a capability (or free text), the router returns the owning agent, its model
tier, the gates to attach, and whether the call needs human approval. When
nothing matches, or two capabilities tie, it returns `None` and the caller
escalates to a human rather than guessing. The manifest is reloaded when the file
changes, so edits do not need a restart.

## Repository layout

| Path | Contents |
|---|---|
| `src/` | Event-bus orchestrator (`python -m src`). Polls an event table, dispatches to tools, routes tasks, replays the write-ahead log at startup, flushes it on SIGTERM. |
| `src/tools/` | Integrations the orchestrator calls: research, market data, image analysis, and a queue for outbound actions that always waits for approval. |
| `src/utils/` | The resilience utilities above. |
| `agents/` | The earlier agent loop, built on LangGraph: the orchestrator, an adversarial critic that reviews its decisions, a scheduler, a GitHub webhook ingest, a heartbeat monitor and the approval gate. |
| `mcp/` | TypeScript MCP server with six tools: `capture`, `search`, `retrieve`, `list_recent`, `weekly_digest`, `stats`. |
| `supabase/` | SQL for the core tables: stored thoughts, the human-approval queue, audit and calibration records. |
| `workflows/agents/MANIFEST.json` | The capability manifest. |
| `vault-init/` | Starter files for the Obsidian vault the system reads from. |
| `scripts/` | Helper scripts (graph sync, context-sync setup, a git hook). |
| `CONTEXT_SYNC.md`, `.mcp.json` | Optional memory backend for AI coding assistants working in this repo. |
| `docs/ROLES.md`, `HANDOFF.md`, `WAKEUP.md` | Notes from an earlier stage of the project. Kept as history; parts are out of date. |

## Running the full system

You need a Supabase project and API keys. Every entry point below stops at
startup if its Supabase variables are missing. Read
[Known limitations](#known-limitations) first: the SQL in this repo does not
create every table the code reads.

**Orchestrator (`src/`)**

```sh
pip install poetry
poetry install --only main --no-root
poetry run python -m src
```

The `Dockerfile` builds this service.

**Agent loop (`agents/`)**

```sh
pip install -r requirements.txt
python agents/juniper.py       # orchestrator
python cron_main.py            # scheduler
python -m agents.webhook       # GitHub webhook ingest
```

Apply `supabase/schema.sql`, `supabase/schema_juniper.sql` and
`supabase/schema_decision_calibration.sql` first. Run all commands from the
repository root.

**MCP server (`mcp/`)**

```sh
cd mcp
npm install
npm run build
node dist/server.js
```

### Environment variables

| Variable | Used by | Notes |
|---|---|---|
| `SUPABASE_URL` | all | Required. Set it for every entry point. |
| `SUPABASE_SERVICE_ROLE_KEY` | `src/` | Required. |
| `SUPABASE_SERVICE_KEY` | `agents/`, `mcp/` | Required. Same kind of key as above under an older name. |
| `ANTHROPIC_API_KEY` | `src/`, `agents/` | Model calls. |
| `OPENAI_API_KEY` | `agents/`, `mcp/` | Embeddings. |
| `JUNIPER_WAL_PATH` | `src/` | Where the write-ahead log lives. Set this when running outside the container. |
| `PERMISSION_AUDIT_LOG` | `src/` | Audit log path. Defaults to `permission_audit.log`. |
| `GITHUB_WEBHOOK_SECRET` | `agents/webhook.py` | Verifies webhook signatures. |
| `RESEND_API_KEY`, `ALERT_EMAIL` | `agents/heartbeat.py` | Alert when the orchestrator goes quiet. |

The service key bypasses row-level security. Keep it in your host's secret
store and never commit it.

## Known limitations

- **The schema here is incomplete.** The SQL in `supabase/` creates the core
  tables. The `src/` orchestrator also reads tables that a companion
  application creates (for example `agent_learning_bus`, `kg_nodes`,
  `confidence_thresholds`), and `agents/` reads a few more (for example
  `agent_action_log`, `junior_rules`). That application is not in this repo,
  so neither will run end to end from a fresh database yet.
- **Two generations of code.** `agents/` and `src/` have separate dependency
  files (`requirements.txt` and `pyproject.toml`) and name the service key
  differently.
- **Paths assume the container layout.** The router's default manifest path
  and the write-ahead log's default path resolve one level above the repo in a
  plain clone. Pass `manifest_path` and set `JUNIPER_WAL_PATH` when running
  locally.
- **Thin tests.** Only the gate's math has checks. The utilities and the
  router have none yet.
- **Not general purpose.** Agent names, namespaces and table names are
  specific to one business.

## Roadmap

1. Move the approval gate and the resilience utilities into standalone
   packages that run without this database or these agents.
2. Give each package its own tests.
3. Write the architecture down, with a runnable local example.

## Contributing

Issues and pull requests are welcome. This is a one-person project, so replies
may be slow.

## License

[MIT](LICENSE)
