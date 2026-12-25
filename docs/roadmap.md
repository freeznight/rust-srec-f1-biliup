# Roadmap / 开发路线图

**v0.2:** stabilized recording and post-processing. The read-only monitor is a preview, not a complete content-management application.

**v0.3:** unified catalog, review workspace and optional AI clipping. [Catalog/workbench](catalog.md) and [optional local AI clipping](ai-clips.md) implemented; semantic selection remains explicit and independent multi-platform posting remains pending.

- [x] P0 Unified catalog: session → clip → render version → per-platform receipt; idempotent legacy import.
- [x] P0 Content workspace: recording/clip tabs, date/streamer/session/status/keyword filters, pagination and lazy previews; persistent review and batch selection.
- [ ] P0 Independent platform states and receipts; revisions must never overwrite original assets.
- [ ] P0 Recoverable queues; ambiguous receipts prevent automatic duplicate uploads; storage/connection failures surfaced with actionable status.
- [ ] P0 Configurable resource roots, disk capacity checks, safe archive/retention.
- [ ] P1 Per-streamer clip candidate generation, no arbitrary count cap, deduplication and manual approval.
- [ ] P1 Optional ASR/alignment, low-confidence and overlapping utterance review.
- [ ] P1 Subtitle/cover templates, 16:9 and mobile cover variants, safe-area preview, locally editable title and caption conventions.
- [ ] P1 Audio quality regressions: loudness, background noise, transient preservation.
- [ ] P1 Media QC: duration, sync, subtitles, exact cover/version, and time-boundary checks.
- [ ] P1 Stage timings, resource metrics, meaningful errors and notifications.
- [ ] P1 Publish adapters: per-platform settings and login/verification handling, legal and truthful attribution.
- [ ] P2 Incremental module boundaries, compatibility and migration.
- [ ] P2 Install docs, configuration examples, diagnostics, licenses/third-party notices and anonymized demos.
- [ ] P2 CI and synthetic regression fixtures, no real accounts or submissions.

**v0.4:** [local publication contract](publish-contract.md) (dry-run manifests, version/account/cover binding, durable once-only reservation and injected transport tests). An [offline-tested Bilibili short-video adapter](biliup-adapter.md) is included in development; an [experimental external MatrixMedia/Douyin boundary](matrixmedia-adapter.md) requires independent account and remote evidence integration. Kuaishou, real acceptance, workbench integration and verified end-to-end submission remain pending. A local experiment is not stable support: Douyin needs a user-authorized adapter and exact cover verification, Kuaishou requires verified login and successful new-version end-to-end review. Do not ship proprietary third-party software or platform assets without authorization.

Performance target for the future catalog: synthetic 1,000 sessions and 10,000 clips; paginated queries, persistent selection, no full re-render per poll. Publish measured results, not claims in advance.

[Optional AI stage preview](ai-clips.md) implements local CUDA stages and explicit semantic-review gating. Machine-specific full-session validation remains important. Next: dynamic subtitle-width checks, cover crop safe areas, and optional ASR runtime scheduling improvements.
