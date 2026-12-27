# Render safety increment
Scope: isolate on feature/v0.4.1-render-safety, based on PR12 merge. No production edits or account access.
1. Add failing synthetic tests for long/short aligned text, punctuation, unaligned long refusal, and width budget on narrow canvases. Add pixel-width grouping based only on real segment/token timings, no private dictionary or guessed timestamps.
2. Integrate preparation and render preflight, make font measurement explicit; reject mismatches rather than clip text. Preserve short coarse segments with quality flag.
3. Cover title safe area: shared measured layout, generic prefix, verify stroke bounds on 16:9, 3:4 and 4:3; keep independent platform assets.
4. Run targeted and full offline regression, independent Windows CI, review publication artifacts for private values. Do not claim stable release before actual integration checks.
5. Separate follow-up branch for v0.5 editorial autosave, revision and submission binding, using private lab as reference only. No production or account writes.
