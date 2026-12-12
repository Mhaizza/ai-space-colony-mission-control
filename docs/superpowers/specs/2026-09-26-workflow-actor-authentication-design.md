# Workflow actor authentication — Checkpoint 2

สถานะ: ข้อเสนอรายละเอียดเพื่อให้บอสตรวจรับก่อน implementation
บอสให้เดินต่อจาก Checkpoint 1 แล้ว วิธี execution ยังคง Native
การเดินต่อไม่เปิด runtime v2, ไม่รับ ADR แทนบอส และไม่ให้ operational credentials

## เป้าหมายและหลักฐาน

Backend ต้องยืนยันว่า caller เป็น Human, Worker หรือ Reviewer โดยใช้
authentication ที่ตรวจแล้ว ไม่ใช้ชื่อใน request หรือ GitHub author Mhaizza
เป็นหลักฐานบุคคล ใช้ [แบบรวม](2026-09-26-single-github-account-identity-design.md)
และ [contract v2](../../workflow-attestation-v2-contract.md) จาก Checkpoint 1

ตรวจ source ที่ base `f5fb9b8232f6ce7ee2353f24e31963f61b2a371b` แล้ว:
- `core/auth.py` มี Clerk session-token verification และ local shared-token mode
- `AuthContext` มี user แต่ไม่มี actor class หรือสิทธิ์จาก verified request โดยตรง
- `principal_resolver.py` จับคู่ provider/subject กับ McPrincipal และ roles แบบอ่านอย่างเดียว
- Resolver เดิมยอมรับ local principal หาก provision ไว้ จึงใช้แทน Human gate ใหม่ตรง ๆ ไม่ได้
- Approval service เดิมเป็นอีก domain และต้องไม่เพิ่มสิทธิ์จาก run token
- Alembic head คือ `8a1f4d6e2c9b`; ยังไม่มี persistent run credentials ในฐานนี้

## ขอบเขตที่ส่งมอบ

ทำ internal authentication/authorization services, persistence schema และ tests
โดยยังไม่มี HTTP route ใหม่ ไม่มี frontend/Clerk account setup, ไม่มี live migration,
principal provisioning จริง, token จริง, signing/publishing หรือ projection integration
Token ใน tests ใช้ฐานข้อมูลชั่วคราวเท่านั้น ไม่เปิด service ใหม่กับ credentials จริง
ผลสำเร็จเป็น caller capability สำหรับ workflow broker เท่านั้น ไม่ใช่ approval decision

## Human

`resolve_workflow_human` รับ AuthContext จาก existing verified authentication
ภายใน server เท่านั้น ตรวจ AUTH_MODE=clerk และปฏิเสธ local-auth-user
แม้มี McPrincipal ที่ตั้งเป็น human อยู่ จากนั้นใช้ resolver เดิมอ่าน principal
ต้อง enabled, principal_type=human, role human-owner และ trust_level=trusted
ไม่ auto-create หรือเลื่อน trust/role จาก email, display name หรือเนื้อหา request
ผลมี actor_class=human, actor_id=principal.id, run_id=null และ auth_provider=clerk
ไม่ถือว่า session ของบอสปลอดภัยจาก AI ที่เข้าถึง session/เครื่องด้วยสิทธิ์ admin

## Worker และ Reviewer

Human ที่ผ่าน workflow gate เท่านั้นออก/เพิกถอน grant ได้ผ่าน internal service
grant ผูกกับ AI McPrincipal ที่ enabled, run UUID, mission UUID, repo ID, card,
actor class, worker slug, role และ record types ที่อนุญาต ทั้งหมด immutable หลัง issue
อ่าน principal/roles ปัจจุบันใหม่ทุกครั้ง ไม่เชื่อ role ที่เก็บไว้ก่อนถูกถอน

| Actor | worker slug | Role | Record types รุ่นแรก |
| --- | --- | --- | --- |
| Worker | codex / claude / cursor / openclaw | role ที่ principal มีจริงจาก registry เดิม ยกเว้น human-owner/qa-reviewer | start_task |
| Reviewer | chatgpt-reviewer ตาม v1 schema ที่ reuse | qa-reviewer | review_result |
| Human | human | human-owner | human_approval |

Slug chatgpt-reviewer เป็นค่า compatibility ของ record ไม่พิสูจน์ว่าเครื่องมือ
ที่รันคือ ChatGPT; actor UUID ต่างหากที่ระบุ AI principal ที่ provision โดยผู้ดูแล
handoff/kanban_update/completion ปฏิเสธในรุ่นแรกจนมี contextual policy ที่ตรวจรับ
Reviewer principal ต้องต่างจาก implementation_actor_id ที่ server ส่งจาก trusted
workflow context; หากไม่มี context นี้สำหรับ review_result ให้ปฏิเสธ ไม่รับค่าจาก client
การทำงานสองบทบาทด้วยคน/เครื่องมือเดียวกันไม่ได้พิสูจน์ความอิสระนอกระบบ

## Credential lifecycle

Opaque token รูปแบบ `mc-run-v1.<grant UUID>.<64 lowercase hex>` ใช้ secret สุ่ม
32 bytes จาก secrets; แสดง raw token เฉพาะผล issue ครั้งเดียว ไม่ log/repr/store
เก็บ SHA-256 hex ของ secret และเทียบด้วย hmac.compare_digest
ไม่มี JWT ใหม่ ไม่มี signing private key และไม่มี credential ใหม่ที่ใช้แทน local token

Default lifetime 15 นาที; รับ TTL integer 1–3600 seconds ไม่รับ bool
ใช้นาฬิกาฝั่ง server aware UTC; issued_at <= now < expires_at
expiry เท่ากับ now ปฏิเสธ ไม่มี sliding renewal; หมดอายุให้ออก grant ใหม่อย่างตั้งใจ
revocation ถาวรสำหรับ grant นั้น อ่านจาก DB ทุกครั้งและคงผลหลัง service restart
issuer ของ grant ต้องยัง enabled/trusted/human-owner ณ ตอนใช้หรือปฏิเสธ
ไม่เก็บ workflow task state ในตาราง credential

Storage ใหม่ `mc_workflow_run_grant`: id, principal_id, issued_by_principal_id,
actor_class, run_id, mission_id, repo_id, card, worker_slug, role_slug,
allowed_record_types (closed JSON list), secret_digest, issued_at, expires_at,
revoked_at, revoked_by_principal_id โดย IDs ที่อ้าง principal มี foreign keys
ตรวจ schema และ input ก่อน INSERT; database constraints ครอบคลุม digest unique,
positive repo/card และ expiry หลัง issue; immutable scope ไม่เปิด update API
DB timestamps เก็บ UTC; PostgreSQL ใช้ timezone-aware datetime และ SQLite test
roundtrip หากคืน naive ให้แปลงเป็น UTC เฉพาะค่าจาก DB ที่ service เก็บแบบ UTC แล้ว
input clock ที่เป็น naive ยังคงปฏิเสธ ไม่เดา timezone จากเครื่อง

## Command authorization

รับ validated WorkflowEventPayload พร้อม capability และ server-derived
context mission_id/repo_id/card/implementation_actor_id ที่แยกจาก request
เทียบ actor_id/class/run กับ capability และ repo/card กับทั้ง grant/context
record.worker/role/type ต้องตรง grant และ closed matrix; ไม่มี client override
Human run_id ต้อง null; AI เลือก human_approval ไม่ได้
คืน `AuthorizedWorkflowCommand` เฉพาะ scope check ผ่าน ไม่มี can_decide
และไม่เรียก approval_service, ไม่อนุมัติ, ไม่เซ็นหรือโพสต์ข้อมูล
issuer/signature association, replay, current-head และ artifact freshness เป็น Checkpoint 3
ภายหลัง writer ต้อง authenticate/authorize ใหม่ก่อนทำ side effect ใน transaction
ที่มี lock/revocation semantics ชัดเจน capability จากรอบ preview ไม่ใช้เป็นสิทธิ์ถาวร

## ข้อผิดพลาดและการตรวจรับ

Closed codes: human_session_required, principal_not_registered, principal_disabled,
principal_not_authorized, invalid_grant, invalid_credential, credential_expired,
credential_revoked, scope_mismatch, command_not_allowed, review_context_required,
self_review_forbidden ใช้ข้อความทั่วไป ไม่รวม token/hash/auth subject/raw request
invalid_credential รวม token ผิดรูปแบบ, grant ไม่มี, secret ไม่ตรง เพื่อไม่เปิดเผย lookup
DB/network exception propagate ให้ caller fail closed; ไม่เปลี่ยนเป็น capability สำเร็จ

Tests ต้องตรวจ token tampering/expiry/revocation/restart, Clerk/local distinction,
disabled principal/issuer, current role removal, repo/card/mission mismatch,
Worker impersonation, Reviewer self-review, Human claim จาก AI และไม่มี approval effects
ทำ migration/checks บน isolated test database; ห้ามรัน upgrade บน DB ที่ใช้งานอยู่
ทดสอบ PostgreSQL constraints เมื่อมี disposable database และรายงาน NOT TESTED หากไม่มี

## Gates

รับรายละเอียด spec/plan นี้ก่อนเริ่ม code โดยใช้ Native ที่เลือกแล้ว
หลัง code/tests/independent review บอสตรวจรับก่อน read integration
Clerk setup, Human/AI provisioning จริง และเริ่มใช้ run token ต้องมี deployment plan
และการอนุมัติแยก; ไม่อ้างว่า Checkpoint 2 ทำให้เว็บแยกตัวตนได้จริงทันที
commit/push/PR/merge และ GitHub writer ยังใช้ gate แยกเดิม
