#!/bin/sh
# Re-run: sh run_call4agents_client.sh  (from this folder). Call4Agents from the read-only checkout via PYTHONPATH.
export PYTHONPATH=${C4A:-.}
PY=${PY:-${VENVS:-.}/c4a-rerun-1201-openai_agents-venv/Scripts/python.exe}
for s in bare c4a c4a_wrong; do for f in none noop timeout drop 500; do $PY lrr_call4agents_client.py $s $f 20 2>/dev/null; done; done
