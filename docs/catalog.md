# v0.3 Content workbench preview

This is an incremental, local-only development preview, not v0.3 general availability. It does not replace the recorder, clip renderer or uploader, and a review decision is not permission to publish.

## Data model

```mermaid
erDiagram
  SESSIONS ||--o{ CLIPS : contains
  CLIPS ||--o{ VERSIONS : renders
  VERSIONS ||--o{ ASSETS : contains
  VERSIONS ||--o{ REVIEWS : local_decisions
  CLIPS ||--o{ RECEIPTS : platform_history
  VERSIONS o|--o{ RECEIPTS : exact_when_known
```

The catalog uses its own SQLite file. The Rust-Srec database and recorder ledger are opened read-only; the legacy clip JSON is read without modifying it. Missing/invalid source UUIDs are not guessed from titles. Indexing hashes each new clip asset and caches immutable file fingerprints. A new content hash creates a new version, and review revisions and receipt events are retained. Receipt linkage requires the submitted video SHA-256 and any declared cover hashes to match the indexed assets; unlinked evidence is shown explicitly. Creator-side verification is distinct from publicly playable. Historical receipt states are not live platform checks.

Reviewing never modifies a source video, manifest, or existing ledger. Approval is bound to the displayed version and revision; stale or changed assets reject approval, and batch decisions are atomic. The server returns only pages of at most 100 results, initializes 30 per page, and loads video only from a detail view. It validates local resource roots, Host/Origin and CSRF token; serving is bound to 127.0.0.1. Do not expose it to a LAN/public internet or share the private catalog.

## Run privately on Windows

Choose a new catalog database path on the desired drive (never use an existing recorder/source DB); directories must already exist. Replace all sample paths with your own. Only include resource roots you intend to browse.

```powershell
python -X utf8 content_catalog.py --db "D:/Catalog/catalog.sqlite3" --recording-ledger "D:/Recorder/sessions.sqlite3" --session-db "D:/Recorder/srec.db" --clips-root "D:/ClipWork" --media-root "D:/Recordings"
python -X utf8 workbench.py --db "D:/Catalog/catalog.sqlite3" --media-root "D:/Recordings" --clips-root "D:/ClipWork" --recording-ledger "D:/Recorder/sessions.sqlite3" --session-db "D:/Recorder/srec.db" --refresh-seconds 120 --port 7222
```

Open http://127.0.0.1:7222/ on the same computer. Choose long recordings or clips; the clip list defaults to rendered current versions. Select `未渲染候选` to review candidates, or `全部` for both. Click a clip to preview its current version and privately edit/approve/return metadata, or expand historical versions explicitly. Only selected versions are included in a batch decision. The optional background import runs separately at the provided interval (minimum 30 seconds); it caches unchanged file hashes. Page filters do not rescan the media folder. If storage disconnects, previous imported history remains; unavailable or changed files cannot be approved. Stop the preview with Ctrl+C. The existing studio_preview.py and production recorder are unaffected.

The importer supports the existing clip_YYYYMMDD / publish_YYYYMMDD manifests, standard and mobile-v2 render/version receipts. Older records without explicit session ID or file hashes remain unlinked rather than fabricating relationships. No publisher execution, no model download, no processing queue mutations in this preview.

## Verification

```powershell
python -X utf8 -m unittest -v test_content_catalog test_workbench.WorkbenchTests
python -X utf8 benchmark_catalog.py
```

Synthetic scale exercise: 1,000 sessions, 10,000 clips, 40 page/filter queries. A Windows development run measured 0.918 s ingest, 7.523 ms median, 40.446 ms P95, 49.96 ms max (SQLite query work only, not browser page rendering or video hashing); hardware and filesystem vary. The benchmark generates numeric/text fixtures only. No real account, recordings, logins or publication are needed.
