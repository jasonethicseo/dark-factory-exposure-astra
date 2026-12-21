# Factory Architecture and Operations Guide (`FACTORY.md`)

This document describes the four-seat autonomous software factory used for our Exposure submission in enough detail for another team to stand up the same factory on a fresh machine or point it at a different multi-stage specification. Sections 1–7 document the submitted factory and its single measured run. Sections 8–10 cover the participant’s initial design philosophy, lessons from separate development experiments and the comparison behind final candidate selection.

## 1. Factory Roster and Mandate Provenance

The factory consists of four Band Desktop coding-agent seats operating in a single collaboration room. Three seats build and integrate software with exclusive per-task file ownership; the fourth seat is an independent acceptance authority whose mandate prohibits production edits.

| Seat | Mandate File | Harness | Model | Effort | Ownership | Authored Stage Commits | Measured Tokens |
|---|---|---|---|---|---|---:|---:|
| `lead-gpta` | [`mandates/lead-gpta.md`](mandates/lead-gpta.md) | Codex | `gpt-6.3-astra` | `high` | Interfaces, validation, versions, shared plans, dependencies and deadlines | 10 (7 implementation + 3 copies) | 22,220,073 |
| `engineer-gpta` | [`mandates/engineer-gpta.md`](mandates/engineer-gpta.md) | Codex | `gpt-6.3-astra` | `high` | HTTP, SQLite, migration, history and revisions | 4 | 12,378,134 |
| `product-gpta` | [`mandates/product-gpta.md`](mandates/product-gpta.md) | Codex | `gpt-6.3-astra` | `high` | Exposure lifetimes, planning, risk expiry and dashboard | 4 | 14,449,816 |
| `verifier-gpta` | [`mandates/verifier-gpta.md`](mandates/verifier-gpta.md) | Claude Code | `claude-opus-5-5` | `high` | Independent clean-clone review, isolated runs, probes and verdicts | 0 | 25,848,129 |

### How the Mandates Were Produced

We used four generic standing mandates from a GPT-generated design pack. Relative to the Sol run, we preserved each mandate body byte for byte from line 4 onward and changed only Product’s model header. We adapted the dispatch to the track, specification paths, workspace and seat handles.

- `lead-gpta.md` — unchanged (`Codex` / `gpt-6.3-astra`, `high`).
- `engineer-gpta.md` — unchanged (`Codex` / `gpt-6.3-astra`, `high`).
- `product-gpta.md` — `Model:` changed from `gpt-6.2-sol` to `gpt-6.3-astra` (`Codex`, `high`).
- `verifier-gpta.md` — unchanged (`Claude Code` / `claude-opus-5-5`, `high`).
- The official offline validator (`harness check --track exposure`) confirmed zero track-specific vocabulary violations across all four mandates.

## 2. Design Choices, Trade-offs, and Costs

| Design Choice | Rationale | Observed Trade-off / Cost |
|---|---|---|
| **Generic mandates + track-specific dispatch** | Keeps all problem-specific details (paths, track, stage sequence) out of `mandates/`, so the same four mandate bodies transfer to another multi-stage specification without track-specific edits. | Main implementation and verification handoffs inside the room paste the full active specification rather than relying on standing instructions. |
| **Single room + single upfront dispatch** | Separate rooms required a human dispatch at each stage. One message started all four stages and carried earlier interface decisions forward. | Longer sessions increase the risk of quota limits and instruction reload failures. |
| **Active-implementer Lead + exclusive file ownership** | All three builders contributed to every stage. Excluding copies, Lead, Engineer and Product accounted for 21.0%, 41.8% and 37.1% of lines added plus deleted in stage folders. | Interface changes required coordination. Product asked to reuse the release interval calculation at #1271. The Lead exposed it in `770f20a` and confirmed it at #1326. |
| **Cross-family independent Verifier (`Claude Code` / `claude-opus-5-5`)** | We expected models in the same family to miss similar mistakes. We did not measure that effect. | The Verifier used 25,848,129 tokens. Other work could continue during its four review windows (Section 6). |
| **Full cumulative spec in main handoffs** | Each seat can check work outside its own files against the original rules, as the Engineer did in Stage 2. | Longer prompts contribute to input volume. Cache reads totaled 73,391,687 tokens across all work. |

*Attribution caveat:* Because this submission reflects one complete run, observed token and time figures cannot be causally decomposed into the isolated effect of any single design choice.

### What We Tried, Discarded, or Adjusted

- **Checkout permissions.** A restrictive file mask left the non-root service unable to read source in a later packaging check. A fresh clone under `umask 022` passed the isolated rerun with the same stage trees.
- **Usage collection.** We refreshed the snapshot after all four seats finished to include the reporting turns (Section 6).

*Scope note:* Both adjustments concerned packaging. Sections 9–10 distinguish the separate development experiments.

## 3. Standing Up This Factory from Scratch

Another team can stand up this factory from `FACTORY.md` and `mandates/` alone by following these steps. Set permissions, resource limits and stop conditions before dispatch.

### Step 1 — Host Prerequisites and Harness Setup

Use Band Desktop, subscriptions for both runtimes, Git, Python 3.12+ and running Docker. Our macOS host ran Codex `0.179.0` and Claude Code `2.1.351`. Docker `28.4.0` ran in a dedicated ARM64 VM (4 CPUs, 8 GiB). The harness gives each isolated service 2 CPUs, 3 GiB and no outbound network.

Start at this repository’s root in a fresh POSIX shell with a writable parent directory. Keep that shell for dispatch and packaging. Set `BOOTSTRAP_NAME` and `BOOTSTRAP_EMAIL` to a public-safe Git identity. If `python3` is older than 3.12, as on default macOS, set `PYTHON` (for example `PYTHON=python3.12`). To rename seats, change the four defaults below before running the block. Use lowercase letters, digits and hyphens. Names must stay distinct after removing hyphens.

```sh
set -eu
umask 022
: "${BOOTSTRAP_NAME:?Set a Git name}" "${BOOTSTRAP_EMAIL:?Set a Git email}"
LEAD=lead-gpta
ENGINEER=engineer-gpta
PRODUCT=product-gpta
VERIFIER=verifier-gpta
SOURCE="$PWD"
W="$(mktemp -d "$PWD/../factory.XXXXXXXX")"
W="$(cd "$W" && pwd -P)"
K="$W/starfield-buildathon-2026"
R="$W/result"
C="$W/checks"
git clone https://github.com/band-ai/starfield-buildathon-2026.git "$K"
cd "$K"
git checkout --detach 4c874963df9ac43f06327dd9367e254a2c697dd1
"${PYTHON:-python3}" -m venv .venv
. .venv/bin/activate
python -m pip install -r harness/requirements.txt
python -m playwright install chromium  # On Linux add --with-deps if libraries are missing
python -m harness --help
docker info
```

### Step 2 — Clean Repositories and Isolation

Continue in the same shell. `K` is Kickoff, `R` is Result and `C` is Checks.

```sh
mkdir "$C"
git init -b main "$R"
mkdir "$R/mandates"
cp "$SOURCE/mandates/lead-gpta.md" "$R/mandates/$LEAD.md"
cp "$SOURCE/mandates/engineer-gpta.md" "$R/mandates/$ENGINEER.md"
cp "$SOURCE/mandates/product-gpta.md" "$R/mandates/$PRODUCT.md"
cp "$SOURCE/mandates/verifier-gpta.md" "$R/mandates/$VERIFIER.md"
git -C "$R" add mandates
git -C "$R" -c user.name="$BOOTSTRAP_NAME" -c user.email="$BOOTSTRAP_EMAIL" commit -m "Install seat mandates"
printf 'Kickoff %s\nResult %s\nChecks %s\n' "$K" "$R" "$C"
printf '%s\n' "$R"/mandates/*.md
```

Before starting the judged run, prepare the following.

1. Start from a fresh Band room and empty saved/shared agent memory.
2. Remove unrelated instructions and skills. Include any standing instructions from `CLAUDE.md`, `AGENTS.md` or skills in the generic mandates.
3. Keep all credentials outside the workspace and its Git history.
4. Limit access to Kickoff, Result, Checks and the required tools. Use dedicated Docker resources.

### Step 3 — Configure the Four Band Desktop Seats

1. Create seats under the four chosen names. Use the roster’s runtimes, models and effort. Bind each seat to its printed absolute mandate path. Verify the filename matches its Band name and check the header from that seat. Keep the paths stable.
2. Use separate runtime homes and fresh sessions. Use subscription sign-in only, disable paid overages and provider fallback, and check quotas.
3. Share the `main` checkout among builders. In each builder’s environment set `GIT_AUTHOR_NAME` and `GIT_COMMITTER_NAME` to its seat name and both `GIT_AUTHOR_EMAIL` and `GIT_COMMITTER_EMAIL` to a public-safe address. Give the Verifier read access to Result and write access to Checks.

Start each seat in Kickoff with its virtual environment active. Allow Band, kit commands, local tests and browser checks. Practice mentions, replies, shared tasks, file reads, suspend/resume and unattended permissions in a disposable room before opening the judged room with four fresh sessions.

### Step 4 — Dispatch the Run (Only Human Input)

Print the dispatch in the setup shell. Its wording is the message we sent (#5), with our paths and handles replaced by variables. Set `BAND_PREFIX` to the common owner prefix with its separator if needed, otherwise leave it unset. Check the rendered handles against Band and select the actual mentions when sending the whole message to the Lead.

```sh
cat <<TASK
@${BAND_PREFIX:-}$LEAD

Execute an autonomous software factory run using the configured seats and their standing mandates.

## Objective
Build and independently verify the complete sequence of deliverables defined by the supplied challenge specifications.
Maximize specification conformance, product quality, meaningful collaboration, reproducibility, and resource efficiency.

## Environment
Kickoff repository: $K
Result repository: $R
Verification output directory: $C
Track: exposure
Configured seats: @${BAND_PREFIX:-}$LEAD, @${BAND_PREFIX:-}$ENGINEER, @${BAND_PREFIX:-}$PRODUCT, @${BAND_PREFIX:-}$VERIFIER.
Use only the authorized subscription-backed model runtimes. Do not purchase additional capacity.

## Specification Sequence
1. challenges/exposure/spec/stage-1.md
2. challenges/exposure/spec/stage-2.md
3. challenges/exposure/spec/stage-3.md
4. challenges/exposure/spec/stage-4.md
Open each specification only when its stage begins.
Do not inspect future specifications in advance.

## Delivery Requirements
Produce one independently buildable service in each completed stage directory.
Each completed stage must contain its complete source, Dockerfile, and RUN.md.
Extend a copy of the previous accepted stage. Preserve earlier stages unchanged.
Follow the official participant guide and applicable evaluation rules.
Use the provided verification harness without modifying it. Perform independent specification-derived verification in addition to the provided checks.
Run final stage verification in isolated mode.
Preserve the complete collaboration history and original authored commits.

## Autonomy
Resolve all implementation, coordination, and verification decisions within the factory.
Do not ask the human for steering, approval, clarification, debugging assistance, or additional instructions during the run.
The Lead owns coordination and integration. The Verifier owns independent acceptance.

## Stop Conditions
Stop when all stages have been independently accepted, or when a genuine blocker makes further compliant progress impossible within the available authority and resources.
Preserve the last verified deliverable.
Report completed stages, exact accepted revisions, verification evidence, unresolved limitations, and observed resource usage.

Begin with stage 1.
TASK
```

Send nothing further until the Lead’s final report. For a different problem, change the track, specifications, deliverables, verification commands and stop conditions while keeping the mandates generic.

### Step 5 — Post-Run Export, Collection, and Post-Publication Verification

1. In the Band console, choose **Download → Download full session** after all seats finish. Save the unmodified export as `room.json` in Result and review it for sensitive data.
2. In the setup shell set `LEAD_HOME`, `ENGINEER_HOME`, `PRODUCT_HOME` and `VERIFIER_HOME` to four distinct runtime directories containing `sessions` or `projects`. Repeating a directory counts its sessions twice.

   ```sh
   cd "$K"
   . .venv/bin/activate
   python -m harness usage "$R" --home "$LEAD_HOME" --home "$ENGINEER_HOME" \
     --home "$PRODUCT_HOME" --home "$VERIFIER_HOME" --out "$R/usage.json"
   ```

   Without `--home` the kit searches only `.claude*` and `.codex*` directories in the user’s home. Check the session list, last timestamps and recorded workspace path before publication. Rerun with `--exclude` followed by the session ID for each practice-room or unrelated session. Only Claude Code and Codex logs count. For other harnesses report the model, tokens or time, spend and any local hardware in `FACTORY.md`. For open weights include the exact `Model:` and `Provider:` in the mandate.
3. Write `README.md` and `FACTORY.md` yourself in Result. Commit the four files separately from the stage history and verify a fresh copy.

   ```sh
   git -C "$R" add README.md FACTORY.md room.json usage.json
   git -C "$R" -c user.name="$BOOTSTRAP_NAME" -c user.email="$BOOTSTRAP_EMAIL" commit -m "Package run evidence and guides"
   umask 022
   FINAL="$(mktemp -d "$C/package.XXXXXXXX")"
   git clone --no-local "$R" "$FINAL/result"
   python -m harness check "$FINAL/result" --track exposure
   python -m harness run --track exposure --repo "$FINAL/result" --all --mode isolated --out "$FINAL/isolated"
   ```

   Once publication is authorized, push the original history intact. Repeat both checks on a fresh public clone with a new output directory. Follow each `RUN.md` and exercise the dashboard. Submit the public URL, presentation and video through the event channel and keep the receipt.
4. **Presentation and demo video:** Explain the design, cost, a failure and recovery, and the stage reached. Record the working room in Band Desktop or the Band console, a handoff between seats, and the resulting service.

## 4. Stage Dispatch, Handoff, and Acceptance Lifecycle

Inside the room, every stage follows the same structured loop:

1. **Stage opening & decomposition:** `lead-gpta` opens the newly authorized `stage-N.md` (without opening future stages), establishes module boundaries and exclusive file ownership, and posts main implementation assignments with the full cumulative specification to `engineer-gpta` and `product-gpta`.
2. **Parallel implementation & local checks:** Engineer and Product work within their assigned paths, run focused tests, commit directly to `main`, and post full commit SHAs and test results in room messages.
3. **Integration & pre-handoff probing:** The Lead integrates the work, checks interfaces and sends the exact candidate SHA and cumulative specification to the Verifier. In a separate shell set `K`, `R` and `C` to the printed paths, `N` to the stage and `REV` to the full SHA.

   ```sh
   set -eu
   umask 022
   cd "$K"
   . .venv/bin/activate
   ATTEMPT="$(mktemp -d "$C/review.XXXXXXXX")"
   git clone --no-local "$R" "$ATTEMPT/result"
   git -C "$ATTEMPT/result" checkout --detach "$REV"
   test "$(git -C "$ATTEMPT/result" rev-parse HEAD)" = "$REV" || exit 1
   python -m harness run --track exposure --repo "$ATTEMPT/result" \
     --stage "$N" --mode isolated --out "$ATTEMPT/isolated"
   ```

4. **Independent verification:** The Verifier checks the detached clone, compares preceding folders with accepted trees and adds independent spec-derived probes. Use `--stage "$N"` for Stages 1–3. For final review replace it with `--all` and use fresh output. Record the results, uncertainty and verdict against the SHA.
5. **Freeze & progression:** Only after `ACCEPT` does `lead-gpta` copy `stage-N/` unchanged into `stage-(N+1)/` as a dedicated copy commit (`0436c63`, `3da3b53`, `cd1af6b`) and open `stage-(N+1).md`.

All eight main handoffs below included the full specifications through the active stage. The copy commands preceded the first reads of the new specs (#614, #1096, #1611).

| Stage | Impl. Handoff | Verifier Handoff | Acceptance | Accepted SHA | Shipped Isolated Checks |
|---|---:|---:|---:|---|---:|
| Stage 1 | `#103` | `#507` | `#578` | `43b9085` | 8 / 8 |
| Stage 2 | `#639` | `#977` | `#1066` | `0ed371e` | 20 / 20 |
| Stage 3 | `#1184` | `#1495` | `#1576` | `86373f0` | 26 / 26 |
| Stage 4 | `#1656` | `#2053` | `#2218` | `5e040b2` | 32 / 32 |

Across 2,279 room events there was one User text (#5) and 51 agent texts (Lead 32, Engineer 7, Product 8, Verifier 4). Counting messages mentioning each recipient gives Lead↔Engineer 8/6, Lead↔Product 10/7, Lead↔Verifier 9/4 and Engineer↔Product 1/1. Room numbers count every entry in the `room.json` messages array from one, including tools.

The history is linear. All 18 stage commits have full SHAs in the room. Seat texts contain 13. The other five appear in tool results (`ad25e05` #752, `050ee80` #831, `262bba0` #1240, `c17a2cf` #1761, `1a19217` #1801). The band’s last commit `d25e4d8` added only `usage.json`. Outside the stage folders the Lead also renamed the mandate files (`509a775`, Section 5). Later packaging commits added `room.json` (`3939882`), refreshed usage (`95fb142`) and added `LICENSE` (`5552112`), `README.md` and `FACTORY.md`. They left the four accepted stage trees and the mandates unchanged.

## 5. Catching and Recovering from Bad Work

### Protocol Defined in the Mandates

- **Structured verdicts:** `verifier-gpta` may issue `ACCEPT`, `REJECT`, or `BLOCKED` (`mandates/verifier-gpta.md:59–94`). A rejection identifies the finding and severity, requirement, observed and expected behavior, reproduction steps or concrete evidence, affected revision and resolution criteria.
- **No silent overrides:** `lead-gpta` cannot override a substantiated rejection (`mandates/lead-gpta.md:62`); it must issue a targeted reassignment to the owning seat and submit the new committed SHA for independent re-verification.
- **Fail-safe stop:** If verification cannot finish, report BLOCKED when possible. If the Verifier cannot respond, the Lead must retain the last verified result and report the blocker unless independent verification can resume (`mandates/verifier-gpta.md:71–75`, `mandates/lead-gpta.md:83,95–97`).

### What Actually Happened in This Run (Honest Record)

**Independent Verifier rejections: 0.** The Verifier accepted all four candidates on first review. Both implementation fixes below preceded formal review.

1. **Stage 2 · a ranking heuristic skipped a fix despite spare capacity.** At #741 the Engineer supplied two deployments on version 1 of a non-plain package and two slots. Either upgrade to version 2 or 3 closed a severity-1 exposure but opened a severity-100 one. Both deployments preferred the same target and could share one slot. The planner kept just one because both had negative gain. Rule 4 required another closure while a slot remained.
   - The Lead reproduced the omission. In `050ee80` the Lead retained every member when there were spare slots and added a regression asserting that both deployments received an upgrade. The Lead reported both selected and 19 focused tests passing at #842. The lesson is to enforce mandatory coverage before ranking the legal choices.
   - **Independent verification.** At #1066 the Verifier reported checking rule 4 with 1 to 100 slots, including negative gains in `wren` and `plain`.

2. **Stage 4 · a filter hid the opening date needed after risk acceptance expired.** An exposure can remain open after risk acceptance expires. Filtering accepted exposures out of today’s plan also hid their opening dates. Product requested those dates (#1717), then reported an expiry test failing against `c17a2cf` (#1789). Band queued both messages for the Lead (#1719, #1791).
   - The Lead inspected Product’s uncommitted `stage-4/planner.py` diff on the shared tree (#1792). The room export truncates that output, but the private log shows the diff already looked for `all_opened`. The Lead added that field alongside the filtered `opened` (#1796, `1a19217`) and asked Product to retest (#1800). The Lead’s private log records delivery of both messages only afterward. Product’s regression (`c5d3bfa`) adds a second acceptance extending the effective end from day 14 to 20. The preferred version switches from 2 to 3. That preference tests a heuristic. The contract governs deadlines and acceptance windows. Product reported 57 passing tests on the shared tree (#2009). The Verifier ran 57 in the clean integrated clone (#2218).

3. **Instruction reload incident.**
   - **All three Codex seats logged the same warning** — “Running without its instructions” (Band). The four original bindings used `-gpt.md` (`7ac3f48`). To match the `-gpta` seat names for Gate 1, the Lead renamed all four files without changing their contents (#236, #240, `509a775`). Band could no longer read the original paths on restart.
   - After the Verifier updated the task (#1057–#1058), the Lead’s warning appeared (#1059) just before Stage 2 acceptance (#1066). Engineer and Product logged warnings at #1108 and #1113. The room records the three Codex thread resumptions (#1062, #1115, #1120) and the same threads resuming again around Stage 4 (#1580, #1628, #1633, #2213) without another warning. The Claude Code Verifier was ready before the rename (#115). The room shows no Verifier restart or warning.
   - Private session logs show each initial Codex developer message contained the full mandate and record no context compactions. Neither source shows how much the resumed models relied on those instructions or whether the failed reload affected results.

4. **Independent Verification Run by `verifier-gpta` on Every Stage:**
   - **Stage 1 (`43b9085`)** — 43 HTTP cases, 50-way concurrency, forced restart and replay of plans and refusals (#578).
   - **Stage 2 (`0ed371e`)** — 63 cases, version ordering, live Stage 1 transfer and dashboard checks at 390 px (#1066).
   - **Stage 3 (`86373f0`)** — 74 cases, 1,540 plans over 70 seeds, dependency cycles and end-of-day reads (#1576).
   - **Stage 4 (`5e040b2`)** — 81 cases, 12 quarter audits, dashboard and forced-restart checks. Independent replay matched 7,905 current and historical reads across 30 seeds (#2218, #2273).

5. **Verifier errors and corrections.**
   - A malformed pagination cursor in the Verifier’s load probe drew HTTP 422. Correcting the probe allowed the restart and history checks to finish (#2218).
   - The Verifier said this build lost more than the starting policy. Its script had run only this build, and the two figures came from different quarters (seeds 1 and 2). The Lead discarded that comparison in #2273.

## 6. Measured Time, Token Usage, and Estimated API Equivalents

### Measured room intervals and estimated delivery proxy

We measured elapsed time from the export’s UTC `insertedAt` fields. The delivery proxy uses the first and last Agent text selected by `harness.check.said` and includes pauses inside the room. Time breaks ties in the rubric. The organizer determines the official interval.

| Interval | Start (UTC / KST, 2026-12-20) | End (UTC / KST, 2026-12-20) | Measured Duration | Notes |
|---|---|---|---:|---|
| **Agent text span** (`#62` → `#2273`) | `11:15:50.122Z` / `20:15:50.122` | `12:53:18.439Z` / `21:53:18.439` | **1:37:28.317** | Delivery proxy |
| **Dispatch to final report** (`#5` → `#2273`) | `11:14:21.747Z` / `20:14:21.747` | `12:53:18.439Z` / `21:53:18.439` | **1:38:56.692** | Wall-clock time |
| **Dispatch to last acceptance** (`#5` → `#2218`) | `11:14:21.747Z` / `20:14:21.747` | `12:51:08.603Z` / `21:51:08.603` | **1:36:46.856** | Stage 4 verdict |

Per-stage intervals in the single room, split at Lead reports `#621`, `#1101`, `#1616` and `#2273`, include reporting time. Verifier decisions are separate milestones.

- **Stage 1 (`43b9085`)** — 13:25.784 from first agent text, 14:54.159 from dispatch (#5 → #621). `ACCEPT` #578 · `11:28:36.704Z` / `20:28:36.704` (UTC / KST).
- **Stage 2 (`0ed371e`)** — 18:42.518 (#621 → #1101). `ACCEPT` #1066 · `11:46:52.837Z` / `20:46:52.837` (UTC / KST).
- **Stage 3 (`86373f0`)** — 24:51.325 (#1101 → #1616). `ACCEPT` #1576 · `12:11:36.413Z` / `21:11:36.413` (UTC / KST).
- **Stage 4 (`5e040b2`)** — 40:28.690 (#1616 → #2273). `ACCEPT` #2218 · `12:51:08.603Z` / `21:51:08.603` (UTC / KST).

The four review requests through their respective acceptances span **1:04:01.896** in total, including **30:39.271** in Stage 4. Other seats could work during those windows. Adding them to elapsed time would double-count work.

### Measured token usage and estimated API equivalents

**Why #2273 reports less.** The `usage.json` snapshot at `d25e4d8` totaled 72,528,757 tokens including 366,913 output. Later Lead and Verifier records added 2,367,395 tokens. The table and the refreshed `usage.json` in the submission package use the post-run count. Collecting usage before the reporting seats finish misses part of their work.

We applied the kickoff usage parser to the four dedicated sessions through their last valid records, including wrap-up. Codex uses cumulative totals with cached input separated and reasoning counted once within output. Claude usage is deduplicated by assistant message ID. Astra accounted for 49,048,023 tokens and Opus for 25,848,129. Cache reads were 97.99% of the four-column sum.

| Model | Sessions | Input | Cache Write | Cache Read | Output | Total Tokens | Harness Price-Table Floor *(Self-Estimated)* |
|---|---:|---:|---:|---:|---:|---:|---:|
| `gpt-6.3-astra` | 3 (Lead, Engineer, Product) | 666,819 | 0 | 48,227,517 | 153,687 | 49,048,023 | Unpriced in `harness/usage.py` |
| `claude-opus-5-5` | 1 (Verifier) | 320 | 459,690 | 25,164,170 | 223,949 | 25,848,129 | ~$11.81 |
| **Total** | **4** | **667,139** | **459,690** | **73,391,687** | **377,636** | **74,896,152** | **Total unpriced** |

Per-seat totals appear in Section 1. The dispatch allowed subscriptions only. The Lead reported no extra capacity purchased.

- **Price-table breakdown:** The kit’s Opus rates per million tokens are $4 input, $5 cache write, $0.20 cache read and $20 output. The estimate covers Opus alone. Total dollar equivalent and actual incremental spend are unknown.

## 7. Known Limits and Next Improvements

- **Instruction reload.** The warnings in Section 5 leave the effect of the missing files uncertain. Bind final filenames before launch and verify a resume in a practice room.
- **Service limits.** Run one Python process per SQLite volume on a trusted network. Reset, import and export require no authentication. The planner uses heuristics and exhaustive comparisons covered only small fleets.
- **Judging status.** The shipped samples and independent cases establish neither complete conformance nor optimality. Private tests and held quarters were unavailable.
- **Follow-up ideas.** Check quota headroom before launch and reconcile usage automatically after the last turn.

---

## 8. Initial Design Philosophy (Intent at the Outset)

*Scope and timing:* This section records the participant's **starting design intent** established before and at the start of our custom factory development, distinct from the post-hoc lessons in Section 9. These principles guided our own custom factory iterations (`v1` through `v2.4`, evaluated in separate experiments) and framed how we audited candidate runs. None of our custom factory mandate text was injected into the submitted GPT-generated `mandates/` documented in Sections 1–7.

1. **Define explicit boundaries and delegate execution methods:** At the outset, the participant intended to define the **objective, scope, constraints, stop conditions, and completion criteria** clearly up front, while delegating implementation strategy, decomposition, and reversible technical choices to the models rather than prescribing step-by-step procedures.
2. **Verify against original sources rather than treating a coordinator's interpretation as absolute truth:** Drawing on earlier multi-agent workflow design, the participant asked workers to treat briefs as interpretations and verify material facts and constraints against the original requirements.
3. **Separate implementation from independent verification:** From the first design, the reviewer verified the work independently and could not edit production code. Later evaluations used separate review sessions, some within the same model family.
4. **Refrain from adding or elaborating instructions without empirical evidence:** Rooted in an initial minimal-instruction stance and codified explicitly as an operational constraint during iterative refinement, the participant avoided adding speculative rules or procedural detail unless justified by an observed bottleneck or failure in a prior run.

## 9. Post-Hoc Lessons from Separate Development Experiments

> **Separation and measurement notice:** The development experiments below (`v2.1`, `v23s`, and `v2.4`, as well as `v2.3` in Section 10) were executed in **separate repositories, Band rooms, and sessions** outside the submitted factory run. **Their source code, room exports, and logs are not included in this submission repository.** Every score, timing, and token metric cited in Sections 9 and 10 is a **self-measured or self-estimated local observation**, not an official hackathon judging result. The takeaways below are **post-hoc lessons** formed after analyzing those runs, separate from the starting intent in Section 8.

1. **`v2.1` — Overly conservative specification interpretation undermined the optimization objective:**
   - *Observed in separate development run (4 separate rooms, Go implementation):* `v2.1` passed all 32/32 cumulative shipped isolated checks and 24/24 public simulator audits (`world_1`–`world_4`), recording strong self-estimated public averages in Stage 1 (`50.72` across 5 seeds) and Stage 2 (`57.34` across 5 seeds). In Stage 3, however, after an implementation worker built an optimizing dependency planner that achieved a `75.93` self-estimated mean across the three public Stage 3 profiles (seed 7: `67.9`, `80.4`, `79.5`, audit PASS), the Coordinator over-applied a conservative-interpretation principle, mistook the specification's 0-point `starting policy` baseline for a mandatory algorithm, and instructed a downgrade. That regression carried into Stage 4, dropping self-estimated averages to `0.98` (Stage 3, 6 public quarters) and `0.28` (Stage 4, 8 public quarters) and collapsing the 24-quarter self-estimated weighted public score to `16.95` (alongside a 390 px mobile table text-wrapping defect).
   - *Post-hoc lesson:* Mandatory specification compliance and optimization objectives must be clearly distinguished so that a compliant, higher-performing implementation is not downgraded to a 0-point baseline.

2. **`v23s` — Switching to a single room alone did not guarantee efficiency and could fall into repeated verification loops:**
   - *Observed in separate development run (1 room, single upfront dispatch):* To test whether room structure alone explained efficiency differences, we ran our custom `v2.3` mandates unchanged (with aligned seat handles) in a single room. Through Stage 2 freeze, `v23s` used `44.19M` tokens (`44,191,400`), roughly `41.27M` fewer than 4-room `v2.3` (`85.46M` through Stage 2). In Stage 3, however, the run entered an extended latency-defect rework and re-verification loop: `7` distinct reviewer-blocked candidates (`1` explicit block notice and `6` rejections; `6` re-evaluated after changes, final candidate unaccepted), `34` Stage 3 commits, and `530.64M` Stage 3 tokens (`500.76M` after the first Stage 3 candidate report; `574,829,122` total tokens across Stages 1–3, 98.6% cache reads). The reviewer hit a five-hour usage limit. A human resumed the run once. The 17:56:50 agent-text span includes 8:54:25 from the limit error to the resume, including time after the scheduled reset. Excluding that interval gives 9:02:25. The participant manually stopped the run before Stage 3 acceptance or Stage 4 entry (self-estimated S1–S3 partial public weighted score `31.616/60` including the unaccepted Stage 3 HEAD, or `14.696/30` for accepted Stages 1–2 only). Log decomposition showed that `219.94M` of the `241.13M` tokens between the sixth and seventh blocks were spent on rework and self-checks *before* re-verification was requested.
   - *Post-hoc lesson:* Moving from per-stage rooms to a single room does not by itself guarantee efficiency; without disciplined rework scoping and convergence, a single-room factory can enter costly repeated fix-and-verify loops, and those costs cannot be attributed solely to the verifier or solely to room persistence. Set authority and stop conditions before launch. The Lead’s mandate forbids repeating an unchanged failure without new evidence or a new corrective hypothesis.

3. **v2.4 — Less Stage 3 rework after targeted revisions, with no overall efficiency lead.**
   - *Observed in separate development run (1 room, single upfront dispatch):* Based strictly on empirical observations across three prior runs (`v2.3`, `v23s`, and the Sol GPT control), `v2.4` introduced targeted operational revisions (separating in-scope defect fixes from new delegations, bundled spec handoffs with missing-chunk recovery, preserving reproduction artifacts in allowed paths, checking objective impact during fixes, and defining unverified-stop boundaries) while keeping the custom factory philosophy and model allocation. `v2.4` completed all four stages with zero subsequent human messages, passed 32/32 isolated checks, achieved a `66.683` self-estimated 15-quarter weighted public Exposure score, and sharply reduced Stage 3 churn compared to `v23s` (`530.64M → 60.32M` Stage 3 tokens, `-88.63%`; `34 → 4` Stage 3 commits; `7 → 1` Stage 3 blocked candidate). Even so, `v2.4` still totaled `172,604,387` tokens (`+76.29%` relative to the Sol GPT control's `97,910,490`), ran `4:18:46` on the CLI-reconstructed agent-text span (`+68.94%` vs `2:33:10`), experienced a recurrence of an internal isolation violation (the reviewer grepping its own current-session Claude JSONL log), and lacked an official web-console `room.json` export.
   - *Post-hoc lesson:* Stage 3 rework fell sharply in this run. The revisions may have helped, but the initial implementation and defects also differed. We cannot isolate the revisions’ effect. The run still used more tokens and took longer than the Sol GPT control.

## 10. Control-Group Comparison and Final Candidate Selection

### Why We Introduced a Control Group

To test whether our custom mandates improved on an independently AI-authored baseline, we introduced a GPT-generated mandate pack as a control. The original Sol control used the same models in the same numbers as custom `v2.3`, which had a non-coding Coordinator, two workers and a Reviewer. We then ran the same mandate bodies with Astra as Product. Two later trials paired an Astra Lead with three open-weight seats.

### Side-by-Side Comparison: Custom `v2.3` vs GPT Control and Variants (Self-Measured)

*Measurement notice:* These five completed runs are development comparisons. Only the submitted Astra run appears in this repository’s stage history and room. All values are local measurements or estimates. Compare blind AI app ratings only within the same review. The same Astra app anchors both sessions. OW1 and OW2 denote open-weight runs 1 and 2.

| Run | Score, 15 quarters | Score, 71 quarters | Total tokens | Delivery proxy | Rooms / User dispatches | App review A | App review B |
|---|---:|---:|---:|---:|---:|---:|---:|
| Custom `v2.3` | 67.533 | 63.867 | 187,003,032 | 2:34:06 | 4 / 4 | 5.60 | — |
| Sol GPT control | 66.841 | 63.340 | 97,910,490 | 2:33:10 | 1 / 1 | 8.00 | — |
| **Submitted Astra run** | 67.312 | 64.743 | 74,896,152 | 1:37:28 | 1 / 1 | 8.25 | 8.60 |
| Open-weight run 1 (OW1) | 61.146 | 49.779 | 49,643,024 | 0:43:11 | 1 / 1 | — | 7.05 |
| Open-weight run 2 (OW2) | 66.052 | 62.239 | 53,084,525 | 0:47:29 | 1 / 1 | — | 7.80 |

- **Score:** our weighted public Exposure estimate out of 100, on the same quarters for every run.
- **Total tokens:** session input, cache writes, cache reads and output.
- **Delivery proxy:** first to last seat text, rounded to seconds.
- **App reviews A and B:** separate blind AI reviews out of 10. Compare scores only within one column.

For v2.3 the proxy adds four room spans, excluding gaps between rooms. Its Reviewer prompted five rounds of fixes and rechecks, including a dependency search that still stalled on cycles after the first fix. All five runs passed the 32 cumulative shipped checks in isolation. The 15-quarter sample favored v2.3 and the 71-quarter sample favored Astra.

**Open-weight seats.** Both runs kept the Lead on Codex (`gpt-6.3-astra`, high effort). On OpenCode 2.4.5, Engineer and Verifier used `deepseek/deepseek-v4.1-flash-1214` via Perplexity and Product used `minimax/minimax-m4` via Modal. The only change to each mandate body was an extra paragraph about the environment. We changed models and harnesses together for all three seats, so we cannot isolate a model effect. Their API charges were $0.7332 for OW1 and $1.1915 for OW2, excluding the Lead’s subscription.

**Different conditions, different outcomes.** The three open-weight seats reached their models through a local API relay. We changed one of its session rules once during OW1. In six of 71 quarters, `POST /plans` exceeded one second and the quarter scored zero. Two retries per quarter in fresh containers timed out on the same simulated day. The first attempt at OW2 stalled in Stage 2 when a container hit its process limit. We discarded that attempt ($0.3967 extra), raised the process and memory limits and restarted from scratch. OW2 finished all 71 quarters, beating Astra twice, tying twice and losing 67 times on scores rounded to one decimal. The two runs differed by about 12.46 points on that sample.

**Who wrote the code?** In OW1, OW2 and the submitted run, Git credits the Lead with 29% (760/2,654), 34% (1,013/2,951) and 20% (431/2,106) of nonblank Stage 4 production lines. Open-weight seats account for the remaining 71% and 66% in OW1 and OW2. The Lead’s share of the Stage 4 planner was 21% (130/618), 49% (248/506) and 2/342, respectively. In OW2 it reached 55% (236/431) in Stage 3. The Astra Lead’s integration and fixes in both stages rule out attributing those scores to open-weight models alone. Stage 1 comes closest to a model comparison. MiniMax wrote 345/345 and 339/347 planner lines, yet the only two runs averaged 42.860 and 52.120 across five public quarters, against Astra’s 52.520. Line counts say nothing about contribution quality.

### Methodological Caveats

- **Public simulation.** We estimated loss reduction against a locally implemented starting policy on matched public quarters using `held.quarter_score`. We averaged by stage and weighted those means 10%, 20%, 30% and 40%. The first sample used 5, 3, 3 and 4 quarters. We expanded Stages 3 and 4 to 27 and 36 quarters for the larger sample. Against v2.3, Astra’s mean was higher on all eight added seeds in both stages. Against Sol, most of the gap came from Stages 1 and 2, whose samples did not expand, and the Stage 4 means were nearly equal (Astra 66.700, Sol 66.714). The later-stage differences were sensitive to seeds and profiles. The baseline implementation, public inputs and absence of organizer caps or private check scaling limit this estimate.
- **Contract and app review.** In a separate Stage 4 test Astra and v2.3 passed 65 of 65 strict scenarios and Sol passed 64. A chunked request returned 201 on Astra and 422 on Sol. The test excluded 17 ambiguous cases, including key reuse after a rejected body. In review A, an AI agent weighted UI 50%, code 40% and additional conformance 10%. Sol led on code alone in A.

  [Astra’s dashboard](stage-4/dashboard.html) switches to labeled cards at 900 px and below, shows acceptance dates and flags truncated lists with “Showing the first 50 results”. It distinguishes loading, empty results, access denial and server errors. A failed refresh offers Retry but returns the user to sign-in.

- **Tokens and judging.** Token totals cannot measure monetary savings or model efficiency because providers count tokens differently. OW1 used fewer tokens overall than Astra but produced more output (636,966 against 377,636). The judges use private quarters, caps and check results. The organizer determines the official delivery interval and ranking.
- **What remains uncertain.** We do not know whether the failed instruction reload affected the run. Product assignments, Codex version and Verifier account also varied between GPT runs. These observations cannot isolate a model effect or predict the official ranking.

### Final Selection Decision

**Why we submit this run.** Score estimates and app quality, including the code, came first. We used delivery time only to separate runs that were close on both. Astra and Sol were close, at 64.743 and 63.340 on 71 quarters and 8.25 and 8.00 in review A, where Sol led slightly on code alone. Astra finished about 56 minutes sooner, so we chose it. Custom v2.3 had similar score estimates, but its app rated 5.60. The runs with open-weight seats came later and finished faster than Astra. Both trailed it on the 15-quarter and 71-quarter samples and in review B (7.05 and 7.80 against 8.60), so their speed did not change the choice.
