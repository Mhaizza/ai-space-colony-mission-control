# C4A Disabled Workflow Writer Implementation Plan

> For agentic workers: REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task.
> วิธีที่บอสเลือกไว้: Native. ทำ implementation เอง แล้วให้ fresh reviewer ตรวจ whole change.
> แผนนี้ proposed; รอ review เอกสารก่อน code. ไม่ commit ตาม delivery gate ของบอส.

**Goal:** สร้าง internal append-only writer ที่ตรวจ actor/consent และเก็บ delivery อย่าง durable โดยปิด runtime ไว้.
**Architecture:** C2 authentication → repo-qualified C3 context → frozen signed preview → Human consent →
durable CAS dispatch → isolated issue-comment publisher → verified receipt/read-only reconciliation.
**Tech Stack:** Python/FastAPI service internals, SQLModel/SQLAlchemy/Alembic, existing Ed25519 dependency,
pytest/SQLite/scripted HTTP; production PostgreSQL เป็น activation gate.
**Spec:** [C4 design](../specs/2026-09-27-workflow-writer-checkpoint-4-design.md).

## Global Constraints

- C3 accepted disabled checkpoint; C4A ไม่มี route, frontend, queue/runtime wiring หรือ secret provisioning.
- ไม่เปลี่ยน ADR/mutation allowlist/read-only client; ไม่เขียน GitHub หรือ migrate live DB.
- First live scope ยังเป็นหนึ่ง approved comment ที่ `mhaizza21/ai-space-colony-sim#163` เท่านั้น.
- ทุก identity ใช้ `(mission_id, repo_id, card)`; ห้ามใช้ bare-card assignments เป็น authority.
- ต่อ operation มี POST attempt สูงสุดหนึ่งครั้ง; timeout ไม่ retry POST. Unknown ค้างได้โดยตั้งใจ.
- No commit/push/PR/merge. เก็บหลักฐานใน worktree/ledger; code review ไม่ใช่ deployment approval.

## Review Focus

1. Shared GitHub identity หรือ publication consent ถูกยกระดับเป็น Human event — Task 1/4 actor tests.
2. Repo คนละตัวแต่ card เดียวกัน หรือ head เปลี่ยน — Task 1 context และ Task 4 revalidation tests.
3. Duplicate prepare/dispatch และ process crash — Task 2 CAS/concurrency และ Task 4 restart tests.
4. Timeout/partial pagination/late response ถูกถือว่าปลอดภัยให้ repost — Task 3/4 unknown tests.
5. Preview body/key/expiry เปลี่ยนหลัง consent หรือ credential รั่ว — Task 1 signing และ Task 3/4 secrecy tests.

## File map และ interfaces

เพิ่ม:

- `backend/app/mission/workflow_writer_types.py`: frozen dataclasses `WriterTarget`, `WriterRequest`,
  `WriterPolicy`, `WriterContext`, `PublicationPreview`, `PublicationReceipt` และ closed state/error enums.
  Request มี target, idempotency_key (1–128 ASCII characters), existing validated record fields เท่านั้น.
  Policy มี enabled (default False), approved repo-ID/name mapping/targets, trusted numeric publisher IDs,
  signing key ID และ C3 read policy. Preview มี operation_id, event_id, target, body, body_sha256, expires_at.
- `backend/app/mission/workflow_writer_context.py`:
  `async load_writer_context(reader, target: WriterTarget, policy: WriterPolicy) -> WriterContext`.
  Reader protocol ให้ complete raw comments/PR heads/repo metadata; context มี completeness,
  implementation actor, accepted review/artifact/head, observed_at. ใช้ C3 evaluator ไม่ใช้ cached annotation.
- `backend/app/mission/workflow_writer_signing.py`:
  `build_signed_preview(command: AuthorizedWorkflowCommand, *, operation_id: UUID, event_id: UUID,
  issued_at: datetime, policy: WriterPolicy, signer: WorkflowSigner) -> PublicationPreview`.
  `WorkflowSigner.sign(key_id: str, payload_bytes: bytes) -> bytes`; injected server provider only.
- `backend/app/models/mc_workflow_publication.py`: model/constraints/indexes ตาม spec.
- `backend/app/mission/workflow_publication_store.py`: async session store, explicit transaction ownership:
  `prepare(request, actor, preview)`, `approve(operation_id, consent)`,
  `claim_dispatch(operation_id, expected_version, attempt_id)`, `finish_attempt(operation_id, attempt_id, outcome)`.
  Return immutable snapshots; broker commits claim ก่อน network. Consent ถูกสร้างหลัง Clerk verification
  เท่านั้น; store ตรวจ digest/expiry และ CAS ไม่ใช่ authentication provider.
- `backend/app/mission/github_issue_comment_publisher.py`:
  `async publish(target: WriterTarget, body: str) -> PublicationReceipt`,
  `async find_publication(preview: PublicationPreview) -> ReconciliationOutcome`.
  Inject allowlisted policy, separate credential provider, HTTP transport และ clock; no generic mutation API.
  Outcome เป็น published/unknown/rejected/conflict พร้อม bounded evidence; verify parser/key/source checks.
- `backend/app/mission/workflow_writer.py`: internal `WorkflowWriter` injected store/reader/signer/publisher/clock:
  `prepare(request, auth_input) -> PublicationPreview`,
  `approve(operation_id, human_auth, expected_body_sha256) -> PublicationPreview`,
  `execute(operation_id, actor_auth, human_auth) -> PublicationOutcome`,
  `reconcile(operation_id) -> PublicationOutcome` (read-only; no POST).
  Auth input ใช้ C2 AuthContext หรือ run token ตาม actor class; never persist tokens.
- `backend/migrations/versions/c4a71d8e2b90_add_mc_workflow_publications.py`:
  parent `9b2e5c7d1a04`; ตรวจ revision ไม่ชนก่อนสร้าง.
- Tests: `test_workflow_writer_context.py`, `test_workflow_writer_signing.py`,
  `test_workflow_publication_store.py`, `test_workflow_publication_migration.py`,
  `test_github_issue_comment_publisher.py`, `test_workflow_writer.py` ใน `backend/tests/mission/`.

แก้เพียง model registration ใน `backend/app/models/__init__.py` และ C4 docs/validation ledger.
ไม่แก้ generated API, routes, config, C3 public response หรือ read-only client.
ถ้า existing C3 evaluator ต้องการ private helper ให้ reuse ผ่าน existing public evaluation seam;
ถ้าทำไม่ได้โดยไม่เปลี่ยน authority contract ให้หยุดพร้อมเสนอ scoped amendment.

## Task 1 — Qualified context และ immutable signing preview

Consumes C1 canonical/parser/key contracts, C2 actor/command authorization, C3 pure batch evaluator.
Produces types/context/signing interfaces ข้างต้น. Context reader ต้องยืนยัน project-linked target/repo ID
และ completeness; Human mission rights ตรวจจาก trusted policy ไม่ใช่ fields ที่ caller ส่ง.

- [ ] Step 1: เขียน context/signing tests: same card different repo ไม่เลือกข้าม repo,
  incomplete/mixed/replay denied, exact review/head, missing implementation actor denied,
  caller cannot supply actor/key/time/UUID/raw body, Human consent ไม่เปลี่ยน AI identity,
  invalid key/historical grant denied, canonical signature verifies, body byte limit และ UTC expiry 120s.
- [ ] Step 2: รัน RED: `python -m pytest backend/tests/mission/test_workflow_writer_context.py backend/tests/mission/test_workflow_writer_signing.py -q`.
  Expected FAIL จาก missing modules/seams; บันทึกเหตุผลจริง.
- [ ] Step 3: เพิ่ม types และ context adapter/signing helper ตาม signatures;
  reject enabled=False ที่ broker entry (pure signing helper ใช้ fixture policy ได้),
  freeze body/hash และใช้ C1 parser/verification กับ signed envelope ก่อนคืน preview.
- [ ] Step 4: รันคำสั่งเดิม Expected PASS. ห้ามใช้ operational key หรือ live GitHub.

## Task 2 — Durable operation/consent และ atomic ownership

Consumes Task 1 types. Produces registered model, migration และ store snapshots/transitions.
เพิ่ม unique operation/event/mission-key constraints และ CHECK state; repo-wide active claim
ใช้ partial unique index `(repo_id)` เมื่อ state IN ('dispatching','unknown') บน SQLite/PostgreSQL.
Index นี้ทำให้สอง operations คนละ mission ใน repo เดียวกันส่งพร้อมกันไม่ได้; unknown ต้อง resolve ก่อน.
Unique violation ต้องอ่าน winner โดยไม่ปล่อย session อยู่ failed transaction.

- [ ] Step 1: เขียน store/migration tests: same key returns original; different body/actor/run/target conflicts;
  concurrent prepare returns one immutable row; approved digest/expiry enforcement;
  two sessions CAS one dispatch winner; different operations same repo blocked; different repo independent;
  stale attempt cannot finish; dispatch survives new session/process; no tokens in rows;
  upgrade/downgrade offline schema และ constraints. Downgrade destructive ใช้ disposable fixture DB เท่านั้น.
- [ ] Step 2: รัน RED: `python -m pytest backend/tests/mission/test_workflow_publication_store.py backend/tests/mission/test_workflow_publication_migration.py -q`.
- [ ] Step 3: เพิ่ม model/migration/store; lock grant/principal rows ใน stable UUID order ตอน broker auth claim;
  state transition CAS ต้องตรวจ current state/version/attempt และ unique scope claim.
  Caller transaction commit หลัง durable dispatch reservation; ไม่มี network call ใน store.
- [ ] Step 4: รันเดิม Expected PASS. บันทึก SQLite coverage และ PostgreSQL concurrency NOT TESTED แยก.

## Task 3 — Isolated append-only publisher และ read reconciliation

Consumes frozen preview/policy/key contracts. Produces publisher/outcome protocol.
Reuse existing HTTP dependency; transport injection ต้องให้ tests ทำงานโดยไม่เปิด port.

- [ ] Step 1: เขียน transport tests: one allowlisted POST only, wrong host/target/redirect denied,
  no edit/delete/project paths, writer token แยกจาก read token, log/error redaction,
  201 requires exact readback signature/source/time/publisher, 4xx rejected, 5xx/reset/timeout unknown,
  malformed 201 unknown, full paginated one match published, copied/conflicting IDs conflict,
  partial/cap/zero matches unknown, retry-after read behavior และ no second POST ในทุก failure.
- [ ] Step 2: รัน RED: `python -m pytest backend/tests/mission/test_github_issue_comment_publisher.py -q`.
- [ ] Step 3: เพิ่ม client เฉพาะ issue comments endpoint; timeout 10s, redirect/retry disabled,
  receipt/readback validation และ reconciliation ที่ verify signature ก่อนเชื่อ UUID.
  Match scope ใช้ target+event/operation IDs+frozen body; C3 freshness ของ source ยังต้องผ่าน.
- [ ] Step 4: รันเดิม Expected PASS; scripted transport เท่านั้น. Read-only guard regressions ยังต้องผ่าน.

## Task 4 — Broker authorization/consent/dispatch และ crash semantics

Consumes Tasks 1–3 plus C2 fresh auth. Produces internal broker; ไม่มี application startup consumer.

- [ ] Step 1: เขียน orchestration tests: disabled default causes zero signing/storage/POST side effects;
  AI run revoked/expired or issuer disabled denied; local auth cannot consent;
  Human target rights and exact body consent; swapped actor/run/type/artifact/head denied;
  preview expiry equality denied; recheck latest head and grants before claim;
  concurrent execute one attempt; crash before claim permits later fresh authenticated execute;
  crash after claim becomes unknown with zero repost; restart reconciles receipt;
  late old response cannot overwrite newer terminal evidence; unknown does not release repo claim;
  source window/head changes after POST never cause replacement comment; delivery ≠ task approval.
- [ ] Step 2: รัน RED: `python -m pytest backend/tests/mission/test_workflow_writer.py -q`.
- [ ] Step 3: เพิ่ม WorkflowWriter methods ตาม signatures; authenticate ก่อนคืน operation ของ caller,
  prepare ใช้ stable idempotency winner; approve ใช้ trusted Clerk Human; execute ตรวจ Human/actorใหม่,
  lock and validate DB auth state, CAS claim และ commit ก่อน POST; persist outcome แยก transaction.
  Persist failure หลัง network ไม่สำเร็จให้ durable dispatching รองรับ reconcile; ไม่ POST ซ้ำ.
  Unknown/reconcile ไม่สร้าง consent/key/credential ใหม่; execution side effects ไม่มี app wiring.
- [ ] Step 4: รันเดิม Expected PASS แล้วรัน tests Tasks 1–3 ร่วมเพื่อยืนยัน interfaces.

## Task 5 — Acceptance evidence และ Native whole-change review

- [ ] Step 1: ตรวจ spec coverage กับ tests ทุก Review Focus; เพิ่ม edge test ที่ยังตกหล่นก่อน final checks.
- [ ] Step 2: รัน `python -m pytest backend -q` จาก worktree root ด้วย installed interpreter:
  `C:/Users/Mhaiz/Projects/ai-space-colony-mission-control-checkpoint-c/backend/.venv/Scripts/python.exe`.
  รัน Black/isort/flake8/mypy ตาม repo commands กับ C4 source/tests และ `git diff --check`.
  Expected PASS; รายงาน skip/xfail/warnings จริง ไม่มี stale C3 result แทน C4 proof.
- [ ] Step 3: เขียน `2026-09-27-workflow-writer-checkpoint-4-validation.md` และ ledger
  `.superpowers/sdd/2026-09-27-workflow-writer-checkpoint-4/progress.md` พร้อม exact commands/results.
  แยก PASS offline และ NOT TESTED production; ตรวจไม่มี route/env/allowlist/runtime changes.
- [ ] Step 4: ใช้ fresh whole-change reviewer ตาม Native executing-plans; ตรวจ actual dirty/untracked diff
  จาก C4 baseline ไม่ใช้ commit range ที่ว่าง. ทำ fixes ตาม skill แล้วทดสอบที่เหมาะสม.
- [ ] Step 5: ส่ง C4A disabled checkpoint ให้บอสตรวจรับ; คง worktree โดยไม่ commit/push.
  C4B activation ยังต้อง ADR, provisioning, PostgreSQL/Clerk/Python3.12/GitHub และ exact comment consent.

## Planning self-review — 2026-09-27

ตรวจเองตาม writing-plans: spec coverage map = trust/context/signing Task 1;
durability/scope lock Task 2; transport/source evidence Task 3; consent/crash Task 4;
validation/activation boundary Task 5. Review Focus ทั้งห้ามี tests ระบุแล้ว.
Names/signatures ตรงกัน; store transaction ownership และ unknown behavior ชัดเจน.
เขียน proposed spec และ conditional plan พร้อมกันตามคำขอของบอส ไม่เริ่ม product code.
ยังไม่ provision stable repo ID/key/token และไม่อ้างว่า offline tests เป็น live concurrency proof.
