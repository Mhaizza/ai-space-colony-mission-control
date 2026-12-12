# Workflow actor authentication — Checkpoint 2 implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. Native ถูกเลือกแล้ว; รอ review ของแผนนี้ก่อน implementation

**Goal:** ตรวจ Human session และ AI run credentials แยกกัน พร้อม persistent revocation และ scope authorization โดยยังไม่เปิด runtime broker

**Architecture:** reuse verified AuthContext และ McPrincipal/roles เดิมผ่าน wrapper ที่เข้มกว่าสำหรับ workflow Human เพิ่ม run-grant persistence และ service ที่ไม่เชื่อ client identity ผล authorization ไม่ใช่ approval หรือ signing authority

**Tech Stack:** Python 3.12+, SQLModel/SQLAlchemy, Alembic, Pydantic 2, pytest; secrets/hashlib/hmac จาก standard library ไม่มี dependency ใหม่

**Spec:** [ข้อเสนอ Checkpoint 2](../specs/2026-09-26-workflow-actor-authentication-design.md)

## Global constraints

- Native ตามที่บอสเลือก; implement เองแล้วให้ผู้ตรวจอิสระตรวจทั้งชุดหนึ่งรอบ
- คง Checkpoint 1 ที่ untracked ไว้ และแยก ledger/checks ของ Checkpoint 2 ใน worktree เดิม; ไม่สร้าง base ที่ขาด library จาก 1
- ไม่ commit/push/PR/merge, ไม่ account change, ไม่มี live provisioning/operational credential
- ไม่มี new HTTP routes/allowlist/approval service/frontend/auth.py change หรือ projection/writer integration
- ไม่ apply migration หรือ restart runtime ที่รันอยู่; migration tests ใช้ isolated database เท่านั้น
- Lifetime default 900, range 1–3600 integer seconds; Human ต้อง Clerk + trusted + human-owner; local ไม่ให้ Human capability
- Record allowlist รุ่นแรก: Worker start_task, Reviewer review_result, Human human_approval
- ภายหลัง command execution ต้อง recheck revocation/authorization ณ side-effect boundary

## Review focus

1. Client ยัด actor/role/repo/card ใหม่: payload ต้องเทียบ server context + credential scope (Task 3)
2. Token หมดอายุพอดีหรือ revoke แล้ว restart: ตรวจ persisted state ไม่ใช้ capability cache (Task 2)
3. AI/issuer ถูก disable หรือถอน role หลัง issue: ตรวจสถานะปัจจุบันทุก request (Task 2)
4. Local identity ถูก provision เป็น Human: workflow wrapper ต้องปฏิเสธโดยไม่เปลี่ยน resolver เดิม (Task 1)
5. Reviewer ใช้ต่าง run แต่ principal เดียวกับผู้ทำ: ปฏิเสธตาม actor UUID ไม่ใช้ run/tool slug (Task 3)

## Task 1 — Human gate และ immutable interfaces

**Files:** Create `backend/app/mission/workflow_actor_types.py`, `workflow_human_identity.py`; Test `backend/tests/mission/test_workflow_human_identity.py`.

**Consumes:** `AuthContext`, `resolve_principal(auth, session) -> ResolvedPrincipal`, `AuthMode`, McPrincipal/McPrincipalRole.

**Produces:** frozen `WorkflowActor(actor_id: UUID, actor_class: Literal['worker','reviewer','human'], run_id: UUID|None, grant_id: UUID|None, mission_id: UUID|None, repo_id: int|None, card: int|None, worker_slug: str, role_slug: str, allowed_record_types: frozenset[str], auth_provider: Literal['clerk','run_credential'])`; `WorkflowActorError(code: closed Literal)`;
`async resolve_workflow_human(auth: AuthContext, session: AsyncSession) -> WorkflowActor`.
Human mission/repo/card ไม่ใช่สิทธิ์ทั่วโลก ต้องผ่าน context ของ Task 3; fields เหล่านี้เป็น null สำหรับ Human เท่านั้น

- [x] เขียน tests `test_local_human_row_is_rejected` -> human_session_required แม้มี row human/trusted/human-owner; `test_unregistered_clerk_subject` -> principal_not_registered; `test_ai_or_untrusted_or_missing_owner_role` -> principal_not_authorized; disabled -> principal_disabled
- [x] เขียน `test_verified_clerk_human_resolves` assert actor_id ตรง DB UUID, human, run_id/grant_id=null และไม่ INSERT principal; tests ไม่ใช้ account/token จริง
- [x] รัน `python -m pytest tests/mission/test_workflow_human_identity.py -q` ให้ RED ก่อน implement
- [x] Implement interfaces และ Human checks ตาม spec โดยไม่แก้ AuthContext/resolver เดิม; ห้าม HTTP body ส่งเข้าแทน trusted AuthContext
- [x] รัน tests GREEN ร่วม `tests/mission/test_principal_resolver.py`; ตรวจไม่มี runtime consumer และไม่เรียก approval service

## Task 2 — Persistent run grants และ credential authentication

**Files:** Create `backend/app/models/mc_workflow_identity.py`, `backend/app/mission/workflow_run_credentials.py`, `backend/migrations/versions/9b2e5c7d1a04_add_mc_workflow_run_grants.py`; Modify `backend/app/models/__init__.py` เพื่อ metadata discovery; Test `backend/tests/mission/test_workflow_run_credentials.py`, `test_workflow_identity_migration.py`.

**Consumes:** Task 1 Human resolver/types, existing AsyncSession and McPrincipal/roles, closed role/worker registries. `down_revision='8a1f4d6e2c9b'`; recheck heads ก่อน edit.

**Produces:** `McWorkflowRunGrant` ตาม columns/constraints ใน spec; strict frozen `RunGrantRequest(principal_id: UUID, actor_class: Literal['worker','reviewer'], run_id: UUID, mission_id: UUID, repo_id: int, card: int, worker_slug: str, role_slug: str, allowed_record_types: frozenset[str], ttl_seconds: int=900)`;
`IssuedRunCredential(grant_id: UUID, token: str [repr=False], expires_at: datetime)`;
`async issue_run_credential(auth: AuthContext, request: RunGrantRequest, session: AsyncSession, *, now: datetime) -> IssuedRunCredential`;
`async authenticate_run_credential(token: str, session: AsyncSession, *, now: datetime) -> WorkflowActor`;
`async revoke_run_credential(auth: AuthContext, grant_id: UUID, session: AsyncSession, *, now: datetime) -> None`.
now ต้องเป็น server-injected aware UTC ไม่รับ client; callers เป็นเจ้าของ transaction, services flush ไม่ commit

- [x] เขียน tests token correct -> AI actor/run/scope ตาม DB; stored secret_digest != raw secret/token; repr ของผล issue ไม่มี token; malformed/unknown/wrong secret -> invalid_credential โดยไม่เปิดเผย raw token
- [x] เขียน TTL tests 0/3601/bool ปฏิเสธ invalid_grant; default=900; issued_at boundary ผ่าน, before issue/at expiry ปฏิเสธ credential_expired; naive/non-UTC clock ปฏิเสธ invalid_grant
- [x] เขียน revocation test commit แล้วเปิด session ใหม่ authenticate -> credential_revoked; revoke ซ้ำ idempotent ไม่มี clear revoked_at; rollback issuance แล้ว token ต้องใช้ไม่ได้; competing revoke tests สะท้อน snapshot ณ authentication และระบุ recheck ของ writer
- [x] เขียน UTC storage roundtrip test บน SQLite/PostgreSQL ที่ใช้ได้; aware clock ทุกตัวเทียบเวลาเดิมหลังอ่าน DB แม้ driver คืน naive UTC ตาม storage contract
- [x] เขียน tests disabled AI/issuer, removed role และ non-human issuer; caller identity ทั้ง issuance/revoke ต้องมาจาก Human gate; invalid AI scope/role/worker pairing ปฏิเสธก่อน INSERT
- [x] รัน targeted suite RED แล้ว implement opaque 32-byte secret, strict token grammar, SHA-256 digest, compare_digest และ DB/current principal checks ทุกครั้ง
- [x] เพิ่ม model export/migration upgrade/downgrade สำหรับตารางใหม่นี้เท่านั้น; constraints/FKs/expiry/digest unique ตรง spec; downgrade ห้ามแตะ existing approval/projection tables
- [x] Migration tests upgrade จาก head เดิมและ downgrade กลับ ตรวจ table/index/FK บน disposable database; SQLite portability และ PostgreSQL test หากมี test DB ชัดเจน ห้ามใช้ env runtime credentials
- [x] GREEN targeted tests + `python -m alembic heads` ได้ head ใหม่หนึ่งอัน; ไม่รัน live upgrade

## Task 3 — Command scope และ separation of duties

**Files:** Create `backend/app/mission/workflow_actor_authorization.py`; Test `backend/tests/mission/test_workflow_actor_authorization.py`; Update contract docs ด้วย authentication boundary โดยไม่แก้ signing profile

**Consumes:** `WorkflowEventPayload` จาก Checkpoint 1 และ `WorkflowActor` จาก Tasks 1/2.
**Produces:** frozen `WorkflowCommandContext(mission_id: UUID, repo_id: int, card: int, implementation_actor_id: UUID|None)`;
frozen `AuthorizedWorkflowCommand(actor: WorkflowActor, payload: WorkflowEventPayload, context: WorkflowCommandContext)`;
`authorize_workflow_command(actor: WorkflowActor, payload: WorkflowEventPayload, context: WorkflowCommandContext) -> AuthorizedWorkflowCommand`.
Context มาจาก trusted server read ไม่ใช่ request body; type/result ไม่เพิ่ม can_decide/approval capability

- [x] เขียน `test_worker_cannot_choose_another_actor_or_human_class` และ AI run mismatch -> scope_mismatch; repo/card/mission mismatch แยกแต่ละ field -> scope_mismatch
- [x] เขียน closed matrix tests Worker start_task ผ่านเฉพาะ worker/role ที่ grant ให้; Reviewer review_result ผ่านเฉพาะ qa-reviewer/chatgpt-reviewer; Human human_approval ผ่านเฉพาะ human/human-owner; type อื่น/role เปลี่ยน -> command_not_allowed
- [x] เขียน self-review tests implementation_actor_id=reviewer actor UUID แม้คนละ run -> self_review_forbidden; null implementation actor -> review_context_required; separate actor UUID ผ่านแม้ GitHub author ร่วมกัน
- [x] เขียน tests signed claim ที่อ้าง Human แต่ caller Worker ยังถูกปฏิเสธ; payload/context frozen และผลผ่านไม่เรียก approval_service/DB/network/signing
- [x] RED ก่อน implement แล้ว GREEN ตาม scope checks; ไม่ authorise projected historical events ด้วย current bearer token (Checkpoint 3 ต้องมี issuer/provenance contract ต่างหาก)
- [x] บันทึก docs ว่า token grant authenticated caller, signature verified event และ contextual authorization เป็นคนละขั้น; exact head/artifact/replay ไม่ถูกเปิด gate จากผลนี้

## Task 4 — Verification, review และส่งมอบ

**Files:** Create `docs/superpowers/plans/2026-09-26-workflow-actor-authentication-checkpoint-2-validation.md`; Update spec/contract ตามผล implementation ที่ตรวจจริง

Interpreter บนเครื่องนี้ใช้ `C:\Users\Mhaiz\Projects\ai-space-colony-mission-control-checkpoint-c\backend\.venv\Scripts\python.exe` จาก cwd backend ของ isolated worktree; คำสั่ง python ด้านล่างหมายถึง path นี้ ห้าม uv sync เปลี่ยน deps

- [x] รัน targeted `python -m pytest tests/mission/test_workflow_human_identity.py tests/mission/test_workflow_run_credentials.py tests/mission/test_workflow_identity_migration.py tests/mission/test_workflow_actor_authorization.py -q`
- [x] รัน regression `python -m pytest tests/mission/test_workflow_attestation.py tests/mission/test_workflow_attestation_keys.py tests/mission/test_principal_resolver.py tests/mission/test_mission_approvals_security.py tests/mission/test_mutation_guard_approvals.py -q`
- [x] รัน full backend suite `python -m pytest`; เทียบ baseline 911 passed, 1 skipped, 1 xfailed จาก Checkpoint 1 และรายงาน warnings/skip/xfail ตามจริง
- [x] Black/isort/flake8 บน Python files ใหม่และ model export ที่เปลี่ยน; mypy modules ใหม่; `git diff --check`; ตรวจเฉพาะ scoped changes รวม untracked files
- [x] Fresh independent whole-change reviewer ใช้ Native workflow, อ่าน C1/C2 docs/interfaces และ ledger; แก้ Important/Critical findings พร้อม RED/GREEN tests
- [x] ส่ง validation ที่ระบุ SHA/working tree, migration engines ที่ทดสอบจริง, token storage/redaction, permission matrix, warnings และสิ่งที่ยังไม่เปิดใช้
- [ ] Human acceptance ก่อน Checkpoint 3; deployment/provisioning/account/write และ commit/push/PR gates คงแยก

## Self-review และ execution handoff

Coverage: Human separation Task 1, durable run credentials/expiry/revoke Task 2,
impersonation/scope/separation Task 3, tests/review Task 4
No runtime caller ในแผนนี้ จึงยังไม่อ้างว่า AI/Human ใช้งานจริงได้
Activation ต้อง deployment plan กับ ADR authority/provenance ที่ตกลงแล้ว
Checkpoints 3/4 รับผิดชอบ historical trust/replay/head และ writer recheck/transaction
Plan อาศัย public interfaces จาก C1 ที่อยู่ใน worktree ไม่พึ่ง commit ที่ยังไม่มี

ตัวอย่าง assertion ที่ต้องตรึงก่อน implement โดย fixtures ใช้ isolated DB:

```python
with pytest.raises(WorkflowActorError) as exc:
    await resolve_workflow_human(local_auth, session)
assert exc.value.code == "human_session_required"

with pytest.raises(WorkflowActorError) as exc:
    await authenticate_run_credential(token, new_session, now=expiry)
assert exc.value.code == "credential_expired"

with pytest.raises(WorkflowActorError) as exc:
    authorize_workflow_command(reviewer, review_payload, self_review_context)
assert exc.value.code == "self_review_forbidden"
```

บอสเลือก Native แล้ว ขอ review ขอบเขตและค่าที่กำหนดใหม่ใน spec/plan นี้
ก่อน implementation; ไม่ต้องเลือก execution method ซ้ำ

## Execution record

Approved Native; see [validation](2026-09-26-workflow-actor-authentication-checkpoint-2-validation.md).
Migration ruling: target revision upgraded/downgraded on a SQLite prerequisite schema;
PostgreSQL offline SQL compiles; live PostgreSQL/full prior-chain/isolation testing remains NOT TESTED.
Human cache finding fixed using explicit refresh plus three RED/GREEN regressions.
