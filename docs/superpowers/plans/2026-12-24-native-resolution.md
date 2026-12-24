# Native resolution implementation plan

Goal: preserve source detail from merge to F1 render and standard/mobile private clips.
Architecture: one geometry helper supplies native canvas, normalized F1 overlay and cover crop rules. Explicit dimensions in output receipts and QA; no changes to queue authorization or original recordings.
Spec: docs/superpowers/specs/2026-12-24-native-resolution-design.md

- [ ] Test uniform 720p, native 1088x1920, lower-only and mixed/odd source geometries; invalid dimensions fail closed; normalized overlay and crop coordinates remain within frame. Add helper video_geometry.py.
- [ ] Test real encoded synthetic two-segment mixed-resolution output with existing audio/danmu and receipt validations in test_media.py. Update merge_native.py, render_native.py, core.py, worker.py and publish.py verification: dimensions must match chosen frame, sync/F1 and split parts; preserve legacy existing 720p output. Add helper to fixture copies.
- [ ] Extend private clip smoke fixture to native 1088x1920 with standard/mobile outputs, subtitle/audio equivalence and correct 16:9/3:4/4:3 covers. Update clip_render.py and clip_cover_mobile.py; keep ASS scale reference, use proportional crop and aspect fit. Add F1-input dimension mismatch validation.
- [ ] Run full Windows offline suite, verify actual dimensions and aspect/time/audio receipts, compare costs on small private read-only actual media if safe. Document results and push draft development branch only, no production deployment or posting.
