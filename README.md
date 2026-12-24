# Bounded-latency recovery of reserved TSN traffic: code and results

This artifact contains the analysis tool, the experiment scripts and the result
files behind the evaluation of the paper. The tool (`src/certnet`) computes
network-calculus delay bounds for Time-Sensitive Networking with the
time-aware shaper (TAS) combined with strict priority (`tas_sp`), the
credit-based shaper (`tas_cbs`) or the asynchronous traffic shaper
(`tas_ats`), checks a whole reconfiguration plan, computes the separation
time between its steps, and implements the fallback, the repair engine and
the step planner. The experiments run these components alone (analysis-only
runs) or export the configurations to OMNeT++/INET and compare every
simulated packet with its bound. `results/` holds the small result files
(JSON lines) from which the numbers of the paper are computed; the raw INET
output (about 25 GB) is not included.

`supplement.pdf` is the supplementary material of the paper: the full proofs
for TAS+SP and TAS+CBS (Part A) and the extension to TAS+ATS (Part B).

## Requirements

- Python 3.9 or later (tested with 3.9.6), `networkx` (tested 3.2.1) and
  `pytest` (tested 7.4.3) for the analysis and the tests.
- `numpy` (tested 2.0.2) and `matplotlib` (tested 3.9.4) for the figures and
  for `experiments/e52_*.py`.
- OMNeT++ 6.4 and INET 4.7.0, with the patch in `inet-patch/`, for every
  script that simulates (those that call `run_inet`). The analysis-only
  scripts do not need them.
- Not used by any result of the paper: `src/certnet/intent.py`, `llm.py`,
  `agent.py`, `scoped.py`, `menu.py`, `milp.py` and `experiments/e3*`,
  `e4*`, `train_parser.py`, `e24*`, `e26*`, `e28*`. They need a local LLM
  server (Ollama), scikit-learn, sentence-transformers, transformers/torch or
  PuLP, and are kept only for completeness.

## Setup

```
cd code
python3 -m venv .venv && . .venv/bin/activate
pip install networkx pytest numpy matplotlib
export PYTHONPATH=$PWD/src
```

For the simulations, build OMNeT++ 6.4, then patch and build INET 4.7.0:

```
cd /path/to/inet-4.7.0          # the INET root (contains src/ and Makefile)
patch -p0 < /path/to/code/inet-patch/creditbasedgate.patch
. /path/to/omnetpp-6.4/setenv && make makefiles && make MODE=release
export OMNETPP_ROOT=/path/to/omnetpp-6.4   INET_ROOT=/path/to/inet-4.7.0
```

The patch changes only `src/inet/queueing/gate/CreditBasedGate.{cc,h,ned}`.
It adds a parameter `rateSchedule` ("time idle spend max; ..."), which changes
the idle slope at given times while keeping the accumulated credit, and keeps
a credit above `maxCredit` left by a slope decrease. Credit growth in the
implicit guard band, as 802.1Q 8.6.8.2 specifies, uses INET's own parameter
`accumulateCreditInGuardBand = true`, which the exported configurations set.
The patch applies cleanly with `patch -p0` to a fresh INET 4.7.0 source tree.

If `OMNETPP_ROOT` and `INET_ROOT` are not set, the scripts look for
`../sim/omnetpp-6.4.0` and `../sim/inet-4.7.0` next to this folder.

## Quick check

```
python3 -m pytest tests          # 33 tests, about 45 s
python3 experiments/paper_numbers.py
```

`paper_numbers.py` reads only `results/` and prints the post-processed
numbers of both evaluation sections (ratios, counts, medians, timings), with
the file each comes from.

## Conventions

- Run every command from `code/`. Scripts write to `results/` and, for INET
  runs, keep the simulation directories under `results/<wdroot>/`.
- `--arch` is `tas_sp`, `tas_cbs` or `tas_ats`. The default output name of a
  script ends in `_<arch>` unless `--out` is given. Several scripts append to
  their output file; delete it before a rerun.
- TAS+CBS INET runs use the 802.1Q guard-band credit. Their canonical job
  list is `experiments/run_std_cbs.py`, which runs each TAS+CBS simulation
  with a `std_*` working directory (`--wdroot std_e15`, `std_e16`, ...). The
  TAS+SP and TAS+ATS runs use the same command lines with the other `--arch`
  and the default working directory; TAS+ATS adds `--regulator interleaved`
  next to the default per-flow regulators where the table says so.
- "Phases" means one run with random source offsets and one with `--sync`
  (all sources start at time 0).
- Run times are given only where a log or the result rows record them;
  "not logged" otherwise. Times marked (ts) come from file timestamps and
  include waiting for other jobs that ran in parallel.

## Paper results: TAS+SP and TAS+CBS

| Paper result | Command | Output file | Approx. run time |
|---|---|---|---|
| Worked example after Lemma 5: D = 0.65 ms, Γ = 0.49 ms, Δ = 2.29 ms; v at 222 µs alone, 293 µs with U_2, 229 µs with U_3 | `python3 experiments/ex_lemma5.py` | printed | seconds |
| Setup: 150 runs with slope changes, 8,922 departures within 0.03 ns of 802.1Q 8.6.8.2 | `sh experiments/run_e17_grid.sh` (calls `e17_slope_patch_check.py --i1 --i2 --tc`) | `results/e17_slope_check_grid.jsonl` | 5 min (ts) |
| Pessimism: largest ratio 0.43 (TAS+SP), 0.42 (TAS+CBS) over 20 runs and 1,760 flow-run pairs | `sh experiments/run_e1_arch.sh` (calls `e1_bound_vs_inet.py --arch A [--ir] [--sync] --switches 8 --flows 60 --seed 0..4`; `--switches 20 --flows 200 --hosts 2 --chords 6 --seed 0,1`; `--topo zonal --switches 6 --flows 60 --hosts 4 --seed 0..2`; `--run`); summary: `paper_numbers.py` | `results/e1_*_<arch>/e1.json` | not logged |
| Table "constructed", row 1 (50 µs, two-regime bound 4.5 / 2.9) and the text "9 of 9, 8 of 9, at most 0.41" | TAS+SP: `e10d_tfa_probe.py --arch tas_sp --fanin 3 --vpayload 1000 --k {40,80,160} --grate G --vrate V` for (G,V) in {(300e6,600e6),(200e6,700e6),(400e6,500e6)}; TAS+CBS: the `e10d` jobs of `run_std_cbs.py` ((150,300),(100,350),(200,250) Mb/s, `--wdroot std_e10d`) | `results/e10d_tfa_probe_<arch>.jsonl` | not logged |
| Row 2 (neutral step, 5.3 / 3.8 with steps 1 or 3 ms apart; Δ = 47 ms) | TAS+SP: `e10e_separation_needed.py --arch tas_sp --k 160 --grate 200e6 --vrate 700e6 --eps {50e-6,1e-3,5e-3,7e-3,10e-3,15154e-6,47e-3}`; TAS+CBS: the `e10e` jobs of `run_std_cbs.py` (`--k 80 --grate 100e6 --vrate 350e6`, eps 50 µs to 47.3 ms) | `results/e10e_separation_needed_<arch>.jsonl` | not logged |
| Row 3 (one drain wait, 7.5 / 6.4) and the drain-wait paragraph (drain 22.6 / 44.8 ms, Δ 0.61 / 1.2 s, plan bound 26 / 40 times, at most 0.12 with Δ) | `e46_drain_cascade.py --arch A --victim L2 --chains 1 --fanin 6 --k 80 --rz 0.8 --rv 0.1 --seed {0,1,2}` (arms `drain,certified`) | `results/e46_drain_cascade_<arch>.jsonl` | not logged |
| Row 4 (wait of Stöhrmann et al., 16 / 17; measured 6.9 / 13.4 ms, computed 5.8 ms; at most 0.63 / 0.42 of the plan bound) | same arguments plus `--arms stoe_oracle,stoe_formula --out results/e46_stoehrmann_<arch>.jsonl`, after the drain run (it reads the drain run's INET output) | `results/e46_stoehrmann_<arch>.jsonl` | not logged |
| Rows 5 and 6 (deadlines 10% above the plan bounds: 0.345 / 2.32 measured, 0.33 / 10.5 computed; 12 and 9 admissible cases; 7.2 and 14.4 ms; at most 0.16 with a drain wait or Δ; 6 of the other 7) | `sh experiments/run_e60_deadlines.sh` | `results/e60/sim.jsonl` | not logged |
| Fig. "spacing" and "the violation ends with steps 1.7 and 1.4 drain waits, 6% and 5% of Δ"; "a cross flow reaches 0.80 of its plan bound" | `e48_spacing_sweep.py` with the arguments of row 3 and `--arms 1,1.05,1.1,1.2,1.3,1.4,1.5,1.7,2,3,5,8,12,18,delta --seed {0,1,2}`; figure: `e48_plot.py` (writes `figures/ecrts/e48_spacing.pdf`) | `results/e48_spacing_sweep_<arch>.jsonl` | not logged |
| Finite buffers: queues limited to their backlog bounds did not overflow | `e62_finite_buffers.py` with the arguments of row 3, `--arms 1,delta --buffer {inf,cfg,plan} --seed {0,1,2}` | `results/e62_finite_buffers_<arch>.jsonl` | not logged |
| Analysis only: Δ 2.9 to 4.5 drain waits up to 60%, 27 to 29 at 80%; plan bound 1.2 to 79 times; also the 79 times of Limitations | `e56_pessimism_sweep.py` (no arguments; grid of bursts 10 to 160, rates 20 to 80%, 1 to 6 cross flows) | `results/e56_pessimism_sweep.jsonl` | 1 min (ts) |
| Class B construction: 1.3 and 12.7 times, at most 0.25 of the plan bound, at most 0.2 without the slope step or with Δ | `e53_classb_construct.py --b0 0.6 --plan {stopslope,start \| stop,start} --seed {0,1,2}` with `--k 80 --rz 0.1 --blo 0.3 --rv 0.05` and `--k 160 --rz 0.15 --blo 0.35 --rv 0.3` | `results/e53_classb_construct_tas_cbs.jsonl` | 3 to 13 s per run |
| Fail-stop construction: 1.9 and 4.0 times when restarted at detection; at most 0.15 with Δ (61, 109 ms) or a drain wait (21 ms); plan bound 3.3 and 6.5 ms, 12 and 16 times | TAS+SP: `e44_failure_construct.py --arch tas_sp --k 160 --vrate 200e6 --seed 0..4`; TAS+CBS: the `e44` jobs of `run_std_cbs.py` (`--k 80 --vrate 1e8`) | `results/e44_failure_construct_<arch>.jsonl` | not logged |
| Table "Transitions in INET", restoration (38 runs): Δ median/max 1.2/1.6 and 1.7/2.0 ms | `e15_transition_baselines.py --arch A --topo T --seed S [--sync]` for ring12 seeds 0..9, ring20 seeds 0..3, zonal seeds 0..4 (TAS+CBS: `--wdroot std_e15`) | `results/e15_baselines_<arch>.jsonl` (arm `certified`) | not logged |
| Restoration, per-packet delay / bound of U(σ): 0.43, 0.46 | `run_perpacket.py` (re-analyses the stored INET runs of the two rows above and below) | `results/e43_pp_restore_<arch>.jsonl` | not logged |
| Recovery (36 runs): Δ median 1.1 / 1.5 ms, interruption median 2.8 / 3.2 ms, 89 / 87 ms at T_inst = 50 ms, growth 1.6 to 1.8 T_inst | `e16_recovery_inet.py --arch A --switches {8: seeds 0..3, 12: seeds 0,1} --flows 60 --incidents 3 --fail --arms certified,nosep [--sync] --out results/e16_recovery_fail_<arch>.jsonl` (TAS+CBS: `--wdroot std_e16`); then `e50_tinst.py --tinst 0,10,50` (T_inst = 0 re-analyses the stored runs, 10 and 50 ms simulate anew); summary: `e50_summary.py` | `results/e16_recovery_fail_<arch>.jsonl`, `results/e50_tinst{0,10,50}_<arch>.jsonl` | not logged |
| Recovery, interruption without separation 1.5 / 1.7 ms | arm `nosep` of the e16 runs above; `paper_numbers.py` | `results/e16_recovery_fail_<arch>.jsonl` | - |
| Recovery, delay / bound of U(σ) 0.37 / 0.44 (max over T_inst 0, 10, 50) | as the recovery row | `results/e50_tinst*_<arch>.jsonl` (`pp_max_over_union_bound`) | - |
| Recovery, every shedding link: 69 / 74 links, 0.37 / 0.31 | `e16_recovery_inet.py --arch A --switches {8: seeds 0..3, 12: seeds 0,1} --flows 60 --fail --all-links --cleanup --arms certified --wdroot e54_inet --out results/e54_recovery_all_<arch>.jsonl`; the link counts: `e54_link_population.py --arch A --flows 60 --out results/e54_population_<arch>_f60.jsonl` | `results/e54_recovery_all_<arch>.jsonl`, `results/e54_population_<arch>_f60.jsonl` | 1.5 to 7 min per network; 4 to 9 min per arch |
| Fig. "interruption" (max 7.8 ms) | `e52_distributions.py` (reads the stored INET runs of the recovery rows; writes `figures/e52_interruption.pdf` and `results/e52/interruption_flows.jsonl`) | `results/e52/interruption_flows.jsonl`, `results/e52/summary.txt` | not logged |
| Emergency-ready again: median 1.5 / 2.3 ms, at most 2.2 / 2.9 ms after the last step | `e50_settle.py --arch A --flows12 60 --sizes 8,12` | `results/e50cor_settle_f12-60_sizes8-12_<arch>.jsonl` | 4 to 12 min |
| Second failure (36 runs): delay / bound 0.37 / 0.28 | `e42_second_failure_inet.py --arch A --switches {8,12} --flows 60 --seed S --incidents 3 [--sync]` (TAS+CBS: `--wdroot std_e42`) | `results/e42_second_failure_<arch>.jsonl` (field `emergency`) | not logged |
| Cost of the plan check: rejects 27 / 30 of 74 fallbacks; 321 of 491 and 303 of 395 shed by the per-configuration analysis, plus 20 and 31 (the 4 to 8% of the Introduction); plan bounds at most 2.6% above the union's | `e46_plan_check_cost.py --arch A --flows12 60 --out results/r8net/e46_plan_check_<arch>_f12-60.jsonl` | `results/r8net/e46_plan_check_<arch>_f12-60.jsonl` | not logged |
| "Flows use at most 6.5% of a link" | e54 population run above (`util_max`) | `results/e54_population_<arch>_f60.jsonl` | - |
| Computation time, 50-switch rings with 500 requested flows: admission 74 to 139 ms in median, entry/plan/check/repair at most 10 s in median | `e63_compute_time.py --arch A --switches 50 --flows 500 --seed {0,1,2}` (also `--switches 20 --flows 150`) | `results/e63_compute_<arch>.jsonl` | about 7 to 8.5 h per arch (ts) |
| Full fallback table on the same networks: 5 to 19 min (field `table_total_s`) | `e6_costs.py --arch A --switches 50 --flows 500 --chords 16 --tries 50 --seeds 0 1 2 --out results/e6_costs_s50_<arch>.json` | `results/e6_costs_s50_<arch>.json` | not logged |
| Fallback table on the 8- and 12-switch rings of the recovery runs: 3 to 14 s | `e65_table_time.py --arch A --switches 8 --seed 0..3` and `--switches 12 --seed 0,1` (60 requested flows) | `results/e65_table_time.jsonl` (appends) | 5 min for all 18 (ts) |
| Challenge benchmark: admission 92 / 52 of 152 (119 / 59 without class 7); 30 of 126 and 33 of 57 shed; 3 plan-check rejections each; Δ 2.9 to 3.3 and 6.5 to 7.2 ms; interruption 4.8 / 8.8 ms; delay / bound 0.43 / 0.34 over 32 runs per T_inst; emergency-ready 5.9 / 13.4 ms | see "Challenge benchmark" below | `results/e49_benchmark/*`, `results/e49_benchmark_cor/plan_<arch>.jsonl` | plan: 8 to 18 min per arch (rows' `total_s`) |
| Separation: 74 and 73 restoration plans, planner never failed, 13% and 12% of moving flows stopped | `e9d_plan_pessimism.py --arch tas_sp`; `e9d_plan_pessimism.py --arch tas_cbs --out results/e9d_plan_pessimism_tas_cbs_v2.jsonl` | `results/e9d_plan_pessimism_tas_sp.jsonl`, `..._tas_cbs_v2.jsonl` | 15 min (TAS+CBS) |
| Separation: Δ at most 1.6 and 2.1 ms, 2.4 and 2.6 drain waits in median | `e9e_drain_vs_delta.py --arch tas_sp`; `--arch tas_cbs --out results/e9e_drain_vs_delta_tas_cbs_v2.jsonl` | `results/e9e_drain_vs_delta_*.jsonl` | 12 min (TAS+CBS) |
| Separation against load: 2.5 to 4.6 drain waits in median with flows of up to 50 Mb/s; with flows of up to 100 Mb/s, busiest link at most 68% of the link rate, 3.3 to 57 drain waits in median and at most 0.21 s (printed per architecture, topology and rate by `paper_numbers.py`) | `sh experiments/run_e57_load.sh` (`e57_load_sweep.py --arch A --topo {ring8,ring12,zonal} --rate {10,25,50,100}`) | `results/e57/e57_<arch>_<topo>_r<rate>.jsonl` | not logged |
| Successive plans: 200 alternating plans for 10 failures, all pass, final-state bounds at most 0.9% above | `e61_alternate.py --arch A --plans 200` (defaults `--seeds 5 --edges 2`) | `results/e61_alternate_<arch>.jsonl` | about 19 to 22 h per arch (ts) |
| Repair, K = 4: 102 to 104 failures per architecture and headroom; 20 to 21% (TAS+CBS), at most 5.5% (TAS+SP) | TAS+CBS: `e12_engine.py --arch tas_cbs [--headroom 0.1] --sizes {8,12} --seeds S --tag _v2_n<size>s<S>`; TAS+SP: `e12_engine.py --arch tas_sp --sizes 8` (8-switch rows of `e12_engine_k4_tas_sp.jsonl`), `--sizes 12 --seeds 0 1 --tag _r12s01`, `--sizes 12 --seeds 2 3 --tag _r12s23`, and `--headroom 0.1`; only the greedy value (`greedy`) is used | `results/e12_engine_k4_<arch>*.jsonl` | 14 to 80 min per size and seed (TAS+CBS), most of it in the exact search |
| Limitations: Δ on lines of 4 to 16 switches, 2.5 to 7.4 ms (TAS+SP) and 5.7 to 47 ms (TAS+CBS) | `e48_delta_sensitivity.py` (defaults) | `results/e48_delta_sensitivity.jsonl` | seconds (ts) |
| Limitations: emergency-ready at most 13.4 ms; fallback-ready within 14 s; 79 times; 27 drain waits where 1.7 sufficed | rows above (e49, e65, e56, e48) | - | - |
| Abstract and Introduction: 17 times (row 4), 2.3 times (row 5), 5.3 times (row 2), 1 to 2 ms median Δ (Table), up to 1.2 s (row 3, TAS+CBS Δ), about 3 ms interruption (Table) | rows above | - | - |

### Challenge benchmark

The benchmark streams are not redistributed here. Download
`TSN_Streams.txt` from github.com/ecrtsorg/challenge2025-tsn (commit
91a3203) and place it at `results/e49_benchmark/src_untrusted/TSN_Streams.txt`.
`e49_parse.py` reads it as plain text; run the e49 scripts with `python3 -I`.

```
python3 -I experiments/e49_admit.py --arch A                 # admit_<arch>.json
python3 -I experiments/e49_admit.py --arch A --tc7 none      # admit_<arch>_tc7none.json (TAS+SP, TAS+CBS)
python3 -I experiments/e49_plan.py --arch A                  # plan_<arch>.jsonl and one plan pickle per link
python3 -I experiments/e49_inet.py --arch A --edge U-V --tinst {0,0.02} {--seed 0|--seed 1|--seed 2|--sync}
python3 -I experiments/e49_summary_v2.py                     # summary_v2.json, summary_v2.txt
```

`e49_inet.py` runs once per switch-to-switch link (8 links), per T_inst and
per phase setting (3 random seeds and `--sync`), i.e. 64 runs per
architecture. The stored `results/e49_benchmark/plan_<arch>.jsonl` come from
an earlier version of `e49_plan.py`; the emergency-ready times of the paper
come from the current version, stored in `results/e49_benchmark_cor/`
(produced with `E49_OUT=e49_benchmark_cor python3 -I experiments/e49_plan.py
--arch A`). Both give the same shed counts, plan-check rejections and Δ.

## TAS+ATS results

These results belong to the TAS+ATS extension in Part B of `supplement.pdf`;
the paper itself covers TAS+SP and TAS+CBS.

| Result | Command | Output file | Approx. run time |
|---|---|---|---|
| Single configuration: largest ratio 0.74 (TAS+ATS) | `run_e1_arch.sh` (TAS+ATS with per-flow regulators and with `--ir`; the script uses the port grouping for TAS+ATS) | `results/e1_*_tas_ats/e1.json`, `results/e1_*_irport_tas_ats/e1.json` | not logged |
| Fig. "memory" (probe on a line of six switches: 2.6 times its single-configuration bound and 1.5 times its two-regime bound; TAS+SP bound 1,512 µs) | `e10c_fanin_probe.py --arch tas_ats --switches 6 --fanin 3 --k 20 --eta {0.0,0.01} --wdroot e10c_sweep --out results/e10c_sweep_tas_ats.jsonl`, same for `--arch tas_sp --eta 0.0`; figure: `fig_e10_memory.py` (reads the INET vectors of these three runs, writes `figures/e10_memory.pdf`) | `results/e10c_sweep_<arch>.jsonl` | not logged |
| Drain-wait construction in TAS+ATS: Δ = 1.4 s, both waits suffice | `e46_drain_cascade.py --arch tas_ats` with the arguments of row 3 of the table above, then the `stoe_*` arms | `results/e46_drain_cascade_tas_ats.jsonl`, `results/e46_stoehrmann_tas_ats.jsonl` | not logged |
| Table "Transitions", restoration (76 runs): Δ median/max 4.2 / 8.3 ms; delay / bound 0.49 | `e15_transition_baselines.py --arch tas_ats` as above, with the default per-flow regulators and with `--regulator interleaved` (the script then uses the 802.1Q port grouping); `run_perpacket.py` | `results/e15_baselines_tas_ats.jsonl`, `results/e43_pp_restore_tas_ats.jsonl` | not logged |
| Recovery (72 runs): Δ median 4.6 ms, interruption median 6.9 ms (2.0 without separation), 83 ms at T_inst = 50 ms, re-admitted flows 0, delay / bound 0.46, every shedding link 0.37 (74 links), emergency-ready median 23 ms (at most 34 ms) | as above, `--arch tas_ats --arms certified,noslack,nosep`, regulators per-flow and interleaved (`--ir-grouping port` is set automatically); `e50_tinst.py`, `e50_summary.py`, `e16 --all-links`, `e50_settle.py --arch tas_ats` | `results/e16_recovery_fail_tas_ats.jsonl`, `results/e50_tinst*_tas_ats.jsonl`, `results/e54_recovery_all_tas_ats.jsonl`, `results/e50cor_settle_f12-60_sizes8-12_tas_ats.jsonl` | `e50_settle`: 4 min |
| ATS rows of the interruption figure (`figures/e52_interruption_ats.pdf`) | `e52_distributions.py` | `results/e52/interruption_flows.jsonl` | not logged |
| Second failure: delay / bound 0.39 | `e42_second_failure_inet.py --arch tas_ats` (both regulator types) | `results/e42_second_failure_tas_ats.jsonl` | not logged |
| Benchmark: 96 of 152 admitted; 27 of 133 shed; no plan-check rejection; Δ 9.2 to 14.2 ms; delay / bound 0.42; emergency-ready 59 ms | e49 commands with `--arch tas_ats` | `results/e49_benchmark/*_tas_ats*`, `results/e49_benchmark_cor/plan_tas_ats.jsonl` | plan: 5 min |
| Computation time in TAS+ATS: admission, fallback entry, plan, plan check and repair (50 switches) and full fallback tables (recovery rings) | `e63_compute_time.py --arch tas_ats ...`, `e65_table_time.py --arch tas_ats ...` as above | `results/e63_compute_tas_ats.jsonl`, `results/e65_table_time.jsonl` | 1.4 h (ts) |
| Separation, TAS+ATS: 4 to 13 ms in median up to 65% load, up to 7.8 s at 90% | `run_e57_load.sh` | `results/e57/e57_tas_ats_*.jsonl` | not logged |
| Separation, TAS+ATS at 1% per hop on 73 plans: 4.0 ms in median with Λ′, 20 ms with Λ | `e9e_drain_vs_delta.py --arch tas_ats`; `e9b_eta_sweep.py --arch tas_ats` (field `global_median_ms` at eta 0.01) | `results/e9e_drain_vs_delta_tas_ats.jsonl`, `results/e9b_eta_sweep_tas_ats.json` | not logged |
| Probe line of 4 to 16 switches, TAS+ATS with Λ: 61 ms at 1%, 14 ms at 5% per hop | `e48_delta_sensitivity.py` | `results/e48_delta_sensitivity.jsonl` | seconds |
| Rate slack: reservations 0.8% and 7.7% above the source rate in median at 0.1% and 1% per hop; plans of 171 and 23 ms | `e9c_tradeoff.py --arch tas_ats` | `results/e9c_tradeoff_tas_ats.json` | not logged |
| No-slack corollary: separation 1.1 ms in median, final-state bounds up to 1.6 times | `e21_histmax.py --arch tas_ats` (rows with headroom 0.1) | `results/e21_histmax_tas_ats.jsonl` | not logged |
| Successive plans incl. TAS+ATS (final-state bounds at most 0.9% above) | `e61_alternate.py --arch tas_ats --plans 200` | `results/e61_alternate_tas_ats.jsonl` | about 19 h (ts) |
| Repair: none in TAS+ATS over 98 to 104 failures | `e12_engine.py --arch tas_ats [--headroom 0.1]` | `results/e12_engine_k4_tas_ats.jsonl`, `..._tas_ats_h0.1.jsonl` | not logged |
| Plan-check acceptance on every shedding link (74 of 74 in TAS+ATS) | `e54_link_population.py --arch tas_ats --flows 60 --out results/e54_population_tas_ats_f60.jsonl` | `results/e54_population_tas_ats_f60.jsonl` | 4 min |

`results/e64_pessimism_<arch>.jsonl` (`e64_pessimism_probe.py`, upper limits on
two refinements of Δ and of the plan bounds) is included but no number of
the paper is taken from it.
