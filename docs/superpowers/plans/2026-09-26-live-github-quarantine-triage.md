# Live GitHub quarantine triage — 2026-09-26

## Scope and evidence

Inspected the live checkpoint-d projection database and all 13 distinct source
comments represented by the first successful sync. The API quarantine count is
an accumulated event count, not a count of distinct unresolved comments: it had
already reached 416 at inspection. Historical entries are preserved.

Branch: `codex/fix-local-sign-in-loop`, based on Checkpoint D commit `f5fb9b8`.
The existing login fix remains in the working tree. This follow-up changes only
workflow marker detection and its regression tests; no schema, migration,
authorization rule, GitHub comment, or approval decision is changed.

## Findings and disposition

### Five false positives: fixed in the adapter and read service

These comments mention the contract name in ordinary prose without a machine
record opener. Substring matching incorrectly included them in workflow counts
and quarantined them on every sync:

| Issue | Comment ID |
| --- | --- |
| 140 | 5012285175 |
| 142 | 5012306751 |
| 142 | 5012400033 |
| 142 | 5012849715 |
| 146 | 5027448252 |

Both consumers now require an HTML comment opener followed by the v1 marker.
Unclosed openers still reach validation and remain visible as invalid records.
Malformed JSON and duplicate-marker validation remain unchanged. Historical
quarantine events are not deleted, so their accumulated count will not drop.

### Five structurally invalid records: source repair required

| Source | Verified problem | Required repair |
| --- | --- | --- |
| [146 / 5027927637](https://github.com/mhaizza21/ai-space-colony-sim/issues/146#issuecomment-5027927637) | `completion` supplies artifact and head | Keep evidence in prose; the record requires artifact/head null. |
| [160 / 5130764043](https://github.com/mhaizza21/ai-space-colony-sim/issues/160#issuecomment-5130764043) | `planner` is outside the closed role registry | Choose the authorized registered role; do not add a role merely to accept old data. |
| [160 / 5137007933](https://github.com/mhaizza21/ai-space-colony-sim/issues/160#issuecomment-5137007933) | Unqualified artifact, abbreviated SHA, unsupported result | Reconstruct from verified evidence and the per-type contract; do not infer approval from `review_ready`. |
| [160 / 5137313946](https://github.com/mhaizza21/ai-space-colony-sim/issues/160#issuecomment-5137313946) | Extra status/note; four required fields absent | Use all eight contract fields; retain status/note in prose. |
| [160 / 5140071533](https://github.com/mhaizza21/ai-space-colony-sim/issues/160#issuecomment-5140071533) | Extra status/note; four required fields absent | Same repair, preserving the exact evidence and author provenance. |

These are historical records on closed work. They must not be silently rewritten
or turned into retroactive approvals. The adapter is read-only; publishing any
replacement record needs a separately authorized workflow and a valid principal.

### Three authorization failures: shared identity cannot prove agent provenance

Start Task comments 5027934611 (#148, claude/technical-director), 5110949038
(#155, cursor/gameplay-engineer), and 5136773898 (#160,
cursor/gameplay-engineer) are all authored by GitHub login `Mhaizza`.

The user confirmed on 2026-09-26 that Mhaizza is shared with all AI tools.
The server registry currently has no principals. One login maps to one disjoint
trust class, and human assignments require registered worker identities.
Consequently, simply mapping Mhaizza to human would not make these assignments
valid; mapping it to every role would defeat the existing trust boundary.
No fabricated worker accounts or broader trust entries were installed.

Before the first write-enabled workflow, decide how separate authenticated
worker/reviewer/human provenance will be established. A brokered design is an
architecture change, not a configuration workaround. Until then these three
historical records remain quarantined by design.

## Runtime remediation

Canonical game repo is `mhaizza21/ai-space-colony-sim`; Project remains
`Mhaizza/4`. A real REST request returned HTTP 403 with a rate-limit-exceeded
message after repeated full polling. Local `GITHUB_POLL_INTERVAL_SECONDS` was
raised from 15 to 300, within the existing supported range. This reduces repeated
full reads; it is not a claim of incremental syncing or guaranteed quota headroom.

## Checkpoint D closure

Checkpoint D implementation exists at `f5fb9b8`. Its validation report records
the earlier implementation tests and user-supplied independent review, with
additional reconciliation regression tests afterward. Current GitHub PR lookup
for `codex/slice-5b-checkpoint-d-implementation` returned no PR.

Therefore D is not yet merged/closed. Keep the D delivery distinct from this
login/adapter follow-up. Required remaining steps are exact-head delivery review,
human acceptance of that concrete result, and the separately authorized PR/merge
steps. Do not label a functioning local dashboard as proof of D merge or a
completed governed game workflow.

## Validation and current runtime

- Backend suite after marker fix: 840 passed, 1 skipped, 1 expected failure;
  28 warnings include dependency deprecations and SQLite connection cleanup.
- Subsequent retry/read-service checks: 33 passed, with SQLite cleanup warnings.
  The transport retry implementation is installed in the running backend.
- Black/isort checks passed for the marker-fix files; flake8 and strict mypy
  passed for the affected backend modules.
- Live API at 2026-09-26 14:18 UTC: healthy, zero consecutive failures, no
  last error, 122 cards, 479 live projections, 8 workflow records. Poll interval
  is 300 seconds. PostgreSQL and Redis containers are healthy.
- Dashboard labels now explicitly describe quarantine as accumulated events,
  including repeated findings, rather than distinct unresolved records.
- Dashboard page test, ESLint for the changed page, and frontend TypeScript
  check passed. The fresh browser test session displayed sign-in, so authenticated
  UI verification of the new labels was not completed; live data was verified
  through the authenticated backend API.

Eight remaining machine-record sources consist of five structurally invalid
historical records and three unresolved shared-login authorization records.
These require source/workflow decisions; clearing an event history or weakening
validation does not resolve them.
