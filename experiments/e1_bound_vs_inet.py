"""E1: certified bound vs INET-measured worst-case delay, per flow.

Usage:  python e1_bound_vs_inet.py --switches 8 --flows 60 --seed 0 [--run]
Without --run only the NED/ini are generated. With --run, INET (built in
../sim) is invoked and the max packetLifeTime per sink is compared to the bound.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from certnet.inet_export import export, snap_frames  # noqa: E402
from certnet.nc_tsn import certify  # noqa: E402
from certnet.topology import K, M, default_port, random_flows, ring  # noqa: E402

SIM = ROOT.parent / "sim"
OPP = Path(os.environ.get("OMNETPP_ROOT", SIM / "omnetpp-6.4.0"))
INET = Path(os.environ.get("INET_ROOT", SIM / "inet-4.7.0"))


def build(n, n_flows, seed, be_rate, hosts=1, chords=0, topo="ring", arch="cbs_ats"):
    port = lambda: default_port(cdt=(0.0, 0.0), be=wire_be())
    if topo == "zonal":
        from certnet.topology import zonal
        net, G = zonal(zones=n, hosts_per_zone=hosts, port_factory=port)
    else:
        net, G = ring(n, hosts_per_switch=hosts, port_factory=port, chords=chords, chord_seed=seed)
    from certnet.topology import configure
    configure(net, arch)
    random_flows(net, G, n_flows, random.Random(seed), frame_range=(1000, 12000))
    snap_frames(net)
    cert = certify(net)
    if not cert.accepted:
        raise SystemExit("snapped configuration not certified; change seed")
    return net, G, cert


def wire_be():
    from certnet.inet_export import wire_bits
    return float(wire_bits(1472))


def run_inet(workdir: Path, sim_time: float):
    env = os.environ.copy()
    env["PATH"] = f"{OPP}/bin:{INET}/bin:" + env["PATH"]
    env["DYLD_LIBRARY_PATH"] = f"{OPP}/lib:{INET}/src:" + env.get("DYLD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{OPP}/lib:{INET}/src:" + env.get("LD_LIBRARY_PATH", "")
    cmd = ["opp_run", "-m", "-u", "Cmdenv", "-c", "General", "-l", str(INET / "src" / "INET"),
           "-n", f"{INET / 'src'}:{workdir}", "--cmdenv-express-mode=true",
           "--result-dir", str(workdir / "results"), "omnetpp.ini"]
    r = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True)
    (workdir / "run.log").write_text(r.stdout + "\n" + r.stderr)
    if r.returncode != 0:
        raise SystemExit(f"INET failed, see {workdir/'run.log'}:\n" + r.stderr[-2000:])
    sca = next((workdir / "results").glob("*.sca"))
    return sca


def parse_sca(sca: Path, net):
    """Map (host, app index) -> flow via ini display-name, return flow -> (max, count)."""
    ini = (sca.parent.parent / "omnetpp.ini").read_text()
    names = {(h, int(i)): n for h, i, n in re.findall(r'^\*\.(\S+?)\.app\[(\d+)\]\.display-name = "(\S+)"', ini, re.M)}
    out = {}
    for h, i, stat, v in re.findall(r'^scalar \S+?\.(\w+)\.app\[(\d+)\]\.sink packetLifeTime:(max|count) (\S+)', sca.read_text(), re.M):
        n = names.get((h, int(i)))
        if n:
            out.setdefault(n, {})[stat] = float(v)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--switches", type=int, default=8)
    ap.add_argument("--flows", type=int, default=60)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--be-rate", type=float, default=100 * M)
    ap.add_argument("--sim-time", type=float, default=1.0)
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--sync", action="store_true")
    ap.add_argument("--hosts", type=int, default=1)
    ap.add_argument("--chords", type=int, default=0)
    ap.add_argument("--topo", default="ring", choices=["ring", "zonal"])
    ap.add_argument("--ir", action="store_true", help="interleaved regulators (GroupEligibilityTimeMeter)")
    ap.add_argument("--ir-grouping", default="ijk", choices=["ijk", "port"],
                    help="ijk: one IR per input, output port and class; port: 802.1Q-2022 scheduler groups")
    ap.add_argument("--arch", default="cbs_ats", choices=["cbs_ats", "tas_sp", "tas_cbs", "tas_ats"])
    a = ap.parse_args()
    if a.arch == "tas_ats":
        # 802.1Q scheduler groups; per-flow runs (one stream per group) keep the
        # port-grouped analysis, which also bounds per-flow regulators
        a.ir_grouping = "port"
    net, G, cert = build(a.switches, a.flows, a.seed, a.be_rate, a.hosts, a.chords, a.topo, a.arch)
    if a.ir and a.ir_grouping == "port":
        net.ir_grouping = "port"
        cert = certify(net)
    wd = ROOT / "results" / (("e1_zonal" if a.topo == "zonal" else "e1") + f"_s{a.switches}_f{a.flows}_seed{a.seed}" + ("_sync" if a.sync else "")
                             + (f"_h{a.hosts}c{a.chords}" if (a.hosts, a.chords) != (1, 0) else "") + (("_irport" if a.ir_grouping == "port" else "_ir") if a.ir else "") + ("" if a.arch == "cbs_ats" else f"_{a.arch}"))
    export(net, wd, sim_time=a.sim_time, seed=a.seed, be_rate=a.be_rate, sync=a.sync,
           regulator="interleaved" if a.ir else "per-flow", ir_grouping=a.ir_grouping)
    print(f"exported {len(net.flows)} flows to {wd}")
    if a.run:
        meas = parse_sca(run_inet(wd, a.sim_time), net)
        rows = []
        for name, f in net.flows.items():
            m = meas.get(name, {})
            rows.append({"flow": name, "hops": len(f.path) - 1, "bound_us": cert.flow_bounds[name] * 1e6,
                         "max_us": m.get("max", float("nan")) * 1e6, "count": m.get("count", 0)})
        viol = [r for r in rows if r["max_us"] > r["bound_us"]]
        ratio = sorted(r["max_us"] / r["bound_us"] for r in rows if r["count"])
        summary = {"flows": len(rows), "flows_with_packets": sum(1 for r in rows if r["count"]),
                   "bound_violations": len(viol),
                   "max_over_bound_median": ratio[len(ratio) // 2] if ratio else None,
                   "max_over_bound_max": ratio[-1] if ratio else None}
        print(json.dumps(summary, indent=2))
        (wd / "e1.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
