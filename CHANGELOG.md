# Changelog

## Unreleased - v0.5 editorial desk candidate

- Opt-in loopback single-submit editorial desk; title and notes, browser/server autosave, append-only draft and review history, title-bound cover regeneration, source-index refresh protection.
- Immutable editorial submissions bind the exact current catalog review revision and publication manifest. Read-only ledger import binds platform receipts to their original assets and version. No automatic posting or production deployment.

## v0.4.1 rendering safety candidate

- Measure subtitle widths against the mobile canvas; group actual aligned tokens, preserve punctuation and reject long unaligned lines. Preflight old subtitle receipts before rendering.
- Measure cover title strokes and shadow bounds, keep Bilibili title/portrait within a central 4:3 crop, and constrain separate Douyin 3:4 and 4:3 covers.

## v0.4 pre-release scope

- Add a dry-run publication intent, exact approved version/account/cover binding, durable once-only send reservation, and mock transport reconciliation. Real platform acceptance and automated posting remain pending.
- Add an opt-in Bilibili short-video adapter for separately installed biliup 1.3.8, offline-tested for category/account binding, once-only send and independent cover verification. No live acceptance or anonymous playback claim.
- Add an experimental external MatrixMedia/Douyin dual-cover transport, guarded by a separately verified account, binary SHA-256, exclusive session and fresh work-ID evidence. UI selection never establishes remote cover or public playback verification.

## v0.3.0 — 2026-12-25

- Independent SQLite catalog and loopback review workbench: long recordings and clips, filtered pagination, immutable media versions, dry review decisions, per-platform receipt evidence.
- Experimental optional local ASR/VAD, explicit semantic selections, aligner and guarded pipeline with per-stage Python/CUDA runtimes; no automatic publishing or model downloads.
- Preserve native recording and clip dimensions; scale overlays and subtitle coordinates proportionally.
- Render one mobile-safe subtitle video for all platform drafts; generate covers separately. Default to rendered current clips; candidates and archived versions remain accessible, including old Standard assets.

## v0.2.0 — 2026-12-24

- Skip finite out-of-segment danmu in derivative output; keep source FLV/XML unmodified and record rejected timestamps in the timeline. Malformed timestamps remain errors.
- Add optional audio-only preprocessing after synchronized merge, before F1 overlay: noise reduction, bounded level adjustment, transient protection, and output identity/duration checks.
- Render cards on demand with a bounded cache instead of retaining images for all messages.
- Support explicit additional-room allowlists with optional per-room lower time bounds, exact source matching, and separate folders for additional sessions.
- Wait briefly for unsettled FLV/XML before failing; preserve no-resubmit rules.
- Provide a loopback-only read-only status preview, limited to the latest 100 records per list. Full review/publishing interaction remains on the roadmap.
- Add synthetic media, audio, queue, timeline and preview tests. No real upload in tests.
- Format Chinese date labels without locale-dependent Unicode strftime; verify compatibility with English Windows.
- MIT license for original project code.

## Earlier baseline

- Windows Rust-Srec session queue, synchronized merge, F1 overlay and guarded Bilibili submission.
- Optional local platform stickers and Unicode emoji rendering with fallback.
