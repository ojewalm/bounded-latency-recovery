#!/bin/sh
# Constructed transitions with deadlines at the plan bounds (rows "measured*" and
# "computed*" of the constructed-transitions table). For each case, a reference run
# (steps 50 us apart) measures the wait of Stoehrmann et al. (last departure of the
# stopped flows) and computes their formula; two more runs use these waits.
# Cases whose plan is not admissible stop at the reference run (3 in TAS+CBS).
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
mkdir -p results/e60
one() {  # arch k grate vrate
  P="$PY experiments/e10e_separation_needed.py --arch $1 --fanin 3 --k $2 --grate $3 --vrate $4 --wdroot e60 --out results/e60/sim.jsonl"
  r=$($P --eps 50e-6 --tag_arm _ref | tail -1) || return 0
  o=$(echo "$r" | $PY -c "import json,sys;print(json.loads(sys.stdin.read())['stoe_oracle_us']*1e-6)") || return 0
  f=$(echo "$r" | $PY -c "import json,sys;print(json.loads(sys.stdin.read())['stoe_formula_us']*1e-6)") || return 0
  $P --eps $o --tag_arm _stoeO > /dev/null
  $P --eps $f --tag_arm _stoeF > /dev/null
}
for a in tas_sp tas_cbs; do for k in 40 80 160; do for g in 100e6 300e6; do for v in 100e6 350e6; do
  one $a $k $g $v
done; done; done; done
# TAS+CBS cases above the plan delay bound, rerun with steps Delta or one drain wait apart
# (eps values are the Delta_us and ke_wait_us of the reference rows, in seconds).
P="$PY experiments/e10e_separation_needed.py --arch tas_cbs --fanin 3 --wdroot e60 --out results/e60/sim.jsonl"
$P --k 160 --grate 100e6 --vrate 100e6 --eps 94.2e-3 --tag_arm _delta
$P --k 40  --grate 300e6 --vrate 100e6 --eps 40.0e-3 --tag_arm _delta
$P --k 80  --grate 300e6 --vrate 100e6 --eps 77.8e-3 --tag_arm _delta
$P --k 160 --grate 300e6 --vrate 100e6 --eps 153.4e-3 --tag_arm _delta
$P --k 80  --grate 300e6 --vrate 100e6 --eps 18.118e-3 --tag_arm _drain
$P --k 160 --grate 300e6 --vrate 100e6 --eps 35.783e-3 --tag_arm _drain
