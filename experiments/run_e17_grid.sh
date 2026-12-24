#!/bin/sh
# INET patch check: 30 ordered pairs of idle slopes x 5 change instants (150 runs).
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
for i1 in 100e6 200e6 300e6 500e6 750e6 900e6; do
  for i2 in 100e6 200e6 300e6 500e6 750e6 900e6; do
    [ "$i1" = "$i2" ] && continue
    for tc in 0.001 0.0010037 0.0010081 0.0010123 0.001015; do
      $PY experiments/e17_slope_patch_check.py --i1 $i1 --i2 $i2 --tc $tc --out results/e17_slope_check_grid.jsonl
    done
  done
done
