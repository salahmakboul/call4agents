#!/bin/sh
# Re-run: sh run_adk.sh  (from this folder)
PY=${PY:-${VENVS:-.}/c4a-rerun-1201-google_adk-venv/Scripts/python.exe}
for f in none noop drop 500; do $PY lrr_adk.py $f 20 2>/dev/null; done
LRR_READ=3 LRR_SLEEP=5 $PY lrr_adk.py timeout 20 2>/dev/null
LRR_SLEEP=8 $PY lrr_adk.py timeout 3 2>/dev/null     # default 300 s read timeout: an 8 s delay is waited out
LRR_TIMES=0 $PY lrr_adk.py drop 5 2>/dev/null
