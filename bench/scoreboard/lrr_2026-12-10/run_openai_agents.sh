#!/bin/sh
# Re-run: sh run_openai_agents.sh  (from this folder)
PY=${PY:-${VENVS:-.}/c4a-rerun-1201-openai_agents-venv/Scripts/python.exe}
for s in default documented; do for f in none noop timeout drop 500; do $PY lrr_openai_agents.py $s $f 20 2>/dev/null; done; done
