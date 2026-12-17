# C4 writer — แบบออกแบบเพื่อให้บอสตรวจรับ

สถานะ: proposed, planning only. C3 รับเป็น disabled code checkpoint วันที่ 2026-09-27.
วิธีทำงาน: Native ตามที่บอสเลือกไว้. เอกสารนี้ยังไม่อนุญาตเขียน GitHub หรือเปิดระบบ.

## เป้าหมายและทางเลือก

สร้าง backend broker ที่ตรวจ actor จริง ลงลายเซ็น workflow v2 และส่ง issue comment
แบบ append-only โดยมีหลักฐาน consent และ delivery ที่ตรวจย้อนหลังได้.
GitHub บัญชี Mhaizza ร่วมกันได้ แต่ actor UUID และ run grant ต้องแยกคนกับ AI จริง.

ทางเลือกที่พิจารณา:

| ทางเลือก | ผล | ข้อเสนอ |
|---|---|---|
| ให้ AI ถือ writer token แล้วโพสต์เอง | broker บังคับ identity/consent ไม่ได้ | ไม่เลือก |
| เปิด routes และ writer จริงทันที | ข้าม ADR, credential และ deployment gates | เลื่อนไป activation phase |
| C4A internal broker ปิดไว้ ใช้ fake transport | ตรวจ trust, durability และ failure semantics ได้ก่อนเปิดจริง | แนะนำ |

C4A คือขอบเขต implementation ตามแผนนี้. C4B เป็นการเปิดใช้งานภายหลังและต้องมีแผนใหม่.
การใช้งานจริงครั้งแรกยังจำกัด **หนึ่ง comment ที่บอสอนุมัติบน
`mhaizza21/ai-space-colony-sim#163`** ตามแบบเดิม ไม่ใช่เปิด writer ทั่ว repo.
ต้องตรวจ stable numeric repository ID จริงก่อนเปิด; ห้ามนำ fixture ID มาใช้เป็นค่าจริง.

## ขอบเขต

- เพิ่ม internal service, signer interface, durable publication ledger, isolated REST publisher และ tests.
- C4A ไม่เพิ่ม HTTP route, queue worker, runtime wiring, env secrets หรือ enabled configuration.
- ไม่เปลี่ยน mutation allowlist, ADR, approval decision routes, read-only GitHub client หรือ frontend API.
- ไม่ทำ GitHub write, migration บนฐานข้อมูลจริง, provisioning, commit/push/PR/merge.
- ไม่มี edit/delete comment, close issue, Project mutation, push หรือ merge.
- Ledger เก็บสถานะ delivery เท่านั้น; GitHub และ C3 reader ยังเป็นแหล่ง workflow truth.

## ข้อมูลและ trust boundary

`WriterTarget(mission_id: UUID, repo_id: int, card: int)` ต้องอยู่ทุก operation, preview,
consent, context และ receipt. Repo name มาจาก server policy แล้วตรวจ ID จาก read metadata.
ห้ามใช้ `effective_assignments` ที่อ้าง card number อย่างเดียวเป็น writer authority.
Context provider ต้องอ่าน comments/PR heads ที่ครบและใช้ C3 validation กับ repo-qualified candidates;
ข้อมูล partial, mixed-version ambiguity, replay หรือ C3 collision ที่ยังแก้ไม่ได้ต้องปฏิเสธ.

Caller ส่งเฉพาะ record fields, target และ idempotency key. Server สร้าง event/operation UUID,
actor/run identity, issued_at และ key_id เอง. AI ใช้ C2 run credential; Human ใช้ Clerk owner
ที่ลงทะเบียนไว้. ตรวจ C2 authorization และสิทธิ์ของ Human ต่อ mission/target อีกชั้น.
Reviewer ต้องต่างจาก implementation actor; human_approval ต้องมี review ที่ผ่านบน artifact/head เดียวกัน.
ก่อน dispatch ตรวจ actor, issuer, grant, revocation, role, policy/key validity และ latest qualified head ใหม่.
จัดลำดับ DB locks ของ grant/principal ให้คงที่; ไม่มี DB transaction ค้างระหว่าง network call.
การ commit dispatch authorization เป็นจุดตัดสิทธิ์ของ attempt นั้น; revocation หลังจุดนี้
ไม่สามารถรับประกันยกเลิกคำขอ GitHub ที่กำลังส่งได้. บันทึกข้อจำกัดนี้ให้ชัด.

## Preview และ Human consent

Signer รับ canonical payload ตาม C1 และ private-key provider ที่ injected ฝั่ง server เท่านั้น.
ตรวจ public key และ historical issuer grant ให้ C3 อ่านผลได้. ไม่สร้าง operational key ใน C4A.
เก็บ frozen signed comment และ SHA-256 ของ UTF-8 body; ใช้ parser C1 ตรวจขนาดและ envelope.
Preview หมดอายุที่ `issued_at + 120 seconds`; dispatch ต้อง `now < expires_at`.
HTTP timeout 10 seconds; issued_at ห้ามเปลี่ยนหลังอนุมัติ เพราะจะเปลี่ยน body ที่บอสเห็น.

บอสต้องเห็น destination เต็มและ body เต็มก่อน consent. Consent ของ Clerk Human owner
ผูก operation UUID, body digest, target, record type, actor/run, artifact/head และ expiry.
การอนุมัติให้เผยแพร่ AI record ไม่เปลี่ยน actor ให้กลายเป็น Human.
Publication consent ไม่ใช่ workflow `human_approval` และไม่ใช่ `McApprovalDecision`.
C4A ทดสอบ consent ผ่าน internal API ของ service; การออกแบบหน้า/route จริงอยู่ C4B.
Execution ต้องรับ credential ใหม่และ reauthenticate; ห้ามเก็บ bearer token เพื่อ resume.

## Durable idempotency และ state machine

Table `mc_workflow_publication`: operation UUID PK, unique event UUID,
unique `(mission_id, idempotency_key)`, semantic request digest, frozen body/digest,
target/actor/run/type/artifact/head, issued_at/expiry, consent owner/time/digest,
state/version/attempt UUID, receipt/comment ID และ bounded error code.
ไม่มี raw credential/private key. JSON receipt ไม่เก็บ Authorization headers หรือ response ทั้งก้อน.
State ใช้ CHECK constraint; version ใช้ conditional update/CAS ทุก transition.

`prepared → approved → dispatching → published | unknown | rejected | conflict`.
prepared/approved ที่หมดอายุไป `rejected` โดยไม่ POST. conflict/rejected ไม่กลับไป approved.
Same key + same semantic request คืน operation เดิมหลังตรวจ caller rights;
same key + different request ปฏิเสธ ไม่สร้าง event ใหม่หรือเขียนทับ body.
Concurrent prepare ใช้ unique constraint แล้วอ่าน winner; concurrent dispatch มี CAS winner คนเดียว.
Commit `dispatching` พร้อม attempt UUID **ก่อน** POST. แต่ละ operation มี POST attempt ได้ไม่เกินหนึ่งครั้ง.
Restart ที่พบ dispatching เปลี่ยนเป็น unknown และ reconcile แบบ read-only; ไม่มี lease takeover เพื่อ POST ซ้ำ.
Ledger ต้องเก็บ durable tombstone; restore ฐานข้อมูลเก่าต้องปิด writer จน reconcile เสร็จ.

201 ยังไม่พอ: อ่านกลับ comment ตาม ID แล้วตรวจ exact body, signature, UUIDs,
repo/card, trusted numeric publisher identity และ source-created time ตาม C3 window.
ผ่านจึง published พร้อม receipt. published แปลว่าเผยแพร่สำเร็จ ไม่ใช่ task เสร็จหรือ head ยังใหม่.
Head เปลี่ยนระหว่าง GET และ POST ได้เพราะ issue-comment API ไม่มี head precondition;
C3 ต้องปฏิเสธ stale event และ writer ห้ามแก้ข้อความหรือส่งตัวแทนเอง.

Transport timeout/reset, 5xx, malformed 201 หรือ readback ไม่ครบ → unknown.
Definite rejection ก่อนสร้าง comment เช่น documented 4xx → rejected; ไม่มี POST retry อัตโนมัติ.
Reconcile อ่าน issue comments ทุกหน้า ตรวจ signatures/IDs/target/source โดยไม่เชื่อข้อความ UUID อย่างเดียว.
หนึ่ง exact valid match → published; หลายสำเนาหรือ valid conflicting payload → conflict.
Partial read/error/page cap → unknown. ครบแล้วไม่พบก็ยัง unknown:
คำขอเดิมอาจมาถึงทีหลังหรือ comment อาจถูกลบ. ไม่มี exactly-once claim.
ใช้ `per_page=100`, cap 100 pages; ถึง cap ขณะยังมี next page ถือ partial.
นี่เข้มกว่าข้อเสนอเดิมที่อาจ retry เมื่อไม่พบ: C4A เลือกไม่ repost เพื่อไม่สร้าง duplicate.
Manual recovery หรือ retry protocol ต้องมีแบบใหม่และ Human approval แยก.

## Publisher isolation

Client ใหม่ใช้ writer credential แยกจาก read:project adapter; ไม่คลาย read-only guard เดิม.
Endpoint ที่ส่งได้มีเพียง `POST /repos/{owner}/{repo}/issues/{card}/comments` จาก server allowlist.
ยอมรับ host `api.github.com` เท่านั้นใน production policy; ปิด redirects, arbitrary URL และ automatic POST retries.
Credential สำหรับ issue-only rollout ควรจำกัด approved repository และ Issues write ตาม REST docs;
ชนิด credential และ permission จริงต้องตรวจใน provisioning gate ไม่สรุปจากชื่อ account.
Serialize dispatch ใน repo ผ่าน durable scope lock/claim; competing operations ของ repo เดียวกัน
ที่มี dispatching/unknown ต้องถูก block จน resolution เพื่อจำกัดคำขอพร้อมกันใน prototype.
Rate-limit response บันทึก bounded retry-after สำหรับ read reconciliation; ไม่ใช้เพื่อ repost.

## Acceptance และ activation gates

C4A ผ่านเมื่อ offline tests ครอบคลุม auth/consent/repo/head/idempotency/crash และไม่มี route/runtime activation;
full backend suite และ scoped static checks ผ่าน; reviewer ตรวจ whole change ตาม Native workflow.
SQLite tests ไม่ใช่หลักฐาน PostgreSQL concurrency. ต้องทดสอบ live PostgreSQL, deployment Python 3.12,
real Clerk identity, real signing trust และ GitHub credential permissions ก่อนเปิดจริง.
C4B ต้องมี ADR D4 provenance/issuer policy และ ADR D5/D8 writer/mutation boundary ที่อนุมัติ,
least-privilege provisioning, protected secret storage, explicit route/UI design และ kill switch,
repo-ID verification, backup/recovery check และ exact first-comment preview/consent.
บอสต้องอนุมัติการ provision และส่ง comment จริงอีกครั้ง. Code acceptance ไม่ข้าม gates เหล่านี้.

## แหล่งอ้างอิง

- แบบหลัก: `2026-09-26-single-github-account-identity-design.md`; C1–C3 contracts ใน worktree นี้.
- [GitHub issue comments REST](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment):
  create comment และ permission; ไม่มี documented idempotency parameter จึงไม่สมมติ server deduplication.
- [GitHub REST best practices](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api):
  serialize requests และปฏิบัติตาม rate limits.
