#!/bin/bash
# E25 adversarial search per architecture: 6 chains per arch, 2 chains in parallel.
cd "$(dirname "$0")/.."
for arch in tas_sp tas_cbs tas_ats; do
  for sc in restore rebalance; do
    for seed in 0 1; do
      echo "--arch $arch --scenario $sc --seed $seed --arm naive"
      [ $sc = rebalance ] && echo "--arch $arch --scenario $sc --seed $seed --arm oneshot"
    done
  done
done | xargs -P 2 -I{} sh -c 'python3 experiments/e25_adversarial.py {} > /dev/null 2>&1 || echo "FAILED {}"'
echo done
