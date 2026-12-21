# Dark Factory Hackathon 2026 — Exposure Track

| Field | Value |
|---|---|
| **Team** | `jasonlab` |
| **Participant Role** | Participant responsibilities included configuring the seats, dispatching the task and reviewing the deliverables. |
| **Event & Track** | Dark Factory Hackathon 2026 (Starfield × BAND) · `exposure` |
| **Stages Delivered** | `stage-1/` through `stage-4/` (all four cumulative stages) |
| **Official Kickoff** | [`band-ai/starfield-buildathon-2026`](https://github.com/band-ai/starfield-buildathon-2026) · commit `4c874963df9ac43f06327dd9367e254a2c697dd1` |
| **Public Repository** | <https://github.com/jasonethicseo/dark-factory-exposure-astra> |

## Key Outcomes Summary

- **Stages completed:** All 4 cumulative stages (`stage-1/` through `stage-4/`) delivered and independently accepted (`#578`, `#1066`, `#1576`, `#2218`). `#N` is the Nth entry in [`room.json`](room.json).
- **Final-stage shipped checks:** **32 / 32** passing in isolated mode (`claimed: 4`). Cumulative results were `8/8 → 20/20 → 26/26 → 32/32`. Our own weighted estimate on 71 public simulated quarters was **64.7/100** ([method and comparison](FACTORY.md#10-control-group-comparison-and-final-candidate-selection)). We have no official score.
- **Autonomy:** **1** initial User dispatch (`#5`). The room shows no subsequent human steering, approvals or stage redispatches through the Lead’s final report (`#2273`).
- **Elapsed run time:** **1h 38m 57s** from dispatch to final report. The first and last agent text messages (`#62 → #2273`) were **1h 37m 28s** apart, our proxy for the delivery tiebreak. Events `#1–4` and `#2274–2279` lie outside both intervals.

## Overview

This repository contains an autonomous four-seat software factory (`lead-gpta`, `engineer-gpta`, `product-gpta`, `verifier-gpta`) and the four cumulative Exposure services it built in Band Desktop.

Exposure is a backend service that tracks an organization's fleet deployments, published software releases and advisories, scanner observations, open exposures with fix-by deadlines, and daily patch plans within maintenance slot budgets. Each stage extends the accepted service from the previous stage while preserving earlier stage folders unchanged:

- **Stage 1:** Deployments, releases, advisories, scans, exposures with fix-by days, durable replay, state transfer, and daily patch planning.
- **Stage 2:** Four package ecosystems with ecosystem-specific version parsing/ordering, yanks, freezes, shared-slot upgrades, and an operations browser dashboard (`/dashboard`).
- **Stage 3:** Release package dependencies (`requires`), top-level dependency attribution (`via`), and historical reads (`as_of`).
- **Stage 4:** Amended and withdrawn advisories, bounded late scans, dated knowledge queries (`known`), accepted risk (`accepted_until`), and unapplied upgrade handling.

## How to Read This Repository

| Path | What It Contains | What to Look For |
|---|---|---|
| [`FACTORY.md`](FACTORY.md) | Complete factory blueprint | Seat roles, setup, design costs, recovery cases, instruction reload warnings (Section 5), measurements and five-run comparison (Section 10). |
| [`mandates/`](mandates/) | Four generic standing mandates (`lead-gpta.md`, `engineer-gpta.md`, `product-gpta.md`, `verifier-gpta.md`) | Each file declares `Harness:`, `Model:`, and `Effort: high` on lines 1–3 and contains zero track-specific vocabulary. |
| [`room.json`](room.json) | Unedited Band full session export (`scope: full`, 2,279 events) | 51 seat text messages, reciprocal mentions in four of six seat pairs, fixes before review and four acceptance verdicts. |
| [`usage.json`](usage.json) | Model token usage collected by `harness usage` | 4 seat sessions across 2 models totaling 74,896,152 tokens after wrap-up (see [`FACTORY.md`](FACTORY.md#6-measured-time-token-usage-and-estimated-api-equivalents)). |
| [`stage-1/`](stage-1/) – [`stage-4/`](stage-4/) | Self-contained, buildable services per stage | Each directory holds its complete Python source, `Dockerfile`, `RUN.md`, and stage unit/contract tests. Earlier folders are frozen byte-for-byte once accepted. |

Room references use one-based positions in the full messages array, including tool events.

### Recommended Judge Reading Order

1. **Factory portability & design:** Read [`FACTORY.md`](FACTORY.md) and the four files in [`mandates/`](mandates/).
2. **Autonomy & teamwork trail:** Compare [`room.json`](room.json) with `git log --reverse`. Follow the Stage 2 shared-slot defect from `#741` through `git show 050ee80` to `#842` and `#1066`. For Stage 4, follow the expiry test from `#1789` to `#1800`, `#2009` and `#2218`.
3. **Model footprint:** Check [`usage.json`](usage.json) against the declared `Model:` headers in [`mandates/`](mandates/).
4. **Services & UI:** Inspect and run [`stage-1/`](stage-1/) through [`stage-4/`](stage-4/) via each folder's `RUN.md`.
5. **Comparison runs:** See [`FACTORY.md` Section 10](FACTORY.md#10-control-group-comparison-and-final-candidate-selection) for how this run compares with our custom factory, the Sol control and two runs with open-weight seats.

## Stage Progression and Accepted Revisions

Stages 2–4 each began with an unchanged copy of the preceding accepted folder, committed before the next spec was read. The copy commits are `0436c63`, `3da3b53`, and `cd1af6b`, and each accepted revision was verified on a clean detached clone in isolated mode.

| Stage | Scope Added | Accepted Commit | Room Verdict | Shipped Isolated Checks | Key Files Added / Extended |
|---|---|---|---:|---:|---|
| [`stage-1/`](stage-1/) | Fleet, feed, scans, exposures, daily patch plan, durable SQLite state with safe retries & backup transfer | `43b9085` | `#578` (`ACCEPT`) | 8 / 8 (`claimed: 1`) | `validation.py`, `fleet.py`, `service.py`, `store.py`, `server.py`, `Dockerfile`, `RUN.md` |
| [`stage-2/`](stage-2/) | Four ecosystems, version ordering, yanks, freezes, shared slots, `/dashboard` | `0ed371e` | `#1066` (`ACCEPT`) | 20 / 20 (`claimed: 2`) | `+versions.py`, `+dashboard.html`, `+test_ecosystems.py`, `fleet.py`, `store.py` |
| [`stage-3/`](stage-3/) | Release dependencies (`requires`), top-level `via`, historical `as_of` | `86373f0` | `#1576` (`ACCEPT`) | 26 / 26 (`claimed: 3`) | `+dependencies.py`, `+history.py`, `+planner.py`, `+test_dependencies.py`, `+test_history.py`, `+test_planner.py` |
| [`stage-4/`](stage-4/) | Amended/withdrawn advisories, late scans, `known`, accepted risk, failed upgrades | `5e040b2` | `#2218` (`ACCEPT`) | 32 / 32 (`claimed: 4`) | `+test_revisions.py`, `fleet.py`, `history.py`, `planner.py`, `service.py`, `store.py`, `dashboard.html` |

*Note on verification scope:* In isolated mode, each folder `stage-1/`–`stage-3/` passed all cumulative shipped suites up to its own stage and failed the next stage’s overshoot probe as required. Per the official participant guide, shipped checks represent 3%, 9%, 8%, and 6% of the full judging suites for Stages 1–4 respectively. The organizers determine held-back results, held-quarter scores and rankings.

## Running the Services and Operations Dashboard

Each stage builds a `python:3.13-slim` container with SQLite storage at `/data/exposure.db`. Check readiness with `GET /health`. Each stage’s `RUN.md` uses the same host port, so run one at a time.

| Stage | Guide | Suggested Host Port → Container Port | Named Volume | Browser Dashboard |
|---|---|---|---:|---|
| Stage 1 | [`stage-1/RUN.md`](stage-1/RUN.md) | `127.0.0.1:8080` → `8080` | `exposure-s1-data` | — |
| Stage 2 | [`stage-2/RUN.md`](stage-2/RUN.md) | `127.0.0.1:8080` → `8080` | `exposure-s2-data` | `http://127.0.0.1:8080/dashboard` |
| Stage 3 | [`stage-3/RUN.md`](stage-3/RUN.md) | `127.0.0.1:8080` → `8080` | `exposure-s3-data` | `http://127.0.0.1:8080/dashboard` |
| Stage 4 | [`stage-4/RUN.md`](stage-4/RUN.md) | `127.0.0.1:8080` → `8080` | `exposure-s4-data` | `http://127.0.0.1:8080/dashboard` |

Quick example for Stage 4 (see [`stage-4/RUN.md`](stage-4/RUN.md)):

Use a trusted, isolated machine with Docker. The test endpoints let anyone with access read or replace state, including tokens. An export checksum detects corruption but cannot authenticate a sender. Use only synthetic data here.

Use a clean checkout created with `umask 022`. The non-root container user must be able to read the copied source files. From the result root, start a disposable instance with a fresh anonymous volume. Keep this terminal open.

```sh
docker build -t exposure-demo ./stage-4
docker run --rm -p 127.0.0.1:8080:8080 -v /data exposure-demo
```

In another terminal, run the following. The loop waits until the service is ready. The reset **replaces all state**. Run it only on that disposable instance.

```sh
base=http://127.0.0.1:8080
until curl -fsS "$base/health"; do sleep 1; done
curl -fsS -H 'Content-Type: application/json' "$base/_test/reset" -d '{
  "teams":[{"team_id":"t1","token":"demo-team"}],
  "deployments":[{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3]}],
  "feed_token":"demo-feed","scanner_token":"demo-scan","ops_token":"demo-ops"}'
curl -fsS -H 'Content-Type: application/json' -H 'Authorization: Bearer demo-feed' \
  -H 'Idempotency-Key: release' "$base/releases" -d '{"package":"libz","version":"1.0.0","day":0}'
curl -fsS -H 'Content-Type: application/json' -H 'Authorization: Bearer demo-feed' \
  -H 'Idempotency-Key: advisory' "$base/advisories" -d '{"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"day":3}'
curl -fsS -H 'Content-Type: application/json' -H 'Authorization: Bearer demo-scan' \
  -H 'Idempotency-Key: scan' "$base/deployments/d1/scans" -d '{"day":4,"packages":[{"package":"libz","version":"1.0.0"}]}'
curl -fsS -H 'Authorization: Bearer demo-ops' "$base/exposures"
```

Expect one exposure on `d1` for `A1`, opened on day 4 and due on day 34. Open [the dashboard](http://127.0.0.1:8080/dashboard), enter `demo-ops` and press Enter or click **Open dashboard**. Stop the disposable instance with Ctrl+C in the first terminal.

- **Using `/dashboard` (Stages 2–4):** Use **Ecosystem** to filter exposures and **Refresh** to reload fleet state.
- **Persistence & backup security:** Attach each named volume to only one instance at a time. `docker restart` preserves committed state. Protect `GET /_test/export` backups like credentials.

## Reproducing the Offline and Isolated Harness Checks

Start at the result root with Git, Docker running and Python 3.12+ (`python3` by default, or set `PYTHON` to the interpreter, for example `export PYTHON=python3.12` when the macOS default is older). The container runs as `65534:65534`. If the checkout has private file modes, clone it again under `umask 022` before starting. Changing the mask cannot repair existing files. Run in a fresh shell with a writable parent directory.

```sh
set -eu
umask 022
RESULT="$PWD"
WORK="$(mktemp -d "$PWD/../exposure.XXXXXXXX")"
cd "$WORK"
git clone https://github.com/band-ai/starfield-buildathon-2026.git kit
cd kit
git checkout --detach 4c874963df9ac43f06327dd9367e254a2c697dd1
"${PYTHON:-python3}" -m venv .venv
. .venv/bin/activate
python -m pip install -r harness/requirements.txt
python -m harness check "$RESULT" --track exposure
python -m harness run --track exposure --repo "$RESULT" --all --mode isolated --out "$WORK/checks"
```

The first command after installation checks repository evidence and layout. The second builds the services and runs isolated tests. Look for each folder claiming its own stage. The harness also probes earlier folders against the next suite to detect overshoot. It does not produce the public estimate above.
