# How jasonlab built Exposure

This guide explains how our software factory works, how another team can set it up, and what happened when we ran it on the Exposure track.

The factory is four agents in one Band room. The Lead splits the work, writes part of the code and integrates it. The Engineer and Product build the rest. The Verifier, on a different model family, decides whether each stage passes. In the submitted run, one human message in the room started the work. The seats finished all four stages in 1h 37m, measured from their first to last message, and the final revision passed all 32 shipped checks in isolation.

| To find out | Read |
|---|---|
| Who does what, and why we designed it this way | [Seats and design](#seats-and-design) |
| How to run this factory on another problem | [Stand up a fresh factory](#stand-up-a-fresh-factory) |
| How each stage moved through the room | [Follow the run in the room](#follow-the-run-in-the-room) |
| What went wrong and how the agents fixed it | [What failed and how the band recovered](#what-failed-and-how-the-band-recovered) |
| What it cost in time and tokens | [Time and model usage](#time-and-model-usage) |
| How our other runs compared, including open-weight models | [Development experiments and trade-offs](#development-experiments-and-trade-offs) |
| What the service does not guarantee | [Operating limits](#operating-limits) |

Two rules shape the work. Each file has one writer at a time. No stage passes until the Verifier accepts it, and the Verifier does not edit production code. Every seat also gets the full spec for the active stage. In Stage 2 that let the Engineer, who owned HTTP and storage, find a bug in the Lead’s planner and challenge it without touching the Lead’s file.

Numbers such as #741 count every entry in the `room.json` messages array from one, including tools and system events.

## Seats and design

| Band seat and standing instructions | Harness | Model | Effort | Responsibility |
|---|---|---|---|---|
| [lead-gpta](mandates/lead-gpta.md) | Codex | `gpt-6.3-astra` | high | Split the active task, own interfaces, implement a bounded part, integrate and advance |
| [engineer-gpta](mandates/engineer-gpta.md) | Codex | `gpt-6.3-astra` | high | Implement assigned components, test boundaries and report integration risks |
| [product-gpta](mandates/product-gpta.md) | Codex | `gpt-6.3-astra` | high | Deliver working behavior, including core logic on stages without UI work |
| [verifier-gpta](mandates/verifier-gpta.md) | Claude Code | `claude-opus-5-5` | high | Check the exact commit independently, write probes outside production and issue the verdict |

The Sol comparison run used four generic, GPT-generated mandates. This run kept their bodies intact and changed only Product’s `Model:` header from `gpt-6.2-sol` to `gpt-6.3-astra`. Put the task, paths and track in the dispatch so the same role files work on another problem.

**One room, one dispatch.** We also tried a room per stage. That needed a fresh human dispatch for each of the four stages, while one room needed a single message and carried earlier interface decisions forward. The single-room Sol run also used about half the tokens of the four-room v2.3 run and rated higher in a label-blind review by an AI agent, though v2.3 scored slightly higher on our public score estimates. The mandates and role split differed too, so we do not credit the room layout alone. The cost is a higher risk of quota limits and instruction reloads over long sessions.

**Three builders.** The Lead coordinated the work and owned interfaces. Product built algorithms as well as screens. At #1271 Product asked to reuse the release interval calculation. The Lead exposed it in `770f20a` and confirmed the interface at #1326.

**Independent acceptance.** We put the Verifier on a different model family because we expected a model judging its own family’s work to share its blind spots. We did not measure that effect. The Claude Code Verifier checked the Codex builders’ work against the spec. The kit ships only 3%, 9%, 8% and 6% of the respective stage suites. Independent probes take time but cover requirements the sample can miss.

## Stand up a fresh factory

### Prepare the host

Use Band Desktop, subscriptions for both runtimes, Git, Python 3.12+ and running Docker. Our macOS host ran Codex `0.179.0` and Claude Code `2.1.351`. Docker `28.4.0` ran in a dedicated ARM64 VM (4 CPUs, 8 GiB). The harness gives each isolated service 2 CPUs, 3 GiB and no outbound network.

Start at this repository’s root in a fresh POSIX shell with a writable parent directory. Keep that shell for dispatch and packaging. Set `BOOTSTRAP_NAME` and `BOOTSTRAP_EMAIL` to a public-safe Git identity. Set `PYTHON` if `python3` is older than 3.12. To rename seats, change the four defaults below before running the block. Use lowercase letters, digits and hyphens. Names must stay distinct after removing hyphens.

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

### Connect the seats

1. Create seats under the four chosen names. Use the roster’s runtimes, models and effort. Bind each seat to its printed absolute mandate path. Verify the filename matches its Band name and check the header from that seat. Keep the paths stable.
2. Use separate runtime homes, fresh sessions, empty memory and no unrelated instructions or skills. Keep credentials outside the workspace. Use subscription sign-in only, disable paid overages and provider fallback, and check quotas.
3. Share the `main` checkout among builders. In each builder’s environment set `GIT_AUTHOR_NAME` and `GIT_COMMITTER_NAME` to its seat name and both `GIT_AUTHOR_EMAIL` and `GIT_COMMITTER_EMAIL` to a public-safe address. Give the Verifier read access to Result and write access to Checks.
4. Start each seat in Kickoff with its virtual environment active. Allow Band, kit commands, local tests, browser checks and dedicated Docker. Keep other projects out of reach. Practice mentions, replies, file reads, suspend/resume and unattended permissions before opening a clean room with four fresh sessions.

### Dispatch once

Print this adaptation of #5 in the setup shell. Set `BAND_PREFIX` to the common owner prefix with its separator if needed, otherwise leave it unset. Check the rendered handles against Band and select the actual mentions when sending the whole message to the Lead.

```sh
cat <<TASK
@${BAND_PREFIX:-}$LEAD Run the autonomous factory under the four standing mandates.
Build and independently verify the complete Exposure sequence. Aim for
specification conformance, product quality, collaboration, reproducibility
and efficient use of resources. Follow the participant guide.

Kickoff $K
Result $R
Verification output $C
Track exposure
Seats @${BAND_PREFIX:-}$LEAD @${BAND_PREFIX:-}$ENGINEER @${BAND_PREFIX:-}$PRODUCT @${BAND_PREFIX:-}$VERIFIER
Use only the authorized subscription runtimes. Buy no additional capacity.

Open these paths relative to Kickoff in order, only when their stage starts.
challenges/exposure/spec/stage-1.md
challenges/exposure/spec/stage-2.md
challenges/exposure/spec/stage-3.md
challenges/exposure/spec/stage-4.md

Deliver each stage as a complete, buildable folder (stage-1/ through stage-4/) with source,
Dockerfile and RUN.md. Extend a separate copy of the last accepted stage.
Preserve earlier folders, authored commits and the collaboration record.
Use the unchanged harness, final isolated checks and independent checks
derived from the active requirements. Lead owns integration and progression.
Verifier owns acceptance. Resolve all decisions inside the room.
Do not ask the human for help, clarification or approval.

Stop on acceptance of all stages or a genuine blocker within the available
authority and resources. Preserve the last verified result. Report completed
stages, exact revisions, evidence, limitations and usage. Begin with Stage 1.
TASK
```

### Run the stage loop

1. The Lead checks membership, opens the active spec and assigns disjoint files. Mention each recipient. Include the full task and applicable specs, task ID, baseline SHA, interfaces, ownership, constraints, acceptance criteria and evidence required. Number long messages and retry failed deliveries.
2. Builders test, inspect the diff and commit only their own files. Return the task ID, behavior, full SHA, paths, commands, results and risks. Route cross-file changes through the Lead and serialize conflicting writes.
3. The Lead sends the integrated SHA and complete requirements to the Verifier. In a separate shell the Verifier sets `K`, `R` and `C` to the printed Kickoff, Result and Checks paths, `N` to the stage number and `REV` to the full SHA. Keep `umask 022` through checkout. A restrictive mask left the non-root service unable to read source during a later packaging check.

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

4. Verify the stage and regressions. Let the harness probe overshoot without consulting future suites. Derive additional cases from the active spec and record commands, results and uncertainty against the SHA. For final review repeat with `--all` instead of `--stage "$N"` and fresh output.
5. On **ACCEPT**, the Lead checks delivery conditions, freezes that tree and commits a copy before opening the next spec. On **REJECT**, send severity, requirement, reproduction, expected and observed behavior, SHA and exit criteria to the Lead. The owner fixes it and the Verifier retests the change and regressions. On **BLOCKED**, identify missing evidence or authority. Stop if recovery needs outside help or no new hypothesis remains. Preserve the last verified result.

### Package after the run

After all seats finish, use **Download full session**. Save the unchanged export as `room.json` in Result and review it for sensitive data. In the setup shell set `LEAD_HOME`, `ENGINEER_HOME`, `PRODUCT_HOME` and `VERIFIER_HOME` to the runtime directories containing `sessions` or `projects`.

```sh
cd "$K"
. .venv/bin/activate
python -m harness usage "$W" --home "$LEAD_HOME" --home "$ENGINEER_HOME" \
  --home "$PRODUCT_HOME" --home "$VERIFIER_HOME" --out "$R/usage.json"
```

Without `--home` the kit searches only `.claude*` and `.codex*` directories in the user’s home. Check the session list, last timestamps and recorded workspace path before publication. Rerun with `--exclude` followed by an unrelated session ID if needed. Only Claude Code and Codex logs count. For other harnesses report the model, tokens or time, spend and any local hardware in `FACTORY.md`. For open weights include the exact `Model:` and `Provider:` in the mandate.

Write `README.md` and `FACTORY.md` yourself in Result. Commit the four files separately from the stage history and verify a fresh copy.

```sh
git -C "$R" add README.md FACTORY.md room.json usage.json
git -C "$R" -c user.name="$BOOTSTRAP_NAME" -c user.email="$BOOTSTRAP_EMAIL" commit -m "Package run evidence and guides"
umask 022
FINAL="$(mktemp -d "$C/package.XXXXXXXX")"
git clone --no-local "$R" "$FINAL/result"
python -m harness check "$FINAL/result" --track exposure
python -m harness run --track exposure --repo "$FINAL/result" --all --mode isolated --out "$FINAL/isolated"
```

## Follow the run in the room

The only User message in the `exposure-gpta` export was the dispatch at #5 on 20 December 2026. This observation covers the room only. Each build handoff and review request below includes the full cumulative spec for its stage.

The four accepted trees match both the band’s last commit (`d25e4d8`) and the package at `5552112`. Packaging added `room.json` (`3939882`), refreshed `usage.json` (`95fb142`) and added `LICENSE` (`5552112`). The mandates stayed unchanged. A separate isolated rerun on the package passed all four stages.

| Stage | Lead | Engineer | Product | Build handoff → review request → ACCEPT | Accepted SHA | Independent cases |
|---|---|---|---|---|---|---:|
| 1 | Validation | HTTP and SQLite | Exposure lifetimes and plans | #103 → #507 → #578 | `43b9085` | 43 |
| 2 | Version order and shared plans | Service and migration | Dashboard | #639 → #977 → #1066 | `0ed371e` | 63 |
| 3 | Dependencies and intervals | History and persistence | Joint upgrade planner | #1184 → #1495 → #1576 | `86373f0` | 74 |
| 4 | Deadlines and acceptance filters | Revisions, history and storage | Expiry planning and dashboard | #1656 → #2053 → #2218 | `5e040b2` | 81 |

The Lead committed the successor copies (`0436c63`, `3da3b53`, `cd1af6b`) before the first reads of the new specs (#614, #1096, #1611). Excluding copies and non-stage files, Lead, Engineer and Product contributed 7, 4 and 4 commits across all four stages and 21.0%, 41.8% and 37.1% of lines added plus deleted. The Verifier made no production commits. Four of six pairs exchanged mentions both ways in seat text. The Lead exchanged them with every seat, and Engineer and Product addressed each other directly.

### Instruction reload incident

**All three Codex seats logged the same warning** — “Running without its instructions” (Band). The four original bindings used `-gpt.md` (`7ac3f48`). To match the `-gpta` seat names for Gate 1, the Lead renamed all four files without changing their contents (#236, #240, `509a775`). Band could no longer read the original paths on restart.

After the Verifier updated the task (#1057–#1058), the Lead’s warning appeared (#1059) just before Stage 2 acceptance (#1066). Engineer and Product logged warnings at #1108 and #1113. The room records the three Codex thread resumptions (#1062, #1115, #1120) and the same threads resuming again around Stage 4 (#1580, #1628, #1633, #2213) without another warning. The Claude Code Verifier was ready before the rename (#115). The room shows no Verifier restart or warning.

Private session logs show each initial Codex developer message contained the full mandate and record no context compactions. Neither source shows how much the resumed models relied on those instructions or whether the failed reload affected results. Test a resume before dispatch and never move a bound file.

## What failed and how the band recovered

**Stage 2 · a ranking heuristic left a slot unused.** At #741 the Engineer supplied two deployments on version 1 of a non-plain package and two slots. Either upgrade to version 2 or 3 closed a severity-1 exposure but opened a severity-100 one. Both deployments preferred the same target and could share one slot. The planner kept just one because both had negative gain. Rule 4 required another closure while a slot remained.

The Lead reproduced the omission. In `050ee80` the Lead retained every member when there were spare slots and added a regression asserting that both deployments received an upgrade. The Lead reported both selected and 19 focused tests passing at #842. The Verifier accepted the integrated revision at #1066. The lesson is to enforce mandatory coverage before ranking the legal choices.

**Stage 4 · a filter erased tomorrow’s deadline.** An exposure can remain open after risk acceptance expires. Filtering accepted exposures out of today’s plan also hid their opening dates. Product requested those dates (#1717), then reported an expiry test failing against `c17a2cf` (#1789). Band queued both messages for the Lead (#1719, #1791).

The Lead inspected Product’s uncommitted `stage-4/planner.py` diff on the shared tree (#1792). It already looked for `all_opened`. The Lead added that field alongside the filtered `opened` (#1796, `1a19217`) and asked Product to retest (#1800). The Lead’s private log records delivery of both messages only afterward. Product’s regression (`c5d3bfa`) adds a second acceptance extending the effective end from day 14 to 20. The preferred version switches from 2 to 3. That preference tests a heuristic. The contract governs deadlines and acceptance windows. Product reported 57 passing tests on the shared tree (#2009). The Verifier ran 57 in the clean integrated clone (#2218).

**The reviewer also made mistakes.** A malformed pagination cursor in the Verifier’s load probe drew HTTP 422. Correcting the probe allowed the restart and history checks to finish. Separate reference replay matched 7,905 current and historical reads across 30 seeds. The Verifier said this build lost more than the starting policy. Both losses came from this build on seeds 1 and 2. The Lead discarded that comparison in #2273. All four first formal verdicts were ACCEPT. Both implementation fixes above happened before the verdicts.

## Time and model usage

We measured elapsed time from the export’s UTC `insertedAt` fields. The delivery proxy uses the first and last Agent text selected by `harness.check.said` and includes pauses inside the room. Time breaks ties in the rubric. The organizer determines the official interval.

| Interval | Events | Elapsed |
|---|---|---:|
| Dispatch to last acceptance | #5 → #2218 | 1:36:46.856 |
| Dispatch to Lead’s final report | #5 → #2273 | 1:38:56.692 |
| First to last seat text | #62 → #2273 | 1:37:28.317 |
| Stage 1, dispatch through Lead report | #5 → #621 | 14:54.159 |
| Stage 2, between Lead reports | #621 → #1101 | 18:42.518 |
| Stage 3, between Lead reports | #1101 → #1616 | 24:51.325 |
| Stage 4, including final reporting | #1616 → #2273 | 40:28.690 |

The four review requests through their respective acceptances span **1:04:01.896** in total, including **30:39.271** in Stage 4. Other seats could work during those windows. Adding them to elapsed time would double-count work.

| Seat | Uncached input | Cache write | Cache read | Output | Total tokens |
|---|---:|---:|---:|---:|---:|
| Lead | 280,162 | 0 | 21,887,321 | 52,590 | 22,220,073 |
| Engineer | 193,393 | 0 | 12,136,046 | 48,695 | 12,378,134 |
| Product | 193,264 | 0 | 14,204,150 | 52,402 | 14,449,816 |
| Verifier | 320 | 459,690 | 25,164,170 | 223,949 | 25,848,129 |
| **Total** | **667,139** | **459,690** | **73,391,687** | **377,636** | **74,896,152** |

We applied the kickoff usage parser to the four dedicated sessions through their last valid records, including wrap-up. Codex uses cumulative totals with cached input separated and reasoning counted once within output. Claude usage is deduplicated by assistant message ID. Astra accounted for 49,048,023 tokens and Opus for 25,848,129. Cache reads were 97.99% of the four-column sum.

**Why #2273 reports less.** The `usage.json` snapshot at `d25e4d8` totaled 72,528,757 tokens including 366,913 output. Later Lead and Verifier records added 2,367,395 tokens. The table and the refreshed `usage.json` in the submission package use the post-run count. Collecting usage before the reporting seats finish misses part of their work.

The dispatch allowed subscriptions only. The Lead reported no extra capacity purchased. The kickoff kit’s reference API prices put the Opus portion at **$11.81**. There is no kit rate for `gpt-6.3-astra`. Total dollar equivalent and actual incremental spend are unknown.

## Development experiments and trade-offs

A separate trial outside this repository (`v23s`) used the custom v2.3 mandates in one room with one initial dispatch. The reviewer hit a five-hour usage limit early in Stage 3, and a human resumed the run. The reviewer then blocked seven successive revisions over planning latency. We stopped the trial by hand before Stage 3 was accepted. The lesson we took is that boundaries and stopping conditions have to be defined before the run. One room alone does not stop a review loop. In this run the dispatch limits authority and resources and names the stop conditions, and the Lead’s mandate forbids looping on an unchanged failure without new evidence or a new corrective hypothesis.

These five completed runs are development comparisons. Only the submitted Astra run appears in this repository’s stage history and room. The delivery proxy measures elapsed time between the first and last seat text in each room, rounded to seconds. We estimated scores on matched public quarters. The judges use private quarters, caps and check results. Compare blind AI app ratings only within each review column. The same Astra app anchors both sessions.

| Configuration | Rooms / dispatches | Delivery proxy | Session tokens | Estimate /100, 15 quarters | Estimate /100, 71 quarters | App review A /10 | App review B /10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Custom v2.3, non-coding Coordinator, two workers and Reviewer | 4 / 4 | 2:34:06 | 187,003,032 | 67.533 | 63.867 | 5.60 | — |
| Same mandates as this run, Sol as Product | 1 / 1 | 2:33:10 | 97,910,490 | 66.841 | 63.340 | 8.00 | — |
| This run, Astra in the Product seat | 1 / 1 | 1:37:28 | 74,896,152 | 67.312 | 64.743 | 8.25 | 8.60 |
| Astra Lead + open-weight seats, run 1 | 1 / 1 | 0:43:11 | 49,643,024 | 61.146 | 49.779 | — | 7.05 |
| Astra Lead + open-weight seats, run 2 | 1 / 1 | 0:47:29 | 53,084,525 | 66.052 | 62.239 | — | 7.80 |

For v2.3 the proxy adds four room spans, excluding gaps between rooms. Its Reviewer prompted five rounds of fixes and rechecks, including a dependency search that still stalled on cycles after the first fix. All five runs passed the 32 cumulative shipped checks in isolation. The 15-quarter sample favored v2.3 and the 71-quarter sample favored Astra.

**Open-weight seats.** Both runs kept the Lead on Codex (`gpt-6.3-astra`, high effort). On OpenCode 2.4.5, Engineer and Verifier used `deepseek/deepseek-v4.1-flash-1214` via Perplexity and Product used `minimax/minimax-m4` via Modal. The only change to each mandate body was an extra paragraph about the environment. We changed models and harnesses together for all three seats, so we cannot isolate a model effect. Their API charges were $0.7332 for run 1 and $1.1915 for run 2, excluding the Lead’s subscription.

**Different conditions, different outcomes.** We changed a relay session rule once during run 1. In six of 71 quarters, `POST /plans` exceeded one second and the quarter scored zero. Two retries per quarter in fresh containers timed out on the same simulated day. The first attempt at run 2 stalled in Stage 2 when a container hit its process limit. We discarded that attempt ($0.3967 extra), raised the process and memory limits and restarted from scratch. Run 2 finished all 71 quarters, beating Astra twice, tying twice and losing 67 times. The two runs differed by about 12.46 points on that sample.

**Who wrote the code?** In run 1, run 2 and the submitted run, Git credits the Lead with 29% (760/2,654), 34% (1,013/2,951) and 20% (431/2,106) of nonblank Stage 4 production lines. Open-weight seats account for the remaining 71% and 66% in runs 1 and 2. The Lead’s share of the Stage 4 planner was 21% (130/618), 49% (248/506) and 2/342, respectively. In run 2 it reached 55% (236/431) in Stage 3. The Astra Lead’s integration and fixes in both stages rule out attributing those scores to open-weight models alone. Stage 1 comes closest to a model comparison. MiniMax wrote 345/345 and 339/347 planner lines, yet the only two runs averaged 42.860 and 52.120 across five public quarters, against Astra’s 52.520. Line counts say nothing about contribution quality.

**Public simulation.** We estimated loss reduction against a locally implemented starting policy on matched public quarters using `held.quarter_score`. We averaged by stage and weighted those means 10%, 20%, 30% and 40%. The first sample used 5, 3, 3 and 4 quarters. We expanded Stages 3 and 4 to 27 and 36 quarters for the larger sample. Against v2.3, Astra’s mean was higher on all eight added seeds in both stages. Against Sol, most of the gap came from Stages 1 and 2, whose samples did not expand, and the Stage 4 means were nearly equal (Astra 66.700, Sol 66.714). The later-stage differences were sensitive to seeds and profiles. The baseline implementation, public inputs and absence of organizer caps or private check scaling limit this estimate.

**Contract and app review.** In a separate Stage 4 test Astra passed 65 of 65 strict scenarios and Sol passed 64. A chunked request returned 201 on Astra and 422 on Sol. The test excluded 17 ambiguous cases, including key reuse after a rejected body. In review A, an AI agent weighted UI 50%, code 40% and additional conformance 10%. Sol led on code alone in A.

[Astra’s dashboard](stage-4/dashboard.html) switches to labeled cards at 900 px and below, shows acceptance dates and flags truncated lists with “Showing the first 50 results”. It distinguishes loading, empty results, access denial and server errors. A failed refresh offers Retry but returns the user to sign-in.

**Why we submit this run.** Score estimates and app quality, including the code, came first. We used delivery time only to separate runs that were close on both. Astra and Sol were close, at 64.743 and 63.340 on 71 quarters and 8.25 and 8.00 in review A, where Sol led slightly on code alone. Astra finished about 56 minutes sooner, so we chose it. Custom v2.3 had similar score estimates, but its app rated 5.60. The runs with open-weight seats came later and finished faster than Astra. Both trailed it on the 15-quarter and 71-quarter samples and in review B (7.05 and 7.80 against 8.60), so their speed did not change the choice.

**What remains uncertain.** We do not know whether the failed instruction reload affected the run. Product assignments, Codex version and Verifier account also varied between GPT runs. These observations cannot isolate a model effect or predict the official ranking.

## Operating limits

Stage 4 uses one Python 3.13 process and a SQLite volume for current records and completed requests. Run one instance per volume on a trusted network. Reset, import and export are test facilities without authentication. Protect exports as credentials. The planner uses heuristics and exhaustive comparisons covered only small fleets. Neither the independent cases nor the shipped tests establish optimality or complete conformance.
