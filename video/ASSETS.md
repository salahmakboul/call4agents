# Assets and licences

Nothing in the video was downloaded for it. Every asset is listed here.

| Asset | Where it is | Source | Licence |
|---|---|---|---|
| DM Serif Display Regular (headlines) | `src/fonts/DMSerifDisplay-Regular.ttf` (copy of `marketing/brand/fonts/`) | Google Fonts, https://github.com/google/fonts/tree/main/ofl/dmserifdisplay | SIL Open Font License 1.1 (`src/fonts/OFL_dmserifdisplay.txt`) |
| IBM Plex Mono Regular/Medium/Bold (numbers, captions, code) | `src/fonts/IBMPlexMono-*.ttf` (copy of `marketing/brand/fonts/`) | Google Fonts, https://github.com/google/fonts/tree/main/ofl/ibmplexmono | SIL Open Font License 1.1 (`src/fonts/OFL_ibmplexmono.txt`) |
| Logo mark and wordmark | drawn in code (`logo()`, `wordmark()` in `src/make_video.py`) from the geometry of `marketing/brand/logo-mark.svg` | Call4Agents brand kit (ours, 21 Nov 2026) | ours |
| Colours, layout ideas (ledger card, count grid, stamp) | `src/make_video.py` | `marketing/brand/BRAND.md`; stamp drawing adapted from `marketing/trailer/make_trailer.py` | ours |
| Icons (question mark, check, coin, lightning, resume arrow) | drawn with Pillow shapes in `icon()` | ours | ours |
| Music bed (pads, plucks, soft pulse; A minor -> C major, 92 BPM) | synthesised in `src/audio.py` (`music()`) | ours, sine waves | own work; released CC0 with the video |
| Sound effects (pop, tick, coin, kill hit, stamp, in-doubt tone, chime, whoosh) | synthesised in `src/audio.py` | ours, sine waves + seeded noise | own work; CC0 |
| Numbers | counted at render time from `c4a-finding/runs_2026-12-01/*/*.json` | our run records (1 Dec 2026 rerun, measured 30 Nov 2026) | ours |
| Voice | none (sound-off first; burned-in captions + .srt) | - | - |

Tools (not shipped in the video): Python 3.12.10 (python.org), Pillow 11.0.0, numpy 2.1.3, imageio-ffmpeg 0.5.1
(bundles an ffmpeg build; LGPL/GPL tool used to encode, not part of the content), av 13.1.0 (only for probing in the
review). All from PyPI. call4agents 0.8.0 from PyPI in a scratch venv only to check the commands shown.
