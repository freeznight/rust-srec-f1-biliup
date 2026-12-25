# Publication contract (v0.4 development)

This is a local, dry-run-first protocol for extending the content workbench.
It does not expose a live-send CLI or modify the v0.3 recorder/uploader. An [offline-tested Bilibili adapter](biliup-adapter.md) and [experimental MatrixMedia/Douyin boundary](matrixmedia-adapter.md) are available for explicitly authorized future integrations.
The existing workbench's local approval is never a publication authorization.

## Prepare an intent

Review the current Mobile version in the workbench, then use its version ID:

```powershell
python -X utf8 publish_contract.py --catalog "D:/Catalog/catalog.sqlite3" --media-root "D:/ClipWork" --version "<version-id>" --platform douyin --account "local-account-A" --source "Truthful source declaration"
```

The non-secret account identifier must identify an individual account in the
future adapter. Never use cookie or access-token values. The manifest is private:
it contains reviewed metadata and exact hashes of the required files. The command
prints the intent; it never logs in, makes a network call, reserves a send, or
uploads. It requires a current, approved mobile-v2 version, checks the bytes,
and rejects earlier imported receipts on the same clip/platform.

Proposed cover input roles (not verified platform capabilities):

| Platform | Required cover roles |
|---|---|
| Bilibili | cover16 |
| Douyin | cover3x4, cover4x3 |
| Kuaishou | cover_vertical |

Asset IDs and SHA-256, current version, review revision, title, caption, tags,
account, platform, visibility, and explicit source declaration are bound to the
request ID. The existing catalog stores only local approval. In an actual
integration, obtain explicit public submission authorization for that exact
request ID and confirm rights and accurate source declaration.

## Trusted adapter boundary

No live-send CLI is exposed; the optional biliup adapter has not been accepted against a real account. An integration must
implement `platform`, `account_id`, `send(intent, files)` and
`inspect(intent, known_remote_id)`. The adapter must independently verify the
signed-in account and truthful declaration, reject unsupported mandatory covers,
use only staged assets, never silently resubmit, and return synchronously. A
receipt's matching exact submitted hashes alone proves the local handoff, not
what the platform actually displays.

- `send`: return the matching request_id, platform, account_id, remote_id and
  assets mapping (role to SHA-256). The call is allowed once after the ledger
  reserves the specific clip/platform and staging rechecks exact bytes.
- `inspect`: read-only remote lookup. Return matching request_id, platform,
  account_id, remote_id, boolean creator_verified and public_verified, and
  verified_covers (list of independently checked cover roles). If the remote
  ID was unknown, the adapter must prove a unique correspondence to the intent;
  an arbitrary search result is not acceptable. Actual public visibility and
  remote cover evidence must be checked separately, not inferred from a response.

Use one dedicated publication ledger per content library, stored locally with
restricted access; never delete it or open a fresh ledger to retry. Staging uses
a caller-supplied private directory with sufficient free space for copies of the
approved assets. Keep other independent uploaders disabled for the same work:
the ledger cannot prevent an external manual upload or simultaneous different
ledgers. A failed preflight before the durable reservation does not send
anything.

| State | Meaning |
|---|---|
| sending | Reserved before invoking the uploader. Interrupted work is uncertain. |
| unknown | Transport failed or returned mismatched evidence; never auto-retry. |
| submitted_unverified | Exact local handoff/remote ID obtained; actual display unverified. |
| cover_unverified | Creator-side work identified, but at least one required cover not verified. |
| creator_verified | Creator-side work and required covers independently checked. |
| public_verified | Creator, required covers and actual public display independently checked. |

Never call send again for the same clip/platform, even after rendering a new
version. Reconciliation is read-only to the remote service and appends evidence
locally. Replacing a published asset or retrying a provably rejected submission
needs a separate explicit workflow; not implemented in this contract.

Tests use synthetic bytes and a fake transport only:
`python -X utf8 -m unittest -v test_publish_contract`.
Bilibili, Douyin, and Kuaishou real submissions and different uploader versions
need their own authorized integration and acceptance tests before claiming
support. External software is installed separately, not bundled.
