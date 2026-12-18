#!/bin/sh
# Re-run: sh run_pydantic_ai.sh  (from this folder)
PY=${PY:-${VENVS:-.}/c4a-rerun-1201-pydantic_ai-venv/Scripts/python.exe}
export PYDANTIC_AI_NO_BANNER=1
for s in default documented; do for f in none noop timeout drop 500; do $PY lrr_pydantic_ai.py $s $f 20 2>/dev/null; done; done
for s in default documented; do for f in timeout drop 500; do LRR_MODEL=obedient $PY lrr_pydantic_ai.py $s $f 20 2>/dev/null; done; done
