#!/bin/sh
# Re-run: sh run_all.sh [frameworks] [setups] [faults] [runs]   (from any folder; needs `npm ci` here first)
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"
for fw in ${1:-vercel mastra}; do for s in ${2:-default documented}; do for f in ${3:-none noop timeout drop 500}; do
  node lrr_js.mjs $fw $s $f ${4:-20}
done; done; done
