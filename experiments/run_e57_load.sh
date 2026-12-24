#!/bin/sh
# Separation time against load (analysis only), 36 runs, 6 in parallel.
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
mkdir -p results/e57
for a in tas_sp tas_cbs tas_ats; do for t in ring8 ring12 zonal; do for r in 10 25 50 100; do
  echo "$a $t $r"; done; done; done | xargs -P 6 -L 1 sh -c "$PY"' experiments/e57_load_sweep.py --arch $0 --topo $1 --rate $2 --out results/e57/e57_$0_$1_r$2.jsonl > results/e57/log_$0_$1_r$2.txt 2>&1'
