# Checkpoint 3 — Native validation

สถานะ: **PASS — disabled code checkpoint**; review พบ 3 Important และแก้ RED/GREEN แล้ว,
full suite หลัง fix pass ผ่าน; พร้อมให้ Human ตรวจรับ C3, runtime ปิดไว้โดย default

Worktree: `C:\Users\Mhaiz\.codex\worktrees\workflow-attestation-c1\ai-space-colony-mission-control-checkpoint-c`
Branch: `codex/workflow-attestation-c1`; HEAD `f5fb9b8232f6ce7ee2353f24e31963f61b2a371b`.
C1/C2/C3 ยัง uncommitted; original checkpoint-d ไม่ถูกแก้ในรอบนี้.

## Implementation

- HistoricalActorGrant / WorkflowReadPolicy immutable snapshots พร้อม deterministic fingerprint,
  closed command scopes, grant windows, revocation และ explicit Human issuer trust.
- Pure full-batch validator: source/publisher/card/time/signature binding, replay all-member rejection,
  actor assignment separation, repo-qualified exact head, approved review และ supersession checks.
- Adapter optional policy injection (default None), server-owned generation/completeness metadata,
  reserved remote annotation stripping, revalidation และ raw-cache preservation on partial reads.
- Summary validates current policy/generation/digest and refreshes state before/after loading rows;
  v2 pending/invalid claims have null record fields and parsed_ok=false.
- No new response fields, routes, mutation permissions, dependencies or C3 migration.

## Decisions and limits

1. Retain uncommitted isolated Native worktree and use installed host Python 3.14 because user
   delivery/provisioning gates prohibit commits and environment changes. Cost: deployment Python 3.12
   remains NOT TESTED; do not infer production readiness from this host run.
2. Extract `workflow_read_sync.py` for the read adapter seam and add a read-only reconciler completeness
   accessor, instead of enlarging the existing v1 derivation method. Cost: an extra internal module;
   required scope is still project/issues/comments/heads and existing reconciliation behavior remains tested.
3. Same-source observations compare canonical signed payload and transport metadata, choosing a
   deterministic body representation for equivalent JSON whitespace. Cost: this is observation deduplication,
   never permission to edit a GitHub comment; updated_at!=created_at still rejects it.
4. Keep `.superpowers` evidence workspace because no commits preserve its ledger yet. Cost: local
   untracked/ignored evidence must be retained with the worktree until delivery is authorized.
5. Plan refers to five new test files but names four. Execute all four named files plus existing key tests;
   cost: no named deliverable omitted and no artificial extra test file created.
6. Fail closed for v2 bare-card collisions across repositories and against accepted v1 assignments;
   existing legacy result cannot represent two repository identities and API changes are excluded.
   Cost: legitimate identical issue numbers require a future repo-qualified result contract before activation.
7. Reviewer did not judge deployment Python 3.12, live PostgreSQL concurrency or real GitHub transport.
   Cost: local fixture evidence does not establish these production behaviors.
8. Reviewer did not judge operational issuer enforcement, Human provisioning or C4 writer behavior;
   these remain disabled and separately gated. Cost: verify real trust enforcement before activation/writes.
9. Reviewer did not repeat C1/C2 review beyond consumed interfaces; those foundations already had
   independent reviews. Cost: no new whole-system production audit is claimed.

Trust assumptions: policy is server/operator-owned, trusted issuer enforces Human authentication,
numeric publisher ID is authoritative transport metadata, and database annotations are server-owned.
No operational trust keys, grants, Clerk setup or run credentials were provisioned.

Replay scope is the current authoritative GitHub read batch. Deleted comments and unrelated installations
cannot be proven by this reader. Source publication window [-60,300] seconds is not an age cutoff.
Historical grant checks never query McWorkflowRunGrant. Current head is sync evidence, not write authority.

## Evidence

TDD: first policy tests RED on missing implementation; evaluator tests RED on missing module;
annotation/upsert tests RED on missing module/constructor seam; canonical-observation and annotation
claim mismatch tests RED then GREEN; post-derivation error test RED then GREEN.

Interpreter: installed checkpoint-c backend venv, cwd isolated worktree backend, no uv sync.
SQLite fixtures only, scripted GitHub read client only, no live GitHub requests/refresh/database migration.
Full fixture snapshot rebuilt on two fresh databases, each with two syncs, produces identical summary and
actor assignment; partial next sync preserves raw source and denies verified fields.

- C3 policy/evaluator/sync/summary after review fixes: **60 passed in 4.66s**.
- C1/C2 + existing named regressions: 297 passed, 1 skipped before final second-repository test was added;
  that added test passed in Task 3 integration run (75 passed, 8 warnings).
- Full backend suite after all review fixes: **1029 passed, 2 skipped, 1 xfailed, 27 warnings in 167.35s**, command
  installed interpreter `-m pytest backend -q` from worktree root, task-done ledger retained.
- Black / isort / flake8: **PASS**, 14 changed Python files; mypy: **PASS**, 9 source files.
- `git diff --check`: **PASS**; schema/route/generated-client source files unchanged; quarantine reason_code
  remains a string and workflow response fields unchanged, so API client regeneration is unnecessary.
- First full run: 1 failed / 1023 passed because existing fake State omitted real McSyncState.meta;
  fixture adapted to real model and that regression passed, then full suite passed (1025 before review,
  1029 after review). Final fixture uses the actual McSyncState model and singleton DML result shape.
- Warnings include existing deprecated pagination/HTTP status usage and pooled SQLite connection cleanup;
  count is recorded without claiming a warning-free environment. No failure hidden.
- Deployment Python 3.12, live PostgreSQL, real GitHub/Clerk/Portless UI and operational trust configuration:
  **NOT TESTED in C3**. No deployment or runtime activation claim.
- Fresh independent whole-change review: **FAIL — 3 Important, no Critical or Minor**. One fix pass:
  - Older generation success/failure publishing: regression saw RED, then conditional generation update
    in the source transaction passed GREEN. Superseded run rollback prevents older projections/state
    from replacing a newer generation. Exception publication uses the same ownership guard.
  - Two repositories with card #163: regression saw RED, then all colliding v2 candidates denied GREEN;
    raw records remain and no legacy bare-number assignment silently selects an actor.
  - Conflicting source plus copied signed UUID: regression saw RED, then replay grouping over all eligible
    observations rejected the copied source GREEN, independent of source-conflict elimination/order.
  - Scoped fix tests: **33 passed** (includes existing partial-read regression); C3 all **60 passed**.
  - No second reviewer/re-review per executing-plans; final assurance is RED/GREEN plus full-suite evidence.
  - Reviewer declined-to-judge items are resolved explicitly in decisions 7–9 above.
  - Final full-suite-after-fixes: **1029 passed, 2 skipped, 1 xfailed, 27 warnings**; all three findings
    fixed in one pass. Earlier 1025-pass run is retained as history, not the final fix proof.
  - No deferred Minor findings; reviewer reported no Critical findings.

## Human acceptance — 2026-09-27

บอสสั่ง “ตรวจรับ C3 แล้วจัดทำแผน C4 writer”. ตรวจเอกสาร โค้ดที่เกี่ยวข้อง และ ledger
บน Native worktree `codex/workflow-attestation-c1`, HEAD
`f5fb9b8232f6ce7ee2353f24e31963f61b2a371b` แล้ว: รับ C3 เป็น disabled code checkpoint.
ข้อค้นพบ Important ทั้งสามแก้แล้วพร้อม RED/GREEN และ full-suite evidence ข้างต้น;
การตรวจรับใช้ผลทดสอบที่บันทึกไว้ ไม่ได้รัน suite ใหม่ในรอบที่แก้เฉพาะเอกสารนี้.
ข้อจำกัด NOT TESTED ยังคงเดิม และยังไม่มี commit หรือ runtime activation.

## Next gate

C3 Human acceptance recorded; review C4 design and implementation plan before C4 code. Runtime activation still needs separate ADR
trust policy, issuer enforcement, deployment and provisioning approval. No commit/push/PR/merge done.
