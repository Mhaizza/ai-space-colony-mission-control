# Workflow v2 read integration — Checkpoint 3

สถานะ: บอสอนุมัติรายละเอียดแล้ว; Native ต่อจาก Checkpoint 2, C3 implementation ปิดไว้โดย default
บอสสั่งเดินขั้นต่อไปแล้ว ยังไม่ใช่การเปิดใช้ ADR v2 หรือ provision trust จริง

## เป้าหมายและหลักฐาน

รับ signed event จาก GitHub ที่ผ่าน signature + historical actor policy +
source/context gates แล้วนำไป derive projection โดยใช้ GitHub เป็นแหล่ง workflow
ไม่สร้างสถานะงานจาก current run credential database
อ้าง [contract C1](../../workflow-attestation-v2-contract.md) และ
[actor spec C2](2026-09-26-workflow-actor-authentication-design.md)

ตรวจ source แล้ว: `sync.py::_derive_workflow_state` รับ v1 เท่านั้น,
ใช้ GitHub login registry, supersession/card/head checks และ assignment derivation
`read_service.py` parse v1 ซ้ำเพื่อแสดง summary ซึ่งไม่ใช่ actor authorization
current-head map เดิมใช้ PR number และ path head ยัง unresolvable
v2 ต้องใช้ repo-qualified heads เพื่อไม่ชน PR number คนละ repository
Partial-read reconciliation เดิมต้องคงไว้ ไม่ tombstone จากการอ่านไม่ครบ

## ขอบเขต

เพิ่ม read pipeline + tests และ adapter/read summary integration ที่ปิดไว้โดย default
ไม่มี routes/allowlist ใหม่, account/Clerk setup, provisioning จริง, writer,
live refresh/migration หรือ frontend redesign; ไม่มี change signing profile C1
ไม่สร้าง Human approval decision ใน Mission Control จากคอมเมนต์ GitHub
read output แสดงเฉพาะหลักฐานที่ผ่าน gates ไม่ใช่สิทธิ์ submit_decision
ไม่แก้ historical v1 records หรือทำให้ 8 records เก่าเชื่อถือได้ย้อนหลัง

## Historical authority: trust configuration คนละระบบกับ bearer credential

ใช้ immutable operator-supplied `WorkflowReadPolicy` ซึ่งประกอบด้วย trusted public
keys จาก C1 และ `HistoricalActorGrant` ที่อนุมัติไว้ ไม่โหลด raw/hash run token
grant ระบุ key_id, actor_id, actor_class, run_id (Human=null), mission_id,
repo_id, card allowlist, worker_slug, role_slug, command allowlist,
valid_from/valid_until UTC และ revoked flag; publisher_user_ids เป็น GitHub numeric IDs
policy มี enabled flag default false และ deterministic fingerprint ครอบคลุมทุกค่า
reject config ambiguous/duplicate grant scope, missing key, invalid IDs/times,
ไม่ทำให้ key ที่ไม่มี Human authority รับรอง Human ได้จาก actor_class ใน payload
scope matrix เหมือน C2: Worker start_task, Reviewer review_result, Human human_approval
Worker start_task supersedes ต้อง null ในรุ่นนี้ ไม่เปิด reassignment ผ่าน Worker

grant เป็น configuration รับรอง actor/run ที่ issuer มีสิทธิ์ attest ไม่ใช่ task queue
การตั้ง Human grant หมายถึงยอมรับว่า issuer ใช้ Human authentication ก่อนลงลายเซ็น
adapter ไม่เห็น Clerk session และห้ามอ้างว่า signature อย่างเดียวตรวจ Clerk แล้ว
broker signing enforcement/deployment ต้องผ่าน ADR และ writer plan ก่อนใช้งานจริง
prototype tests ใช้ fixture configuration เท่านั้น ไม่มี auto-trust จาก signed claims

Historical evaluation ใช้ signed issued_at ใน key/grant validity window ไม่ใช้ now
เพื่อตรวจ expiry ของ bearer token การ revoke key/grant ปฏิเสธทุก event ของมัน
เมื่อ policy เปลี่ยน ต้อง rebuild/revalidate derived cache ไม่ใช้ผล verified เก่า
ปฏิเสธ grant ที่ไม่มีข้อมูล, revoked หรือ issuer/actor/run/scope ไม่ตรง

## Source, timestamp และ artifact binding

Source identity = (stable GitHub repo ID, numeric comment ID); parent issue ต้อง
เป็น Project-linked authoritative issue ใน repository ที่ config ไว้
API source context ต้องมี GitHub publisher numeric ID, created_at/updated_at UTC,
repo ID, issue number, source ID และ completeness จาก trusted transport
ไม่ infer missing metadata จาก payload, login string, URL หรือ now
comment ที่ถูก edit ปฏิเสธแม้ signature ยังถูกต้อง
เวลา source_created - issued_at อยู่ในช่วง [-60, 300] seconds
(clock skew 60 seconds; publication delay ไม่เกิน 5 นาที); outside -> time mismatch
นี่เป็น freshness ของการเผยแพร่ ไม่ใช่กฎลบ historical record ที่อายุเกิน 5 นาที

payload.repo_id และ record.card ต้องตรง source/policy/grant;
grant.mission_id ต้องตรง mission scope ที่ server ให้ใน batch
artifact qualifier self/mission-control resolve ผ่าน repository config ที่อนุมัติ
PR heads index ด้วย (repo ID, PR number); ไม่ใช้ bare number map ของ v1
review_result/human_approval ต้อง head 40-char ตรง current artifact head
path: ยังปฏิเสธ unresolvable จนมี resolver ที่อนุมัติ ไม่เดา branch/head

## Replay และ separation of duties

ทำ batch สอง pass: parse/signature/source/historical scope ก่อน แล้ว group eligible
events ตาม event_id และ operation_id ภายใน mission read scope
หนึ่ง source ที่อ่านซ้ำด้วย canonical payload เดิมเป็น idempotent observation
แต่ UUID เดียวปรากฏบนคนละ comment หรือ operation เดียวมีหลาย events:
quarantine ทุกสมาชิก ไม่มี first-wins และไม่มีเลือกตาม pagination order
payload/signature ที่ไม่ผ่านห้ามยัด ID มาทำให้ event ที่ถูกต้องถูกปฏิเสธ
Raw JSON normalization, dict order หรือ whitespace ไม่เปลี่ยน replay identity

Worker assignment ที่ผ่านทุก gate ต้องระบุ actor UUID เพิ่มจาก worker slug
ถ้าต่าง actor UUID แข่งบน card เดียวกัน ปฏิเสธ derived v2 assignment แม้ slug เหมือนกัน
Reviewer ต้องต่าง UUID จาก effective implementation actor; v1 worker slug อย่างเดียว
ไม่ใช้เป็นหลักฐาน implementation actor ของ v2; missing/ambiguous actor -> deny
Human human_approval ต้องมี earlier accepted approved review ของ artifact/head เดียวกัน
และมี implementation actor ที่แยกจาก reviewer; ไม่สร้าง approval decision ใน DB
Earlier ใช้ signed issued_at และ source ordering ที่ deterministic; review issued_at
ต้องไม่หลัง Human และ source (created_at, comment ID) ต้องมาก่อน Human
cross-version supersession ไม่รับในรุ่นแรก; v2 supersedes target ต้องเป็น accepted v2
ชนิด/card/artifact/head ตรงตาม existing rules และ actor binding ของ target ตรงกัน

## Completeness, cache และ rebuild

Read batch ต้องครบ authoritative project/issues/comments และ current-head reads
ที่จำเป็นก่อน v2 event จะให้ gate ได้; ถ้า partial/rate-limited/read failed:
เก็บ raw projection เดิมตาม reconciliation เดิม แต่ v2 gate เป็น pending/unverified
ไม่ใช้ผล accepted ของ sync เก่าเป็นสิทธิ์ปัจจุบัน และไม่ tombstone จาก absence
known invalid event ถูก exclude/quarantine จาก derived state ไม่ delete raw comment cache

Sync เริ่มรอบใหม่ต้อง set workflow-v2 completeness=false ก่อน network reads
พร้อม generation UUID ใหม่ เก็บ generation, policy fingerprint และ completeness
ใน McSyncState metadata ที่ server เป็นเจ้าของ
adapter เติม derived annotation `_workflow_v2` หลังตรวจเท่านั้น;
strip remote annotation namespace ก่อน raw projection upsert และ overwrite ทุก revalidation
read summary เชื่อ annotation เฉพาะ completeness=true, matching generation/policy fingerprint,
enabled policy และ digest ของ body/source metadata ตรงปัจจุบัน; มิฉะนั้น v2 fields ไม่ถือว่า verified
อ่าน state ก่อนและหลังโหลด rows โดย refresh identity map หาก generation/completeness
เปลี่ยนระหว่างอ่าน ให้ pending ป้องกัน summary ผสมข้อมูลคนละ sync รอบ
ไม่มี raw token/auth subject/private key ใน projection/diagnostics/annotations

UUID uniqueness กำหนดบน authoritative comments ที่มีใน read scope ปัจจุบัน
rebuild ใช้ full GitHub snapshot + approved policy แล้วต้องได้ผลเดิมโดยไม่พึ่ง token DB
ไม่อ้างว่าสามารถพิสูจน์คอมเมนต์ที่ GitHub ลบจนอ่านไม่ได้ หรือตรวจ replay ข้าม
คนละ installation/read scope ที่ไม่แชร์แหล่งข้อมูลได้; writer operation idempotency
ถาวรเป็น C4 ไม่ให้ read cache กลายเป็นคิวงานหรือประวัติ authority ลับ

## Compatibility และ gates

Default policy disabled/None: v1 auth/derivation ไม่เปลี่ยน, v2 ไม่ผ่าน gate
mixed v1/v2 marker ปฏิเสธทั้ง comment ไม่ fallback v1 เพื่อ bypass v2 checks
summary ของ v2 invalid/pending ไม่แสดง actor/record fields เป็นหลักฐาน verified
ไม่เพิ่ม can_decide หรือเปลี่ยน approval policy/generated API schema โดยปริยาย
quarantine ใช้ closed reason groups และ safe diagnostic subcode
Subcodes นอกเหนือจาก AttestationError เดิมใช้ชุดปิด:
disabled_policy, untrusted_actor, revoked_actor, actor_scope_mismatch,
publication_time_mismatch, invalid_source, edited_comment, card_binding_mismatch,
unresolvable_artifact, stale_head, event_replay, operation_replay, partial_scope,
ambiguous_actor_assignment, review_context_required, self_review_forbidden,
approved_review_required และ invalid_supersession
Configuration error ใช้ ValueError ข้อความทั่วไป ไม่มี raw policy/source/credentials
ก่อนเปิดใช้จริงต้องรับ ADR/provenance policy + historical grants + deployment plan
รอบนี้รับ code/plan เท่านั้น commit/push/PR/merge และ writer ยังคง gate แยก
