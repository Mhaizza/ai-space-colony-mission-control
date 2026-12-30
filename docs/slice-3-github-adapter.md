"""Slice 3 — Read-Only GitHub Adapter (Issue #148)

## Authority

- Issue: https://github.com/Mhaizza/ai-space-colony-sim/issues/148
- ADR-23 (Accepted)
- Mission Control design v0.4.0

## Server-only configuration

Configure these in ignored `.env` / `backend/.env` (never commit real secrets):

| Variable | Purpose |
| --- | --- |
| `GITHUB_PAT` | Classic PAT with **exactly** `{read:project}`. Empty disables the adapter. |
| `GITHUB_PROJECT_OWNER` / `GITHUB_PROJECT_NUMBER` | User-owned Project (default `Mhaizza` / `4`) |
| `GITHUB_SELF_OWNER` / `GITHUB_SELF_REPO` | Authoritative workflow repo |
| `GITHUB_MISSION_CONTROL_OWNER` / `GITHUB_MISSION_CONTROL_REPO` | Fork mapping for `mission-control` qualifier probes |
| `GITHUB_POLL_INTERVAL_SECONDS` | 15–300 (default 15) |
| `GITHUB_RUN_STARTUP_PROBES` | Mandatory when adapter enabled — must stay `true`. Not a bypass: setting `false` while `GITHUB_PAT` is set fails startup. Fail-closed scope + capability probes always run before any polling. |
| `MC_PRINCIPAL_REGISTRY_JSON` | Server-only principal registry JSON |
| `MUTATIONS_HARD_DISABLED` | Must remain `true` |

### Principal registry configuration (54-A schema only)

Blank configuration is valid only when the GitHub adapter is disabled. An enabled
adapter requires an explicit versioned registry, even when no principal is enrolled:

```json
{"schema_version":1,"principals":[]}
```

This empty example permits the existing read-only adapter only after the mandatory
D5 probes; it supplies no workflow authority. A disabled adapter may retain an
explicit valid registry inertly. Malformed nonempty input (including legacy
unversioned JSON) fails configuration validation even with the adapter disabled.

Each enrolled entry requires `github_login`, `github_actor_id`, `trust_class`,
and an exact `custody_attestation` object. The following is a **synthetic schema
example only**, not usable owner evidence or permission to enroll an identity:

```json
{
  "schema_version": 1,
  "principals": [
    {
      "github_login": "fixture-worker",
      "github_actor_id": 101,
      "trust_class": "worker",
      "custody_attestation": {
        "attestation_reference": "fixture-reference",
        "attested_at": "2025-01-01T00:00:00Z",
        "attested_by": "fixture-external-owner",
        "credential_epoch": "fixture-epoch",
        "credential_class": "worker",
        "isolated": true
      },
      "worker_identity": "cursor",
      "allowed_roles": ["technical-director"],
      "declarable_identities": ["cursor"]
    }
  ]
}
```

Only Workers may specify the three worker fields. Actual IDs and metadata must be
provided and independently verified by the Human owner; do not invent them or
copy a fixture. Metadata validation does **not** establish custody, historical
record admission, or effective authority. Never put keys, tokens, paths, or URLs
in those identifiers. Configuration is a validated, immutable runtime registry
snapshot; changing configuration or the transport credential requires a restart
with the existing mandatory D5 probes. 54-A alone does not authorize live
enrollment, machine-effective approvals, deployment, or PR2.

## Manual refresh

`POST /api/v1/mission/refresh` is the sole mutation-middleware allowlist exception.
It re-invokes the same outbound read-only sync path as polling and never writes to GitHub.

## Safety

- No GitHub mutations, no inbound webhooks
- Credentials never enter browser bundles, API responses, logs, projection rows, or quarantine diagnostics
- Exact `{read:project}` scope + capability probes always run before any polling (no bypass)
- Partial/failed reads never tombstone or infer deletion
- Conflicting assignments quarantine rather than selecting a winner

## Partition reconciliation and tombstoning

Records are grouped into completeness partitions keyed by
`(source_type, partition_key)` — for example one partition per project, per
repository issue/PR set, and per card's comments/reviews/checks. During a sync
the adapter records every observed source id per partition and whether that
partition's reads completed fully.

- REST collection endpoints (issue comments, PR reviews, PR inline review
  comments, commit statuses, check runs, check suites, workflow runs) are fully
  paginated. A first page is never treated as a complete partition.
- A partition is reconciled — records absent from it are tombstoned — only after
  every page and every required read for that exact partition succeeds.
- Any non-success/malformed/interrupted/rate-limited/failed read (including
  check/status/workflow reads) marks that partition partial: the sync result is
  partial and that partition is never tombstoned.
- Reconciliation is isolated per partition and source type; a previously
  tombstoned record is revived when observed again. Repeated identical syncs are
  idempotent.

## Deferred to Slice 3.5

Rich projection schema, retention/GC, audit-store maturity, index tuning,
full board/approvals/agents/PR materialization, frontend orval/UI wiring.
"""
