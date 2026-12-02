# Render (one command)

From `c4a-company/marketing/video_1dec/` on Windows (Python 3.12):

```
py -3.12 -m venv .venv && .venv\Scripts\python.exe -m pip install pillow==11.0.0 imageio-ffmpeg==0.5.1 numpy==2.1.3 && .venv\Scripts\python.exe -I src\make_video.py
```

(If `.venv` exists, only the last part is needed: `.venv\Scripts\python.exe -I src\make_video.py`.)
All packages come from PyPI; ffmpeg is the binary inside `imageio-ffmpeg`. About 6-8 minutes on this machine.

Output (in this folder): `master_6fw.mp4`, `short_6fw.mp4`, `master_5fw.mp4`, `short_5fw.mp4`, one `.srt` and one
`_poster.png` per cut. `build/` holds intermediate files: silent video, WAV, one sampled frame per second
(`build/<cut>_frames/tNNN.png`) and `render_report.json` (durations, counts, number of run records read).

Options:
- `--only master_5fw,short_5fw` render some cuts only
- `--fast` 12 fps preview, no audio, into `build/`
- `--check-only` count the run records and compare with SIGNOFF.md, render nothing
- `--runs <folder>` read another copy of the run records (used for the mutation check in REVIEW.md)

The render reads `c4a-finding/runs_2026-12-01/` and stops (exit 1, "NUMBERS DO NOT MATCH SIGNOFF.md") if any count
differs from the signed numbers (140/140, 140/140, 180/180, 30/30; 5-fw 110/110, 110/110, 150/150, 25/25), if a guarded
run did not use call4agents 0.7.3, or if a run date is not 2026-11-30.

Sources:
- `src/make_video.py` scenes, every on-screen sentence (function `words`), timing, captions, posters, encoding
- `src/data.py` counts from the run records + the signed numbers it must equal
- `src/audio.py` music and sound effects, synthesised (no samples)
- `src/contact.py` review helper (contact sheets of sampled frames)
- `src/fonts/` the brand fonts + their OFL licences (copied from `marketing/brand/fonts/`)

Encoding: H.264 (libx264, CRF 18, yuv420p), 30 fps, AAC 192 kb/s 48 kHz, loudness-normalised to -16 LUFS
(ffmpeg `loudnorm`), `+faststart`. Master 1920x1080 (16:9), short 1080x1080 (1:1).
Deterministic inputs (fixed noise seed, fixed text); re-renders give the same frames (H.264 bytes may differ by build).
