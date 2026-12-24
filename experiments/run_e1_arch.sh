#!/bin/bash
# E1 soundness matrix for the TAS architectures (2 runs in parallel).
cd "$(dirname "$0")/.."
jobs_list() {
  for arch in tas_sp tas_cbs tas_ats; do
    regs="none"; [ $arch = tas_ats ] && regs="pf ir"
    for reg in $regs; do
      ir=""; [ $reg = ir ] && ir="--ir"
      for sync in "" "--sync"; do
        for seed in 0 1 2 3 4; do echo "--arch $arch $ir $sync --switches 8 --flows 60 --seed $seed"; done
        for seed in 0 1; do echo "--arch $arch $ir $sync --switches 20 --flows 200 --hosts 2 --chords 6 --seed $seed"; done
        for seed in 0 1 2; do echo "--arch $arch $ir $sync --topo zonal --switches 6 --flows 60 --hosts 4 --seed $seed"; done
      done
    done
  done
}
jobs_list | xargs -P 2 -I{} sh -c 'python3 experiments/e1_bound_vs_inet.py {} --run > /dev/null 2>&1 || echo "FAILED {}"'
echo done
