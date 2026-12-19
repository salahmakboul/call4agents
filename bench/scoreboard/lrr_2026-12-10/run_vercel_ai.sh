#!/bin/sh
# Re-run: sh run_vercel_ai.sh [setups] [faults] [runs]. Node resolves packages next to the script, so the script is
# copied into the scratch npm folder (JS=..., where `npm install ai @ai-sdk/mcp @mastra/core @mastra/mcp zod` ran).
HERE=$(cd "$(dirname "$0")" && pwd -W 2>/dev/null || pwd)
JS=${JS:-${VENVS:-.}/lrr-js-scratch}
export LRR_DIR="$HERE"
export LRR_PY=${LRR_PY:-${VENVS:-.}/c4a-rerun-1201-openai_agents-venv/Scripts/python.exe}
cp "$HERE/lrr_vercel_ai.mjs" "$JS/"
cd "$JS"
for s in ${1:-default documented}; do for f in ${2:-none noop timeout drop 500}; do node lrr_vercel_ai.mjs $s $f ${3:-20}; done; done
