# Workflow v2 read integration — Checkpoint 3 implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task. Native ถูกเลือกและแผนย่อยนี้อนุมัติแล้ว; runtime activation และ C4 ยังมี gate แยก

**Goal:** อ่าน/derive signed v2 events แบบ fail closed พร้อม historical actor authority, replay/source/head checks และ disabled-by-default adapter integration

**Architecture:** pure historical policy + batch evaluator แยกจาก current caller authentication; sync/read services รับ policy injection อย่างชัดเจน และใช้ completeness/digest/fingerprint ป้องกัน stale derived cache

**Tech Stack:** Python 3.12+, Pydantic 2/cryptography ที่มีอยู่, SQLModel, pytest; ไม่มี dependency ใหม่

**Spec:** [Checkpoint 3 design](../specs/2026-09-27-workflow-v2-read-integration-design.md)

## Global constraints

- Native; worktree `codex/workflow-attestation-c1` ที่มี C1/C2 uncommitted ใช้ต่อโดยไม่ overwrite
- No commit/push/PR/merge, live refresh/migration, external/account/provisioning/write actions
- Default disabled; ไม่มี runtime trust grants/keys จริง, ไม่มี routes หรือ mutation allowlist change
- v1 parser/authorization และ partial-read tombstone rules ต้องคง behavior เดิม
- Current bearer token expiry ไม่เป็น historical event policy; ไม่อ่าน McWorkflowRunGrant เพื่อ rebuild
- Shared GitHub login ไม่เป็น actor UUID; Human signing authority ต้อง explicit operator policy
- Publication freshness: source_created-issued_at ∈ [-60,300] seconds; PR heads repo-qualified; path head unresolved -> deny
- ห้าม first-wins บน replay/conflicting actor assignment; partial scope ให้ v2 pending

## Review focus

1. Trusted broker key เซ็น Human claim โดยไม่มี Human grant: deny (Task 1)
2. UUID copy มาหลัง page แรก หรือ operation ชนคนละ body: deny ทุก eligible source ไม่ขึ้นกับ order (Task 2)
3. PR #เดียวกันคนละ repo หรือ missing created_at/publisher ID: deny/resolve repo-qualified เท่านั้น (Task 2/3)
4. Policy revoke/rotation หรือ sync ล้มหลังรอบเก่า accepted: cache ต้องไม่ให้ gate (Task 3)
5. Worker slug เดียวแต่คนละ actor หรือ v1 worker ถูกใช้แทน actor UUID: deny v2 review/approval (Task 2)

## Task 1 — Historical policy และ immutable interfaces

**Files:** Create `backend/app/mission/workflow_read_policy.py`; Modify `workflow_attestation_keys.py` เพิ่ม read-only accessor; Test `backend/tests/mission/test_workflow_read_policy.py`.

**Consumes:** C1 TrustedKeyRegistry, SignatureVerifiedEvent; C2 shared closed scope matrix.
**Produces:** frozen validated `HistoricalActorGrant(key_id: str, actor_id: UUID, actor_class: Literal['worker','reviewer','human'], run_id: UUID|None, mission_id: UUID, repo_id: int, cards: frozenset[int], worker_slug: str, role_slug: str, allowed_record_types: frozenset[str], valid_from: datetime, valid_until: datetime, revoked: bool)`;
`TrustedKeyRegistry.snapshot() -> Mapping[str,TrustedSigningKey]` immutable snapshot เพื่อ fingerprint ทั้ง key configuration โดยไม่อ่าน private fields;
immutable `WorkflowReadPolicy(keys: TrustedKeyRegistry, grants: tuple[HistoricalActorGrant,...], publisher_user_ids: frozenset[int], enabled: bool=False)` with `fingerprint: str`;
`WorkflowReadError(code: closed Literal จาก spec)`;
`authorize_historical_event(event: SignatureVerifiedEvent, policy: WorkflowReadPolicy, *, mission_id: UUID) -> HistoricalActorGrant`.

- [ ] เขียน tests key ที่ไม่มี matching Human grant -> untrusted_actor แม้ signature valid; actor/run/key/mission/repo/card/worker/role/type mismatch -> deny
- [ ] เขียน grant window tests valid_from inclusive/valid_until exclusive, past valid event ไม่ใช้ current now; revoked grant rejects historical; Human requires null run และ exact human-owner/human_approval
- [ ] เขียน config tests missing key, overlap/duplicate scope, mutable input refs, bool IDs, naive clocks, invalid scope -> safe configuration error; immutable key snapshot ไม่มี mutation ผ่าน returned map; fingerprint เปลี่ยนเมื่อ key/grant/revoke/publisher/enabled เปลี่ยน แต่ input order ไม่เปลี่ยน
- [ ] RED ก่อน implement แล้ว GREEN; policy รับ signature-verified event เท่านั้นและไม่เรียก Clerk/credential DB

## Task 2 — Batch source/replay/head/role evaluator

**Files:** Create `backend/app/mission/workflow_read_validation.py`; Test `backend/tests/mission/test_workflow_v2_read_validation.py`.

**Consumes:** Task 1 policy, C1 parser/verifier, ParsedWorkflowRecord + existing validation helpers.
**Produces:** frozen `WorkflowCommentObservation(repo_id: int, comment_id: int, publisher_user_id: int, issue_number: int, source_id: str, body: str, created_at: datetime, updated_at: datetime, authoritative: bool)`;
`WorkflowReadContext(mission_id: UUID, complete: bool, artifact_repositories: Mapping[str,int], pr_heads: Mapping[tuple[int,int],str])` with immutable maps;
`VerifiedWorkflowCandidate(source: WorkflowCommentObservation, event: SignatureVerifiedEvent, record: ParsedWorkflowRecord, grant: HistoricalActorGrant)`;
`WorkflowReadFinding(source_id: str, code: str)` closed codes from spec;
`WorkflowBatchResult(accepted: tuple[VerifiedWorkflowCandidate,...], findings: tuple[WorkflowReadFinding,...], complete: bool, policy_fingerprint: str)`;
`evaluate_workflow_batch(observations: tuple[WorkflowCommentObservation,...], policy: WorkflowReadPolicy, context: WorkflowReadContext) -> WorkflowBatchResult`.

- [ ] เขียน valid signed start/review/Human fixtures: separate actors, linked issue, publisher numeric ID, exact qualified PR head และ earlier approved review
- [ ] Source tests edited/missing metadata, repo/card/publisher wrong, future/delayed publication [-60,300] boundary, unknown/path artifact, stale head -> fail closed ไม่มี raw errors
- [ ] Replay tests identical same-source observation idempotent; same event on two sources, operation ID duplicate across payloads -> reject all; reverse input/page order ให้ accepted/findings เหมือนเดิม; unsigned forged duplicate ID ไม่ poison valid event
- [ ] Actor tests same slug/different actor assignments -> ambiguous card; Reviewer self/missing implementation actor/v1-only assignment -> deny; Human lacking earlier exact-head approved review -> deny
- [ ] Cross-version/invalid supersedes target -> deny; Worker nonnull supersedes deny; scope incomplete -> accepted empty/pending ไม่ tombstone
- [ ] RED ก่อน implement แล้ว GREEN; แยก signature/policy/source pass กับ replay pass และ derivation pass โดยไม่ reuse GitHub login as actor
- [ ] Existing validators reuse เฉพาะ structural semantics; v2 actor conflicts ต้องไม่ถูกลดเหลือ worker slug conflict

## Task 3 — Sync/read integration และ stale-cache protection

**Files:** Modify `backend/app/mission/sync.py`, `read_service.py`, `types.py`; Create `backend/app/mission/workflow_read_projection.py`; Test `backend/tests/mission/test_workflow_v2_sync.py`, `test_workflow_v2_read_summary.py`; Existing regression `test_read_service.py` และ sync tests ใน `backend/tests/` ที่ค้นจาก callsites ก่อน edit.

**Consumes:** Task 2 batch result + policy. Read summary กับ sync ต้องรับ policy object เดียวกันอย่างชัดเจน; default None ไม่เปิด v2.
**Produces:** optional `GitHubSyncService(..., workflow_read_policy: WorkflowReadPolicy|None=None, workflow_mission_id: UUID|None=None)`;
`get_workflow_summary(..., workflow_read_policy: WorkflowReadPolicy|None=None)` และ passthrough arguments จาก mission detail helper ที่เรียกโดย server เท่านั้น;
`build_v2_projection_annotation(candidate: VerifiedWorkflowCandidate, *, policy_fingerprint: str, generation_id: UUID) -> dict[str, object]`;
`validate_v2_projection_annotation(payload: Mapping[str,object], *, policy: WorkflowReadPolicy, scope_complete: bool, generation_id: UUID) -> bool`.
Annotation มี status, policy_fingerprint, generation_id, source_digest (SHA-256 body + normalized source metadata) และ verified event metadata จาก candidate; signature profile ไม่เปลี่ยน

- [ ] Integration tests default None -> v1 behavior เดิม, v2 disabled; mixed markers ไม่ fallback v1; explicit fixture policy -> accepted v2 fields/assignment จาก actor UUID
- [ ] Fetch stable repository ID ผ่าน read-only repo metadata เมื่อ enable v2; cache per sync, source timestamps ไม่ fallback utcnow; PR head mapping (repo_id,number) ไม่ข้าม qualifier
- [ ] ปรับ private derivation seam ให้ batch evaluate v2 แล้ว merge เฉพาะ accepted candidates เข้าผล read; v1 registry ยังใช้เฉพาะ v1; mixed-version assignment ambiguous -> v2 fail closed ไม่เปลี่ยน v1 rule
- [ ] Set McSyncState metadata workflow-v2 completeness=false กับ generation UUID ใหม่ตั้งแต่เริ่ม run ก่อน network; mark true+fingerprint เฉพาะ required scope complete; completeness ของ project/issues/comments/required heads มาจาก reconciler/read results ไม่เดา global status
- [ ] Strip `_workflow_v2` จาก remote payload ก่อน upsert; overwrite annotations ของทุก cached v2 comment ทุก derivation รวม known invalid/revoked/pending; ไม่ delete raw cache เพราะ validation fail
- [ ] Tests failed/partial second sync หลัง accepted -> summary/gates pending แม้ row เดิมยังอยู่; missing policy/fingerprint/generation mismatch/body or source metadata digest change/forged remote annotation -> no verified v2 fields
- [ ] Read summary refresh state ก่อน/หลังโหลด rows; test concurrent generation change ระหว่างอ่าน -> pending แทนใช้ accepted rows จากคนละรอบ
- [ ] Tests same full GitHub fixture snapshot+policy บน fresh DB กับ repeated sync ได้ accepted assignments/summary เหมือนกัน; ไม่พึ่ง run token tables
- [ ] Add closed QuarantineReason groups `workflow_v2_disabled`, `workflow_v2_untrusted`, `workflow_v2_invalid`, `workflow_v2_replay`, `workflow_v2_pending` และ safe diagnostic subcode; no new API response fields/can_decide
- [ ] RED/GREEN tests ใช้ fake GitHubReadClient และ temporary SQLite; ไม่มี GitHub calls/write จริง

## Task 4 — Verification, review และส่งมอบ

**Files:** Update `docs/workflow-attestation-v2-contract.md`; Create `docs/superpowers/plans/2026-09-27-workflow-v2-read-integration-checkpoint-3-validation.md`.

- [ ] Interpreter ใช้ installed checkpoint-c backend venv โดย cwd backend ของ isolated worktree; no uv sync/dependency install
- [ ] Targeted tests ทั้ง 5 new files จาก Tasks 1–3; C1/C2 tests และ existing regression `tests/mission/test_workflow_and_auth.py`, `test_reconciliation.py`, `test_github_client_and_guard.py`, `test_read_service.py`, `test_mission_approvals_security.py`, `test_mutation_guard_approvals.py`; รายงาน pass/skip/failure ตามจริง
- [ ] `python -m pytest` full suite baseline C2: 969 passed, 2 skipped, 1 xfailed; รายงาน warnings/failures จริง
- [ ] Black/isort/flake8 scoped files, mypy changed source, `git diff --check`; ตรวจ OpenAPI schema ไม่เปลี่ยน หากพบเปลี่ยนต้องบันทึก ruling และ regenerate client แทน edit generated files
- [ ] Independent fresh whole-change review ตาม Native; แก้ Important/Critical พร้อม tests RED/GREEN และ green full suite; ไม่ commit/push
- [ ] Validation ระบุ trust assumptions, replay scope/deleted-source limits, timestamp policy, issuer grant semantics, partial-read safety, rebuild evidence และ runtime disabled
- [ ] Human acceptance ก่อน C4 writer; ADR trust policy/deployment/provisioning ยังรับแยกก่อน runtime activation

## Self-review และ handoff

Historical authority Task 1; source/replay/head/separation Task 2; cache and adapter/read
Task 3; regression/rebuild/review Task 4. C1 signing format และ C2 caller auth ไม่เปลี่ยน
Rebuild ไม่ต้อง bearer credentials; deleted GitHub history/other installation replay
ไม่อ้างว่าพิสูจน์ได้ และไม่ได้แทน durable writer operation idempotency
ค่าที่ต้องรับเพิ่มคือ issuer authority grants, publication window, duplicate policy,
partial-read pending gate และ integration seam; Native คงเดิม รายละเอียดนี้อนุมัติแล้ว

ตัวอย่าง behavior assertions ก่อน implement:

```python
assert authorize_historical_event(expired_bearer_but_valid_signed_event, policy,
                                  mission_id=mission_id) == approved_historical_grant
assert evaluate_workflow_batch((copied_a, copied_b), policy, complete_context).accepted == ()
assert evaluate_workflow_batch((copied_b, copied_a), policy, complete_context).accepted == ()
assert evaluate_workflow_batch((valid_source,), policy, partial_context).accepted == ()
```
