# Exposure | jasonlab

Dark Factory Hackathon 2026 · Exposure track

Exposure turns software releases, advisories and deployment scans into a daily patch plan. A plan has to fit maintenance windows and a limited number of upgrade slots. The operations dashboard shows which deployments are exposed and when fixes are due.

**Four stages reached independent acceptance.** The band worked in one room on 20 December 2026. The only human message in the export was the initial dispatch. The first and last seat text messages (#62 to #2273) were **1h 37m 28s** apart. The full interval from dispatch to final report was **1h 38m 57s**.

| Service and launch instructions | What changed | Accepted commit | Cumulative isolated checks |
|---|---|---|---:|
| [Stage 1](stage-1/RUN.md) | Fleet API, exposure tracking, durable retries and patch plans | `43b9085` | 8/8 |
| [Stage 2](stage-2/RUN.md) | Ecosystems, shared upgrade slots and dashboard | `0ed371e` | 20/20 |
| [Stage 3](stage-3/RUN.md) | Dependencies, joint upgrades and historical queries | `86373f0` | 26/26 |
| [Stage 4](stage-4/RUN.md) | Revised advisories, delayed scans and time-limited risk acceptance | `5e040b2` | 32/32 |

These are local results on the shipped sample checks. Each row includes applicable earlier tests. Our own weighted estimate on 71 public simulated quarters was **64.7/100**. The organizers use private quarters, caps and check results. We have no official score.

## Read the repository

- [FACTORY.md](FACTORY.md) and [mandates/](mandates/) explain how to set up the four seats, send the task and verify a committed result. See [the instruction reload incident](FACTORY.md#instruction-reload-incident) before configuring Band.
- Each stage folder contains source, tests, a Dockerfile and a run guide. The Verifier checked `5e040b2` in isolation. The band’s last commit, `d25e4d8`, added a usage snapshot. [Packaging through `5552112`](FACTORY.md#follow-the-run-in-the-room) added the room export and license and refreshed usage. All four stage trees and the mandates stayed unchanged.
- The evidence files are `room.json` (full Band export) and `usage.json` (model totals). To follow a fix, count entries in `room.json`’s `messages` array from one. Start with the Engineer’s counterexample at #741, inspect `git show 050ee80`, then read #842 and #1066. [Factory measurements](FACTORY.md#time-and-model-usage) explain why final counts exceed the snapshot.

## Try Stage 4

Use a trusted, isolated machine with Docker. The test endpoints let anyone with access read or replace state, including tokens. An export checksum detects corruption but cannot authenticate a sender. Use only synthetic data here.

Use a clean checkout created with `umask 022`. The non-root container user must be able to read the copied source files. From the result root, start a disposable instance with a fresh anonymous volume. Keep this terminal open. The persistent launch commands in the stage guides all bind the same port, so run one at a time.

```sh
docker build -t exposure-demo ./stage-4
docker run --rm -p 127.0.0.1:8080:8080 -v /data exposure-demo
```

In another terminal, wait for health to return HTTP 200. The reset below **replaces all state**. Run it only on that disposable instance.

```sh
base=http://127.0.0.1:8080
curl -fsS "$base/health"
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

## Reproduce the shipped checks

Start at the result root with Git, Docker running and Python 3.12+ (`python3` by default, or set `PYTHON` to the interpreter). The container runs as `65534:65534`. If the checkout has private file modes, clone it again under `umask 022` before starting. Changing the mask cannot repair existing files. Run in a fresh shell with a writable parent directory.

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
