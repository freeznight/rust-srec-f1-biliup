# v0.4 publication contract — first implementation slice

Goal: build a local, version-bound publication contract shared by external uploader adapters. This increment is a dry-run and testable transport boundary, not real platform support.

Approaches: extending each existing upload script repeats approval/receipt logic and is prone to diverging; rebuilding all vendors is unnecessary. Use the existing catalog review as input and a separate transactional ledger as the single send reservation, then add strictly scoped platform adapters in later increments. The old uploader and production recorder are unchanged.

- `prepare(catalog, version_id, platform, account_id, source)` requires latest approved current review, exact video and required cover roles/hashes, approved metadata; blocks any imported receipt for the clip/platform. Request ID is a deterministic digest of the exact immutable intent, including account, source and approval revision. No network/ledger mutation.
- `PublicationLedger` is a new independent SQLite DB, rejects unrelated databases; reserves at most one submission per clip/platform, persists sending before adapter invocation. Explicit `authorize_id` must match the complete freshly validated intent. Revisions/changed covers/cross-account override are rejected. Unknown outcomes persist and cannot be retried automatically.
- `submit` takes injected adapter, copies verified assets to a caller-provided private staging root, revalidates before reservation, then invokes adapter once with the exact staged paths. No built-in live adapter. A returned remote ID with matching request/account/asset evidence is only submitted_unverified, never public verified.
- `reconcile` records a separate adapter observation with matching request, account and remote ID (or a unique identified remote ID after unknown). Cover verification must include every required cover, creator-side and public evidence kept distinct; unknown cannot change to success without evidence. No retry or replace command.
- Test-first using synthetic files, two platforms with separate ledgers, malformed/stale review, altered bytes, missing cover, wrong account, repeat submission, exception/crash state and ambiguous/mismatched receipts; successful creator/public verification requires all cover roles.
- Only lightweight local tests while recording; full independent Windows CI before integrating. No real account, uploads, private media, or bundled third-party binary. The dry-run CLI prints exact manifest only; source declaration is explicit and must be truthful.

Follow-on: real adapter integration, connection/auth tests and remote cover verification, then UI integration/adaptive subtitle/cover templates. Do not call this platform support before real authorized verification.
