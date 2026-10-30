# sar_d4h_client

Shared **D4H Team Manager API v3** client for internal SAR tooling.

Raw / unreleased — not on PyPI. Requires Python 3.9+. Install via editable path or git URL.

## In scope / out of scope

| In this repo | Not in this repo |
|--------------|------------------|
| Auth, context, HTTP `get_request` | Connect Rocket sync policy |
| Member/team/attendance endpoints | CalTopo audit UI / matching rules |
| Operational roster helpers | Org YAML (`sar_config`) |
| Cross-system name key helpers | Consumer CLI scripts |

Business logic stays in consumer projects. Prefer extending this client only when another project would reuse the same API call.

## Consumers

| Project | Path (sibling) |
|---------|----------------|
| CR D4H Auto Sync | `../CR D4H Auto Sync` |
| caltopo-d4h-role-sync | `../caltopo-d4h-role-sync` |

Open those folders **and** this repo in one Cursor / VS Code multi-root workspace when changing the client from a consumer task.

## Install (sibling project)

```bash
pip install -e ../sar_d4h_client
```

Or list in the consumer `requirements.txt`:

```
-e ../sar_d4h_client
```

## Modules

| Module | Role |
|--------|------|
| `d4h_client.py` | `D4HClient`, `D4HAPIError` |
| `d4h_costing.py` | `D4HCostingClient`, `D4HCostingError` (undocumented costing AJAX web API) |
| `d4h_costing_poc.py` | CLI PoC to retrieve and edit activity costing (event 355917) |
| `name_utils.py` | `normalize_name_loose`, `name_match_keys`, `names_loosely_match` |
| `d4h_probe.py` | Read-only auth / roster shape check (run as a script) |

## Usage

```python
from d4h_client import D4HClient, D4HAPIError
from name_utils import name_match_keys, normalize_name_loose

client = D4HClient()  # D4H_PAT required; context via args, env, or whoami
roster = client.get_operational_members(
    exclude_teams=("Restigouche",),  # or omit for D4HClient.EXCLUDED_TEAMS
)
```

### Public surface (common)

| API | Purpose |
|-----|---------|
| `D4HClient(...)` | Auth + context resolution |
| `get_request` / `list_members` / `get_member` | Core HTTP + members |
| `get_members_by_email` / `get_members_by_name_keys` | Indexes for matching |
| `get_team` / `get_team_id_to_title` | Team metadata |
| `whoami` / `resolve_context` | Context discovery |
| `get_operational_members` | Normalized operational roster |
| `get_all_attendees` / `get_attendee_member_details` | Incident attendance |
| `member_email` / `member_name` | Field helpers |
| `D4HAPIError` | HTTP / payload errors |
| `name_utils.*` | Loose “Last, First” ↔ “First Last” keys |

### Env vars

| Variable | Purpose |
|----------|---------|
| `D4H_PAT` | API personal access token (required for API v3) |
| `D4H_CONTEXT` | Optional, e.g. `organisation` |
| `D4H_CONTEXT_ID` | Optional context id |
| `D4H_SESSION_COOKIES` | Web session cookies string (for undocumented costing Web API) |
| `D4H_USERNAME` | Web login username (alternative to session cookies) |
| `D4H_PASSWORD` | Web login password (alternative to session cookies) |
| `D4H_SUBDOMAIN` | D4H team subdomain (default: `nbgsara`) |

Context resolution order: constructor args → env vars → `whoami` (prefer organisation).

### Probe & Costing PoC

From this directory (or any cwd with a usable `.env`):

```bash
# Read-only API v3 roster probe
python d4h_probe.py

# Activity Costing PoC (retrieves & updates costing for test event 355917)
python d4h_costing_poc.py --event-id 355917 --dry-run
python d4h_costing_poc.py --event-id 355917

# Direct one-way push (bypasses GET fetch requirement)
python d4h_costing_poc.py --event-id 355917 --force-push
```

Loads `.env` from the current working directory if present (does not override existing env vars).
