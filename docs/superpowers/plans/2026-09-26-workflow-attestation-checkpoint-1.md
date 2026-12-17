# แผน implementation — Workflow attestation Checkpoint 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. วิธี execution ต้องได้รับเลือกจากบอสก่อนเริ่ม

**Goal:** สร้าง parser และตัวตรวจลายเซ็นของ record เวอร์ชันใหม่ที่ทดสอบแยกได้ โดยยังไม่ให้สิทธิ์ actor หรือเปิด writer

**Architecture:** แยกการตรวจรูปแบบข้อมูลและลายเซ็นออกจากการอนุญาตให้ทำงาน ใช้ payload ที่มี schema ปิดและ Ed25519 ผ่าน cryptography ที่มีอยู่แล้ว คืนผลตรวจแบบมีชนิดข้อมูลชัดเจน ห้ามนำผลว่าลายเซ็นถูกต้องไปถือว่า Human อนุมัติ

**Tech Stack:** Python 3.12+, Pydantic 2, cryptography 45.0.7, pytest; ไม่มี dependency ใหม่ใน checkpoint นี้

**Spec:** [แบบที่บอสยอมรับแนวทางแล้ว](../specs/2026-09-26-single-github-account-identity-design.md)

สถานะแผน: พร้อมให้ตรวจ รายละเอียด v2 ด้านล่างเป็นข้อเสนอทางวิศวกรรมที่ต้องรับใน contract review ยังไม่ใช่ contract ที่เปิดใช้แล้ว

## เหตุผลที่แบ่ง checkpoint

แบบรวมมี authentication, record/signature, projection integration และ writer ที่มีวงจรชีวิตต่างกัน แผนนี้ทำเฉพาะ contract และ pure verification เป็น library ที่ทดสอบได้เอง แผนของ checkpoint ถัดไปต้องใช้ interface ที่ตรวจรับแล้วจากรอบนี้

## ข้อกำหนดร่วม

- GitHub ยังคงเป็นแหล่ง workflow หลัก การตรวจรับแนวทางไม่ได้ยอมรับการแก้ ADR แทนบอส
- v1, PrincipalRegistry, mutation allowlist, local/Clerk auth และ approval policy เดิมไม่เปลี่ยนใน checkpoint นี้
- ไม่เพิ่ม route, migration, principal, key จริง, credential จริง หรือ GitHub write
- ข้อมูลเก่า 8 รายการยังคงกฎเดิม ไม่มีการสร้างตัวตนย้อนหลัง
- ไม่ commit/push/เปิด PR อัตโนมัติ ใช้ gate การส่งมอบที่บอสกำหนดไว้ก่อนหน้านี้
- เมื่อเริ่ม implementation ให้ใช้ checkout แยกจากชุดแก้ login/adapter ที่ยัง uncommitted ตรวจ branch/status และใช้ using-git-worktrees ก่อนสร้าง checkout
- เป็นการป้องกันการปลอม payload ในระบบที่เชื่อถือ host; ไม่รับรองการป้องกัน agent ที่มี administrator access ถึง secret หรือ Human session

## จุดเสี่ยงที่ต้องทดสอบ

1. JSON มี key ซ้ำใน nested record: ปฏิเสธก่อน deserialize ป้องกัน signer/verifier อ่านค่าคนละค่า (Task 1)
2. Unicode และลำดับ key ต่างกัน: สร้าง canonical bytes เหมือนกัน แต่การเปลี่ยนค่าหนึ่งตัวทำให้ signature ไม่ผ่าน (Task 2)
3. key ไม่รู้จัก/ถูกเพิกถอน/นอกช่วงเวลา: ปฏิเสธ แม้คณิตศาสตร์ของลายเซ็นถูกต้อง (Task 3)
4. signature ถูกต้องแต่เปลี่ยน card/repo/actor: signature ต้องเสีย; ถ้าผู้ลงลายเซ็นสร้าง payload ใหม่ ผลยืนยันเพียงผู้ลงลายเซ็น ไม่ใช่สิทธิ์ actor (Task 3)
5. เวอร์ชันผสม, marker ซ้ำ/ไม่ปิด, payload เกินขนาด: ปฏิเสธอย่างมี code ไม่คืน stack trace/raw payload (Task 1 และ 3)

## ลำดับงานรวมหลังจากนี้

| Checkpoint | ผลส่งมอบ | เงื่อนไขก่อนเริ่ม |
| --- | --- | --- |
| D delivery | PR/review/merge ที่อ้าง exact commit | ใช้ชุดส่งมอบ D และการอนุมัติเดิมตามแต่ละ gate |
| 1 — แผนนี้ | Contract ที่ตรวจแล้ว + pure parser/verifier | รับแผนนี้; ตรวจสถานะ ADR/D8a และรับ contract ก่อนเปิดใช้จริง |
| 2 — Actor authentication | Human session แยก, run credential แยก, role/mission/expiry/revocation | เขียนและรับ spec/plan ย่อยโดยใช้ contract จาก 1 |
| 3 — Read integration | รับ v2 ที่ตรวจตัวตนและ policy แล้วเข้า projection; replay/head/card gates | Actor contract และ ADR ที่เกี่ยวข้องยอมรับแล้ว |
| 4 — Restricted writer | preview/approve/publish/reconcile คอมเมนต์ #163 | รับแผน writer, ให้ credential จำกัดสิทธิ์ และอนุมัติข้อความ/ปลายทางจริง |

**ไม่ต้องสร้าง GitHub account ให้ AI แต่ละตัวในแผนนี้** ส่วนการตั้ง Clerk และ Human identity จริงจะระบุในแผน 2 ก่อนทำรายการกับบัญชี

## Task 0 — ตรวจข้อกำหนดและจัดทำ contract ที่ตรวจรับได้

**Files:**
- Read: `backend/app/mission/workflow_record.py`, `types.py`, `principal_registry.py`, `authorization.py`
- Read: `backend/app/core/auth.py`, `mutation_guard.py`, `backend/app/models/mc_approval.py`
- Create: `docs/workflow-attestation-v2-contract.md`
- Read outside repo: ADR-23 ใน `mhaizza21/ai-space-colony-sim` และ issue #165 พร้อมหลักฐาน acceptance

- [x] ตรวจ ADR-23 revision 16/D8a จาก main และ issue #165 เทียบกับ implementation repository บันทึก link, exact SHA, สถานะ Proposed/Accepted และหลักฐาน Human จริง ห้าม infer Accepted จาก issue closed เพียงอย่างเดียว
- [x] จัดทำตารางความแตกต่างระหว่าง authority จาก v1 GitHub login กับตัวตน v2 ที่ broker รับรอง รวมรายการ ADR clauses ที่ต้องแก้ ไม่เผยแพร่หรือแก้ ADR ของ repo เกมในขั้นนี้
- [x] เขียน contract ตามข้อเสนอใน Task 1–3 พร้อมระบุว่า signature-valid ไม่เท่ากับ actor-authorized และ replay detection แบบข้าม comments เป็นงาน checkpoint 3
- [x] ตรวจ contract ว่าไม่เพิ่มสิทธิ์จากการ parse, ไม่ย้าย task authority เข้าฐานข้อมูล และไม่แอบเปลี่ยน Human approval เป็น AI approval
- [ ] ส่ง contract/ADR delta ให้ architecture review และบอสรับก่อน enable v2 ในระบบจริง หากยังไม่รับ งาน prototype verification อยู่ใน checkout แยกและไม่ถูก import จาก runtime

## Task 1 — Typed envelope และ strict parser

**Files:**
- Create: `backend/app/mission/workflow_attestation_types.py`
- Create: `backend/app/mission/workflow_attestation.py`
- Test: `backend/tests/mission/test_workflow_attestation.py`
- Read/reuse: `workflow_record.py` — `find_duplicate_object_key`, `parse_workflow_record_payload`

**รูปแบบที่เสนอ:** หนึ่ง comment มี marker `<!-- ai-workflow-record:v2 ... -->` เพียงหนึ่งอัน ไม่มี v1 marker ผสม ทั้ง comment จำกัด UTF-8 16,384 bytes

Envelope มี keys เท่านั้น: `payload`, `key_id`, `signature` โดย signature เป็น standard Base64 แบบ canonical ที่ decode ได้ 64 bytes; key_id เป็น ASCII `[A-Za-z0-9_-]{1,64}`

Payload มี keys เท่านั้น:

| Field | Type / ข้อกำหนด |
| --- | --- |
| version | literal `2`, ไม่รับ bool |
| event_id / operation_id / actor_id / run_id | UUID string แบบ lowercase canonical; run_id เป็น UUID หรือ null สำหรับ Human |
| actor_class | worker / reviewer / human |
| repo_id | positive integer ไม่รับ bool; stable GitHub repository ID |
| issued_at | UTC string `YYYY-MM-DDTHH:MM:SSZ` ที่เป็นวันที่จริง |
| record | object ที่มี 8 fields และผ่าน per-type v1 payload validation เดิม |

`actor_class` เป็นคำรับรองจาก signer ยังไม่ให้สิทธิ์หรือผูกกับ role ของระบบใน checkpoint นี้ Worker/Reviewer ต้องมี run_id; Human ต้องเป็น null ไม่มี token, authentication subject หรือ private key อยู่ใน envelope

**Interfaces:**
- Produces: frozen Pydantic `WorkflowEventPayload`, `SignedWorkflowEnvelope` (`extra='forbid'`, strict validation); record ใช้ `dict[str, str | int | None]` ที่ validator ส่งเข้า v1 parser เดิม ไม่รับ bool เป็น integer
- Produces: `parse_signed_workflow_comment(comment: str) -> SignedWorkflowEnvelope` ใน workflow_attestation.py
- Failure: `AttestationError(code: str)` คืน code คงที่ เช่น `invalid_marker`, `duplicate_key`, `invalid_schema`, `payload_too_large`; ไม่เก็บ raw comment ใน error

- [x] เขียน tests ที่ตั้งชื่อและ assertions ชัดเจน: valid eight-field start_task parse ผ่าน; prose mention ปฏิเสธ; duplicate nested card ปฏิเสธ `duplicate_key`; bool repo_id/version ปฏิเสธ; UUID/time ผิดและ extra field ปฏิเสธ; malformed/duplicate/unclosed/mixed marker ปฏิเสธ; 16,385 UTF-8 bytes ปฏิเสธ `payload_too_large`
- [x] ทดสอบ JSON nesting ที่ทำให้ parser เกิด RecursionError ให้คืน `invalid_schema` โดยไม่มี raw exception; payload ที่ผ่านต้องไม่มี arrays หรือ nested object นอก envelope/payload/record ที่กำหนด
- [x] รัน `uv run pytest tests/mission/test_workflow_attestation.py -q` จาก backend ยืนยัน RED ที่เกิดจาก parser ยังไม่มี ไม่ใช่ fixture ผิด
- [x] Implement types/parser ตาม interface ใช้ helper ตรวจ duplicate key ก่อน json.loads และใช้ parser ของ record เดิม ไม่คัดลอก per-type business rules
- [x] รัน tests ให้ GREEN แล้วรัน `uv run pytest tests/mission/test_workflow_and_auth.py -q` ยืนยัน v1 ไม่ regress
- [x] ตรวจ diff/format/types และเตรียม scoped commit ให้ตรวจตาม gate เดิม โดยยังไม่ commit หากไม่ได้รับอนุญาต

ตัวอย่าง assertion ที่ต้องเขียนก่อน production code:

```python
def test_prose_is_not_a_signed_record():
    with pytest.raises(AttestationError) as exc:
        parse_signed_workflow_comment("อ่านรูปแบบ ai-workflow-record:v2 ในคู่มือ")
    assert exc.value.code == "invalid_marker"
```

## Task 2 — Canonical payload bytes

**Files:**
- Modify: `backend/app/mission/workflow_attestation.py`
- Test: `backend/tests/mission/test_workflow_attestation.py`

**Interfaces:**
- Consumes: `WorkflowEventPayload` จาก Task 1
- Produces: `canonical_payload_bytes(payload: WorkflowEventPayload) -> bytes`

ข้อเสนอ serialization: validated payload เท่านั้น, model_dump(mode='json') ต้องคงทุก field รวม null; `json.dumps(sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('utf-8')` ไม่มี Unicode normalization และไม่มี floating-point field เป็น profile ของ contract นี้ ไม่อ้างว่าเป็น RFC 8785

- [x] เขียน test fixture literal ของ review_result: worker=`chatgpt-reviewer`, role=`qa-reviewer`, artifact=`path:self#docs/ทดสอบ.md`, head=`aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`, result=`approved`, supersedes=null และ card=163 พร้อม metadata ที่ถูกต้องตาม Task 1; parser เดิมรองรับ path นี้แล้ว
- [x] เขียน assertions ว่า bytes ตรง golden fixture ที่ตรวจด้วยมือ, dictionary key order/JSON whitespace ไม่เปลี่ยน bytes, null ไม่หาย และการเปลี่ยน card/actor_id/issued_at เปลี่ยน bytes
- [x] รัน tests ให้เห็น RED ก่อน implement canonical_payload_bytes
- [x] Implement function ตาม profile เดียวและบันทึก golden bytes ใน contract เป็น interoperability vector
- [x] รัน tests GREEN และตรวจให้ไม่มี signature/algorithm header/record field ที่ไม่ได้อยู่ใน signed bytes นอกจาก key_id ซึ่งถูกเลือกผ่าน trusted registry และ signature เอง

ตัวอย่าง assertion โดย fixture สองตัวมีข้อมูลเท่ากันแต่เปลี่ยนลำดับ JSON keys:

```python
def test_key_order_does_not_change_signing_bytes(payload_a, payload_b):
    assert canonical_payload_bytes(payload_a) == canonical_payload_bytes(payload_b)
```

สร้าง fixtures payload_a/payload_b ด้วย JSON literal แยกกันใน test file ไม่สร้าง expected bytes โดยเรียก function ที่กำลังทดสอบ Golden fixture ต้องเป็น bytes literal อีกชุดที่ตรวจด้วยมือ

## Task 3 — Ed25519 verification และ trusted key lifecycle

**Files:**
- Create: `backend/app/mission/workflow_attestation_keys.py`
- Modify: `backend/app/mission/workflow_attestation.py`
- Test: `backend/tests/mission/test_workflow_attestation_keys.py`
- Test: `backend/tests/mission/test_workflow_attestation.py`

**Interfaces:**
- Produces: frozen dataclass `TrustedSigningKey(key_id: str, public_key: bytes, valid_from: datetime, valid_until: datetime, revoked: bool)` — timestamps aware UTC; public key 32 bytes
- Produces: `TrustedKeyRegistry(keys: Mapping[str, TrustedSigningKey])` ที่ตรวจ key ID ตรงกับ entry/เวลา/รูปแบบ key และไม่รับ public key bytes เดียวกันภายใต้สอง ID ตอนสร้าง ใช้ test สำหรับ alias ที่พยายามข้ามการ revoke ด้วย
- Produces: `verify_signed_workflow_event(envelope: SignedWorkflowEnvelope, registry: TrustedKeyRegistry) -> SignatureVerifiedEvent`
- `SignatureVerifiedEvent` มี `payload: WorkflowEventPayload`, `key_id: str` เท่านั้น ไม่มี `can_decide`, `authorized`, role ที่เพิ่มสิทธิ์ หรือ principal ที่ backend ควรเชื่อโดยอัตโนมัติ

การตรวจเวลาใช้ issued_at ที่ลงลายเซ็น: valid_from <= issued_at < valid_until; revoked key ปฏิเสธทุก event รวมเก่าเพื่อ fail closed เก็บ key เก่าที่ไม่ revoked สำหรับ rebuild จน policy อนุญาต retire ไม่มีการเชื่อ key ที่แนบมากับ comment และไม่มีเลือก algorithm จาก input

- [x] สร้าง test key แบบ deterministic ใน test เท่านั้นด้วย Ed25519 seed 32 bytes ที่ระบุว่าไม่มีค่าจริงในการใช้งาน
- [x] เขียน assertions: signature ถูกต้องคืน payload เดิม; unknown key -> `unknown_key`; revoked -> `revoked_key`; issued_at นอกช่วงรวม boundary -> `key_outside_validity`; เปลี่ยน card/repo/actor หรือ signature byte -> `invalid_signature`; Base64 ไม่ canonical -> `invalid_schema`
- [x] เขียน test ว่า event signed โดย trusted key ที่อ้าง actor_class=human มีผลแค่ SignatureVerifiedEvent และไม่เรียก approval_service หรือสร้าง principal — ตรวจผล/side effects ของ library ไม่ตรวจข้อความ source
- [x] รัน tests RED ก่อน implement แล้ว implement ผ่าน `cryptography.hazmat.primitives.asymmetric.ed25519.Ed25519PublicKey`
- [x] รัน tests GREEN และให้ reviewer ตรวจว่าไม่มีการรับ private key ใน production parser ไม่มี credentials ใน errors และไม่มี runtime import/enabling โดยบังเอิญ

ตัวอย่าง assertion โดย signed_event มีลายเซ็นถูกต้องและ empty_registry ไม่มี trusted key:

```python
def test_unknown_key_fails_closed(signed_event, empty_registry):
    with pytest.raises(AttestationError) as exc:
        verify_signed_workflow_event(signed_event, empty_registry)
    assert exc.value.code == "unknown_key"
```

## Task 4 — Verification และส่งมอบ checkpoint

**Files:**
- Create: `docs/superpowers/plans/2026-09-26-workflow-attestation-checkpoint-1-validation.md`
- Update: `docs/workflow-attestation-v2-contract.md` ให้ตรงกับโค้ดที่ตรวจแล้ว

- [x] จาก backend รัน `uv run pytest` ทั้ง suite หลัง targeted checks ผ่าน รายงาน passed/skipped/xfail และทุก failure ตามจริง
- [x] รัน `uv run black --check app/mission/workflow_attestation*.py tests/mission/test_workflow_attestation*.py`, `uv run isort --check-only` ไฟล์เดียวกัน, `uv run flake8` ไฟล์เดียวกัน และ `uv run mypy` modules ใหม่
- [x] รัน v1/guard security regression: `uv run pytest tests/mission/test_workflow_and_auth.py tests/mission/test_github_client_and_guard.py tests/mission/test_mutation_guard_approvals.py -q`
- [x] ยืนยัน `git diff --check`, ไม่มี routes/migrations/generated client/dependency/auth/approval changes และไม่เคยใช้ credential จริงหรือส่ง GitHub write ระหว่างทดสอบ
- [x] รายงาน exact commit/working tree, contract vectors, ผลตรวจ และ scope ที่ยังไม่รองรับ เช่น cross-comment replay, actor authorization, head/card binding, provisioning และ writer
- [ ] Independent review และ Human acceptance ของ checkpoint นี้ก่อนเริ่มแผน 2; commit/push/PR ตามการอนุมัติแยกของบอส

## Self-review ของแผน

ครอบคลุม pure parser, canonicalization, signature verification และ key lifecycle ที่ต้องใช้ก่อน authentication; ข้อกำหนด spec ที่เกี่ยวกับ actor rights, replay, projection rebuild และ writer ถูกแยกไป checkpoint 2–4 ชัดเจน ไม่มีการอ้างว่า checkpoint 1 ให้สิทธิ์ actor หรือพิสูจน์ workflow ครบวงจร

## เลือกวิธี execution

แนะนำ **Native** สำหรับ checkpoint 1: ผม implement ต่อเนื่องใน task นี้ แล้วให้ผู้ตรวจอีกคนตรวจทั้งชุด เพราะสาม modules ผูก interface กันและ scope เล็กกว่า authentication/writer บอสสามารถเลือก **Subagent-driven** ให้แยกผู้ทำและผู้ตรวจแต่ละ task ได้หากต้องการ gate ราย task

ให้บอสตรวจแผนและเลือกวิธี execution ก่อนเริ่ม implementation; การยอมรับแนวทาง broker ก่อนหน้านี้ยังไม่ใช่การรับรายละเอียด contract ในแผนนี้

## Execution record

Native execution; isolated worktree `codex/workflow-attestation-c1`.
See [validation evidence](2026-09-26-workflow-attestation-checkpoint-1-validation.md).
Deviation: immutable Mapping replaces mutable record dict; decoded JSON duplicate
checking uses a local object_pairs_hook because the v1 lexical helper misses escapes.
Commit/push/PR gates remain closed. Architecture/Human acceptance is pending.
