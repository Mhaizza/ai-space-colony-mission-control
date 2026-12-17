# Workflow attestation v2 — contract สำหรับ Checkpoint 1

สถานะ: candidate สำหรับ architecture/Human review ยังไม่เปิดใช้ใน runtime

## ขอบเขตและ authority

บอสยอมรับแนวทาง broker และเลือก Native execution แล้วในวันที่ 2026-09-26
Checkpoint นี้ implement library ตรวจรูปแบบและลายเซ็นอย่างเดียว ไม่มี route,
database write, credential จริง หรือการเผยแพร่บน GitHub

ลายเซ็นที่ถูกต้องยืนยันเพียงว่า key ที่เชื่อถือได้ลงลายเซ็น payload นี้
ไม่ได้ยืนยันว่า actor มีสิทธิ์ทำงานหรืออนุมัติ สิทธิ์ Human/Worker/Reviewer,
card binding, current head, event replay และ approval policy ต้องตรวจเพิ่มใน
checkpoint ของ authentication/read integration

| หลักฐาน | v1 ปัจจุบัน | v2 ใน Checkpoint 1 | ก่อนเปิดใช้จริง |
| --- | --- | --- | --- |
| GitHub author | บัญชี Mhaizza ร่วมกัน แยก AI ไม่ได้ | ไม่ใช้ author เป็น actor identity | ผูก authenticated principal กับ actor ที่ได้รับอนุญาต |
| Worker/Reviewer | คำประกาศใน record | signed claim ที่แก้หลังเซ็นไม่ได้ | ตรวจ issuer, actor, run และสิทธิ์บทบาท |
| Human approval | ต้องผ่านกฎ approval เดิม | actor_class=human ยังเป็นเพียงคำกล่าวอ้าง | ตรวจ Human principal/session และ approval policy |
| Workflow authority | GitHub เป็นแหล่ง workflow | library ไม่มี state หรือ task authority | ตรวจ replay/rebuild และ repo/card/head ก่อน projection |

## หลักฐาน ADR และความคลาดเคลื่อนของสถานะ

- [Issue #165](https://github.com/mhaizza21/ai-space-colony-sim/issues/165)
  มี [Human acceptance](https://github.com/mhaizza21/ai-space-colony-sim/issues/165#issuecomment-5307148991)
  สำหรับ exact head `61a60f091ca39fc01dcb5ef7d8dfee7d8947164b`
- [PR #166](https://github.com/mhaizza21/ai-space-colony-sim/pull/166)
  ยืนยัน MERGED และ merge commit `025ceb0cb7e8e16bbc07804426ce66a9fa25f791`
- บรรทัดสถานะ ADR บน main ที่ตรวจยังระบุ revision 16/D8a เป็น Proposed;
  หลักฐาน acceptance/merge มีแล้ว แต่ข้อความสถานะต้อง reconcile ใน repo เจ้าของ ADR
- D8a ครอบคลุม internal governance เท่านั้น ไม่ครอบคลุม v2 หรือ GitHub writer

ก่อน enable v2 ต้องแก้และรับข้อกำหนด ADR D4 เรื่อง machine authority,
login-to-principal provenance, rebuild/trust configuration และ exact-head gates
ก่อน writer ต้องแก้ D5/D8 เรื่อง credential/write boundary และรายการ mutation
routes อย่างชัดเจน แผนนี้ไม่แก้ ADR เหล่านั้นแทนผู้มี authority

## Marker และข้อจำกัดข้อมูล

- มี opener `<!-- ai-workflow-record:v2` และ closer `-->` หนึ่งชุดเท่านั้น
- ไม่รับ marker เวอร์ชันอื่นหรือ opener ซ้ำร่วมใน comment แม้ชุดที่สองไม่ปิด
- การพูดถึงชื่อ marker ใน prose ไม่ใช่ machine record
- จำกัดทั้ง comment รวม prose ที่ 16,384 UTF-8 bytes
- malformed JSON, key ซ้ำทุกระดับ, nesting ที่ parse ไม่ได้, Unicode ที่ encode
  UTF-8 ไม่ได้ และข้อมูลนอก schema คืน error code โดยไม่แนบ raw payload

## Envelope

Object มีเพียง `payload`, `key_id`, `signature` ทุก field จำเป็น

- `key_id`: ASCII `[A-Za-z0-9_-]{1,64}`
- `signature`: standard Base64 แบบ canonical ที่ decode ได้ 64 bytes
- algorithm: Ed25519 เท่านั้น ไม่อ่าน algorithm จาก input
- key_id เลือก public key จาก trusted registry นอก comment ไม่มี public/private
  key หรือ token ใน envelope

## Payload

Object มี fields ต่อไปนี้เท่านั้น ทุก field จำเป็น รวม field ที่เป็น null:

| Field | รูปแบบ |
| --- | --- |
| version | integer literal 2; ไม่รับ bool/float/string |
| event_id, operation_id, actor_id | UUID string แบบ canonical lowercase |
| run_id | UUID string สำหรับ worker/reviewer, null สำหรับ human |
| actor_class | worker, reviewer หรือ human |
| repo_id | positive integer; ไม่รับ bool |
| issued_at | วันที่จริง UTC `YYYY-MM-DDTHH:MM:SSZ`; ไม่มี offset/fraction |
| record | object แปด fields ตาม closed v1 payload contract |

Record ใช้ validator v1 เดิมสำหรับ field/nullability, RoleSlug, artifact และ
full head SHA ไม่มีการลดกฎ v1 ตัว record ที่ validate แล้วต้องแก้ผ่าน reference
ภายนอกไม่ได้ เพื่อไม่ให้ข้อมูลเปลี่ยนหลังตรวจลายเซ็น

actor_class เป็น claim ที่ signer รับรอง ยังไม่ผูกสิทธิ์หรือ record.type ใน
checkpoint นี้ การอ้าง human จึงไม่ทำให้ approval service ทำงาน

## Canonical bytes

ใช้ validated payload เท่านั้น เรียง JSON object keys ทุกระดับ, separators
เป็น comma/colon ไม่มี spaces, `ensure_ascii=True`, `allow_nan=False`, UTF-8
เก็บ null ทั้งหมด ไม่ทำ Unicode normalization และไม่มี floating-point field

เป็น serialization profile เฉพาะ contract นี้ ไม่อ้าง RFC 8785
payload ทั้งหมดอยู่ใน bytes ที่ลงลายเซ็น key_id/signature ไม่อยู่ใน signed bytes
แต่ trusted registry ห้าม public key เดียวมีหลาย ID เพื่อไม่ให้ใช้ alias ข้าม revoke

## Trusted registry และการตรวจลายเซ็น

TrustedSigningKey มี key_id, public_key 32 bytes, valid_from, valid_until และ
revoked; timestamps ต้อง aware UTC และ valid_from < valid_until
Mapping key ต้องตรงกับ key_id ภายใน entry และห้าม public key ซ้ำ
Registry copy/freeze mapping ตอนสร้างเพื่อป้องกันเปลี่ยน trusted keys ภายหลัง

ลำดับตรวจ: known key → ไม่ revoked → issued_at อยู่ใน
`valid_from <= issued_at < valid_until` → Ed25519.verify canonical payload
revoked key ปฏิเสธ historical event ด้วย เก็บ key เก่าที่ไม่ revoked ไว้สำหรับ
rebuild ตาม policy ก่อน retire การรับ event จากอนาคตเทียบเวลาที่สังเกตจริงเป็น
context gate ของ checkpoint 3 ไม่ใช่หลักฐานที่ library นี้อนุญาตให้ข้าม

ผลสำเร็จ SignatureVerifiedEvent มี payload และ key_id เท่านั้น ไม่มี authorized,
can_decide หรือ Human principal ไม่มี DB/network side effects

## Error codes

`invalid_marker`, `payload_too_large`, `duplicate_key`, `invalid_schema`,
`unknown_key`, `revoked_key`, `key_outside_validity`, `invalid_signature`

ข้อผิดพลาดตอนตั้ง trusted registry ใช้ ValueError ที่มีข้อความทั่วไป ไม่รับ
registry ผิดรูปแบบแล้วปล่อยให้ตรวจต่อ Error จาก comment มีเพียง code

## Compatibility และงานถัดไป

Checkpoint 2 เพิ่ม internal caller authentication แยกจาก signature verification:
Clerk-only trusted Human owner และ persisted AI run credential ที่ผูก scope
ผล `AuthorizedWorkflowCommand` ผ่าน caller/context checks ณ เวลานั้น ไม่ใช่
approval decision, signing permission หรือสิทธิ์ถาวรสำหรับ writer
ยังไม่มี HTTP route หรือ runtime consumer, ไม่มี principal/token จริง
Checkpoint 3 เพิ่ม historical event trust/issuer binding แบบปิดไว้โดย default; ห้ามนำ bearer
token ปัจจุบันไปใช้ยืนยันสิทธิ์ย้อนหลังของ event บน GitHub
ก่อน future write ต้อง authenticate/authorize ใหม่ใน side-effect transaction
และตรวจ revocation/context/policy ที่เกี่ยวข้องตามแผน writer

v1 parser, GitHub author registry, auth และ mutation allowlist ไม่เปลี่ยน
v2 read seam ถูก import ใน sync/read service แต่ policy default None ไม่มี auto-trust principal/key
การกำหนด replay rules ข้าม comments, ตัวตน issuer/actor ที่ได้รับอนุญาต,
repo/card/head binding, provenance ที่ตรวจแล้ว และ writer idempotency
ต้องตรวจรับก่อน integration แต่ละ checkpoint

## Checkpoint 3 read boundary

`WorkflowReadPolicy` เป็น immutable operator configuration ประกอบด้วย public keys,
historical actor grants, publisher numeric GitHub IDs และ enabled flag (default false).
Human grant รับรองว่า issuer มีสิทธิ์ attest Human authentication; adapter ไม่เห็น
Clerk session และไม่อ้างว่า signature เพียงอย่างเดียวเป็นหลักฐานการล็อกอิน.
Grant/key validity ตรวจ signed issued_at โดยไม่อ่าน bearer credential database;
revocation ปฏิเสธ historical event และทำให้ policy fingerprint เปลี่ยน.

Publication time ใช้ source_created-issued_at ในช่วง [-60,300] วินาทีแบบ inclusive
ไม่จำกัดอายุ historical record. Source ต้องไม่ edited และต้องผูก stable repo ID,
comment ID, authoritative linked issue, card และ publisher ID. PR head ใช้
(repo ID, PR number) และตรง full SHA; path artifact ยังไม่ให้ gate.

Replay ตรวจ full authoritative batch ปัจจุบัน: same-source canonical payload เป็น
idempotent observation; event/operation UUID ซ้ำบนคนละ source ปฏิเสธทุกสมาชิก.
ลายเซ็นไม่ถูกต้องไม่ poison UUID ของ event ที่ถูกต้อง. Worker assignment ผูก actor UUID;
Reviewer ต้องต่าง implementation actor และ Human ต้องมี earlier accepted approved review
ตรง artifact/head. Cross-version supersession ไม่รับ.

Partial reads ทำให้ v2 pending และคง raw cache ตาม partition reconciliation เดิม.
Sync เริ่มรอบใหม่ publish completeness=false กับ generation UUID ก่อน network.
Server ล้าง remote `_workflow_v2` และเขียนผลตรวจใหม่; summary ต้องตรง policy,
generation, source digest และ state ที่ refresh ก่อน/หลังอ่าน. ผลนี้เป็น read evidence
ไม่ใช่ `can_decide`, approval decision หรือสิทธิ์ GitHub write.

Terminal publication ใช้ compare-and-set ของ generation ใน transaction เดียวกับ
projection writes: sync เก่าที่ถูกแซง rollback และไม่ทับ state/annotations ของ sync ใหม่
ทั้ง success และ failure path. Replay grouping เก็บ UUID ของทุก eligible signed source
แม้ source นั้นมี conflicting observations; conflict ไม่ทำให้ copied UUID หลุดผ่าน.
Legacy assignment result ใช้ bare card number; หาก accepted v2 records ต่าง repo
ใช้ card number เดียวกัน ให้ปฏิเสธ v2 candidates บน card นั้นทั้งหมดแทนเลือก actor หนึ่งคน.
V1 collision ก็ deny v2 อย่างชัดเจน; ก่อนรองรับ collisions จริงต้องรับ result contract
ที่ผูก repo/card โดยไม่เปลี่ยน API ใน C3 รอบนี้.

Rebuild ใช้ current GitHub snapshot + approved policy เท่านั้น; ไม่มี secret token history
เป็น authority. คอมเมนต์ที่ลบไปและ replay ข้าม installations/read scopes ที่ไม่แชร์ข้อมูล
อยู่นอกหลักฐานนี้. Durable writer idempotency และการตรวจ head สดก่อน write เป็น C4.
ก่อนเปิดใช้จริงยังต้องรับ ADR trust/deployment/provisioning แยกต่างหาก.

## Interoperability vectors

Fixture สาธารณะจาก RFC 8032 สำหรับ tests เท่านั้น ห้ามใช้ใน deployment
Canonical payload (ASCII, บรรทัดเดียว ไม่มี newline):

```json
{"actor_class":"worker","actor_id":"00000000-0000-4000-8000-000000000003","event_id":"00000000-0000-4000-8000-000000000001","issued_at":"2026-09-26T10:00:00Z","operation_id":"00000000-0000-4000-8000-000000000002","record":{"artifact":null,"card":163,"head":null,"result":null,"role":"gameplay-engineer","supersedes":null,"type":"start_task","worker":"cursor"},"repo_id":1291594730,"run_id":"00000000-0000-4000-8000-000000000004","version":2}
```

Public key (hex): `d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a`

Signature (canonical Base64): `JkUS0t8Xw6aIZAkVowOyIBALFBt3A12oKevV61cutabq9Sm01ViZ9/BJDd00Tvpqoxlhk1WskBkxc/z8xNSyDw==`

key_id: `test-key`; ช่วงเวลา fixture: `[2026-09-26T10:00:00Z, 2026-09-27T10:00:00Z)`.
การเรียง keys ใหม่หรือเพิ่ม JSON whitespace ต้องได้ bytes และ signature เดิม
เปลี่ยน metadata หรือ record แม้เพียงหนึ่ง field ต้องตรวจลายเซ็นไม่ผ่าน

Unicode review_result vector (ASCII, no newline):

```json
{"actor_class":"reviewer","actor_id":"00000000-0000-4000-8000-000000000003","event_id":"00000000-0000-4000-8000-000000000001","issued_at":"2026-09-26T10:00:00Z","operation_id":"00000000-0000-4000-8000-000000000002","record":{"artifact":"path:self#docs/\u0e17\u0e14\u0e2a\u0e2d\u0e1a.md","card":163,"head":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","result":"approved","role":"qa-reviewer","supersedes":null,"type":"review_result","worker":"chatgpt-reviewer"},"repo_id":1291594730,"run_id":"00000000-0000-4000-8000-000000000004","version":2}
```
