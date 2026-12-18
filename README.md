# Juniper

Juniper is the Python orchestrator behind a multi-agent system that one operator
uses to run a small holding company, Juniper Rose, and the youth nonprofit it
funds, Heart of Juniper.

It is public as a reference for one question: how do you keep agents safe to
leave running when there is no team watching them? This repo holds the parts I
have built toward an answer: a calibrated human-approval gate, a write-ahead
log, a circuit breaker, PII redaction, permission guards and capability-based
routing. Some of them run in my system today. Others are written but not
connected yet. The table below says which.

## Status

| Part | State today |
|---|---|
| Capability router | In use. The orchestrator routes tasks with it. |
| Write-ahead log, circuit breaker | In use in the knowledge-graph loop. The breaker wraps its database calls and the log wraps its writes. |
| Calibrated approval gate | Written and tested. Not connected: the agent loop still decides with fixed confidence thresholds. |
| PII redactor | Written. Nothing calls it yet. |
| Permission guard | Written. Nothing calls it yet. |
| Keyword fallback search | Connected, but fails on real queries. See [Known limitations](#known-limitations). |

- It runs one system: mine, deployed on Railway.
- It is not packaged. There are no releases and nothing is published to PyPI
  or npm. Most of the code expects a specific Supabase schema.
- The utilities in `src/utils/` and the router use only the standard library.
- Test coverage is thin: one test file, covering the approval gate's math.

Read [Known limitations](#known-limitations) before you build on it.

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

## The parts

### Calibrated approval gate

`agents/decision_gate.py` and `agents/recalibrate_gate.py`

Decides whether an agent action runs on its own or waits for a human. It is
written and tested but not connected: `agents/juniper.py` still uses the fixed
thresholds in `agents/config.py`.

```
z  ->  p = sigmoid(A*z + B)  ->  p > tau ? auto-execute : queue for a human
```

- The score stays in log-odds until the final step, so the threshold reads as
  odds. `tau = 0.95` would mean "act alone only above 19:1 odds of being
  right." The default is 0.80.
- Labels come from two places. A human's approve or reject on a queued item is
  pulled back as a label (`sync_outcomes_from_hitl`). An action that ran on
  its own has to be labelled by whatever observes the result
  (`record_outcome`). Without that second source the fit only sees the cases
  that were queued, and the refit report warns about it.
- `recalibrate_gate.py` refits `A` and `B` with Platt scaling on labelled
  decisions, then re-derives `tau` from a target precision. It is written to
  run nightly. Nothing in this repo schedules it yet.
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
| `circuit_breaker.py` | Thread-safe breaker with closed, open and half-open states. Defaults: 3 failures inside 60 s opens it, then 30 s before a probe call. A call slower than 3 s counts as a failure; the call itself is not interrupted. |
| `wal.py` | Write-ahead log in a JSONL file. Append before a write, commit after it, replay uncommitted entries later. |
| `pii_redactor.py` | Scrubs emails, phone numbers, SSNs and card numbers from strings, dicts and lists. Uses Presidio for name detection if it is installed, regex alone if not. Meant to run before content is stored; nothing calls it yet. |
| `permission_guard.py` | Per-agent allowlists for data namespaces and environment variables. Violations raise and are written to an audit log. Nothing calls it yet. |
| `fallback_search.py` | Keyword search over a local JSONL cache, for when vector search or the database is down. It currently fails on real queries; see [Known limitations](#known-limitations). |

### Capability router

`src/manifest_router.py` with `workflows/agents/MANIFEST.json`

The manifest declares 17 agents, 124 distinct capabilities and 7 governance
gates. Its routing index lists 66 of those capabilities. Given one of them, or
free text, the router returns the owning agent, its model tier, the gates to
attach, and whether the call needs human approval.

It returns `None`, and the caller escalates to a human rather than guessing,
when a capability is not in the index, when it has two owners, or when a
free-text match ties. The manifest is reloaded when the file changes, so edits
do not need a restart.

## Repository layout

| Path | Contents |
|---|---|
| `src/` | Event-bus orchestrator (`python -m src`). Polls an event table, dispatches to tools, routes tasks, and re-submits uncommitted write-ahead-log entries after a restart. |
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

You need a Supabase project and API keys. The Python entry points stop at
startup if their Supabase variables are missing. The MCP server stops if the
key is missing; set `SUPABASE_URL` yourself as well, because the server has a
default URL built in.

Read [Known limitations](#known-limitations) first: the SQL in this repo does
not create every table the code reads.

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
| `SUPABASE_URL` | all | Set it for every entry point. |
| `SUPABASE_SERVICE_ROLE_KEY` | `src/`, `agents/heartbeat.py` | Required by `src/`. |
| `SUPABASE_SERVICE_KEY` | `agents/`, `mcp/` | Required. Same kind of key as above under an older name. |
| `ANTHROPIC_API_KEY` | `src/`, `agents/` | Model calls. |
| `OPENAI_API_KEY` | `agents/`, `mcp/` | Embeddings, and the chat models behind the MCP `retrieve` tool. |
| `JUNIPER_WAL_PATH` | `src/` | Where the write-ahead log lives. Set this when running outside the container. |
| `PERMISSION_AUDIT_LOG` | `src/utils/permission_guard.py` | Audit log path. Defaults to `permission_audit.log`. |
| `GITHUB_WEBHOOK_SECRET` | `agents/webhook.py` | Verifies webhook signatures. If it is unset, signatures are not checked, so always set it. |
| `RESEND_API_KEY`, `ALERT_EMAIL` | `agents/heartbeat.py` | Alert when the orchestrator goes quiet. |

The service key bypasses row-level security. Keep it in your host's secret
store and never commit it.

## Known limitations

- **Three parts are not connected.** The approval gate, the PII redactor and
  the permission guard exist, but nothing in the running system calls them
  yet.
- **Fallback search fails on real queries.** `src/utils/fallback_search.py`
  raises `AttributeError` for any query that matches a cached entry, and it
  reads a `thought` field while the cache holds rows keyed `content`. Only the
  empty-query path works (it returns the most recent entries), and that is the
  only way the orchestrator calls it.
- **The schema here is incomplete.** The SQL in `supabase/` creates the core
  tables. The `src/` orchestrator also reads tables that a companion
  application creates (for example `agent_learning_bus`, `kg_nodes`,
  `confidence_thresholds`), and `agents/` reads a few more (for example
  `agent_action_log`, `junior_rules`). That application is not in this repo,
  so neither will run end to end from a fresh database yet.
- **The router covers about half the manifest.** 66 of the 124 declared
  capabilities are in the routing index. The rest return `None`.
- **Two generations of code.** `agents/` and `src/` have separate dependency
  files (`requirements.txt` and `pyproject.toml`) and name the service key
  differently.
- **Paths assume the container layout.** The router's default manifest path
  and the write-ahead log's default path resolve one level above the repo in a
  plain clone. Pass `manifest_path` and set `JUNIPER_WAL_PATH` when running
  locally. Importing `circuit_breaker.py` also creates a `logs/` directory one
  level above the repo and configures logging, and the fallback search keeps
  its cache in `data/` one level above the repo. Those two have no setting.
- **Some pieces only work against my project.** `agents/heartbeat.py` refuses
  to run unless `SUPABASE_URL` is one specific project, and `mcp/server.ts`
  falls back to a built-in project URL when `SUPABASE_URL` is unset.
- **One undeclared dependency.** `src/tools/alfred.py` uses `yfinance`, which
  `pyproject.toml` does not list. Without it that tool returns an error.
- **Thin tests.** Only the gate's math has checks. The utilities and the
  router have none yet.
- **Not general purpose.** Agent names, namespaces and table names are
  specific to one business.

## Roadmap

1. Fix the defects listed above, and connect the approval gate, the PII
   redactor and the permission guard to the running system.
2. Move the approval gate and the utilities into standalone packages, each
   with its own tests, that run without this database or these agents.
3. Write the architecture down, with a runnable local example.

## Contributing

Issues and pull requests are welcome. This is a one-person project, so replies
may be slow.

## License

[MIT](LICENSE)
