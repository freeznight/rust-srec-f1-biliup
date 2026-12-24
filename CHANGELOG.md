# Changelog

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
