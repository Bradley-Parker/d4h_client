# Agent notes — sar_d4h_client

Shared D4H Team Manager API v3 helpers for SAR tooling. Raw / unreleased.

## Boundaries

- **Do edit here** for reusable D4H HTTP, context, roster indexing, attendance, and name-key helpers.
- **Do not put here** Connect Rocket sync rules, CalTopo audit UX, org YAML loaders, or one-off CLI flags.
- Prefer a new method on `D4HClient` only when a second consumer would call the same endpoint the same way.

## Workspace

Consumers install this package editable (`pip install -e ../sar_d4h_client`). Source is not copied into those repos. Open `sar_d4h_client` in the same multi-root workspace so agents can read and patch the real client files.

## Layout

- `d4h_client.py` — `D4HClient`, `D4HAPIError`
- `name_utils.py` — name normalization / match keys
- `d4h_probe.py` — read-only probe script
- `README.md` — human install/usage

## Auth reminder

`D4H_PAT` is required. Context: args → `D4H_CONTEXT`/`D4H_CONTEXT_ID` → `whoami`. Team exclusions for operational roster come from `exclude_teams=` or `D4HClient.EXCLUDED_TEAMS`; do not import consumer `sar_config` into this package.
