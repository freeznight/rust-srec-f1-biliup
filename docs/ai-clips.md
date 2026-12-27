# Optional AI clipping pipeline (development preview)

A local, model-optional pipeline from completed recordings to **private drafts**. It is not integrated into the v0.2 uploader and has no publication commands. A selected semantic candidate is not publication approval.

## Stages and boundaries

1. `clip_queue.py --profile ... --discover-only`: inspect the recorder's read-only databases and discover closed, ready/submitted sessions belonging to explicitly configured streamer UUIDs and lower time bounds. Verify the F1 timeline receipt, create separate task directories. Empty allowlist does nothing.
2. `clip_asr.py`: configured FireRedASR2 ONNX encoder/decoder/tokens and Silero VAD; use existing processed audio only when its source receipt matches, or original synchronized audio. Source and model identity bind the resumable transcript. CUDA preflight uses available VRAM and utilization, defers if busy. Model weights and Python environments are not downloaded or installed.
3. `clip_candidates.py`: generate provisional non-overlapping windows from transcript time boundaries, speech coverage and density. No fixed quantity cap. These are candidate windows, **not semantic high-value judgments**. Review transcript context and write selection separately to `semantic_selection.json` (e.g. via a local semantic reviewer or human). No private transcript is sent to an external provider.
4. `clip_prepare.py`: Qwen3 ForcedAligner (local weights, CUDA) on explicitly selected rows. Preserve original lexical content and punctuation where verified. Zero-duration tokens are attached to valid neighbours; lexical mismatch, invalid timing or aligner errors use marked coarse segment timings only if the whole line fits. A long unaligned segment fails preparation rather than inventing word timestamps. A measured mobile-safe width is calculated using Microsoft YaHei Bold, configured font size/scale/outline and the actual canvas. Jieba word boundaries and punctuation guide grouping of actual aligned tokens; no content is dropped. The renderer rechecks legacy and current cues before creating output. `--coarse` is explicit for testing only. Write SRT and source-bound receipt.
5. `clip_render.py`: optionally use the exact F1 video whose receipt matches the original synchronized session; render a single mobile-safe subtitle video for review and keep its encoded audio unchanged from the intermediate clip; source duration, SRT hash, and output duration checked. Generate separate 16:9, 9:16, 3:4, 4:3 cover templates from original frames; all platform drafts share the same `mobile-v2` video. Legacy Standard versions remain available as historical records, not regenerated. Write manifests only after all local outputs exist. Catalog import and private review do not upload anything.

The optional queue's `--watch-seconds 120` runs in a separate process, checks for active recording and GPU admission before costly stages, and never overwrites existing tasks or repeatedly retries blocked output. If a recording begins, ASR checks at VAD/batch checkpoints and Qwen checks per segment; render checks between clips. An interrupted partial render is preserved for review, not automatically retried. Keep watcher disabled until device/room-specific testing and review. Existing production recorder untouched.

## Configuring

Copy `clip_queue_profile.example.json` to a private path and fill in your recorder DB, ledger, independent work root, allowed rooms, model paths, dependency directories, and `clip_render_profile.example.json` path. Existing Torch, sherpa-onnx CUDA, soundfile and Qwen-ASR compatible environments are expected; keep them optional. Paths to private assets, exact streamer UUID/name, title prefix, API credentials and recordings must never enter Git. A GPU is required for the Qwen stage. The queue can admit explicitly configured CPU FireRed only; Qwen remains CUDA.

```powershell
python -X utf8 clip_queue.py --profile "D:/Private/clip_queue.json" --discover-only
python -X utf8 clip_queue.py --profile "D:/Private/clip_queue.json"
```

Review `candidates.json` and the associated transcript privately. The explicit selection format is a JSON array:
```json
[{"id":"clip01","first_i":10,"last_i":20,"title":"Reviewed draft title","summary":"Reviewed summary","tags":["topic"]}]
```
The validator uses stable transcript indices; arbitrary invalid IDs or intervals are rejected. A valid selection triggers only private rendering. Avoid approving a clip containing unreviewed sensitive details. For source/weights changes create a new task rather than mixing checkpoints. A `queue_blocked.json` marker requires operator inspection; retain failed files and use a fresh task/version if recreating output.

## Verification limits

Unit tests cover source/model identity, busy GPU admission, permitted completed sessions, candidate timing and no fixed count, alignment fallbacks and exact text, subtitle positions, and a synthetic silent-video full local render with correctly sized covers and identical audio. Real GPU end-to-end integration on an idle device is required before calling the new CLI stable. Earlier isolated model tests and cached/legacy transcript evidence are not a substitute for that test.

Retrospective prefilter experiment on one privately authorized 7,805 s transcript: lowering the score threshold to 0.55 selected 108 windows covering 67% of the recording. At 0.90, 45 windows covered 32%; each of seven previously selected windows had at least 50% overlap, mean coverage 71.9%. This is a single-scene recall proxy, not semantic accuracy and not justification for automatically publishing 45 clips.

### Optional per-stage Python environments

Native ASR wheels and alignment dependencies can have different Python ABI requirements. Configure `stage_runtimes` in the private queue profile using script names (`clip_asr.py`, `clip_prepare.py`, `clip_render.py`) and optional `python`, `prepend_path`, and `pythonpath` fields. `python` is the full path to the interpreter; `prepend_path` lists existing native DLL directories; `pythonpath` lists existing Python dependency directories and replaces inherited PYTHONPATH for that stage. Other stages inherit the queue interpreter and environment. These settings apply only to child processes; no global PATH changes or installation are made. Keep machine-specific paths out of the versioned profile.

Example (use your own compatible environments):

```json
{
  "stage_runtimes": {
    "clip_asr.py": {"python": "C:/env/asr/python.exe", "prepend_path": ["C:/env/cuda/bin"]},
    "clip_prepare.py": {"python": "C:/env/align/python.exe", "pythonpath": ["D:/PythonDeps/align-extra"]}
  }
}
```

### Native dimensions

The mobile review video retains the actual synchronized/F1 resolution. The two inputs must have matching dimensions. Subtitle coordinates keep the approved relative font height and margin, with the script width matching the picture aspect ratio. Mobile cover crop coordinates use the reference 720 × 1280 layout scaled to the actual frame; cover output dimensions remain unchanged.

### Measured cover safety

The Bilibili 1280x720 template keeps its title and portrait inside the centered 4:3 crop (x=160..1120). Douyin 3:4 and 4:3 covers are laid out independently. Title layout measures actual glyph and stroke/shadow bounds, avoids splitting ASCII words or starting with closing punctuation, and refuses titles that do not fit at readable size. The default Windows font is Microsoft YaHei Bold, not bundled; use the matching font in the subtitle profile and install project requirements into each stage runtime. No actual platform crop behavior or remote cover acceptance is inferred from local geometry.
