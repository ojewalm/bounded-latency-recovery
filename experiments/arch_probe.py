"""INET egress configuration of the probe experiments per architecture.

arch: "cbs_ats" (CBS + ATS on one queue, legacy), "tas_sp", "tas_cbs",
"tas_ats". With a TAS architecture, every shaped port closes the AVB and
best-effort gates for the window at the start of each cycle (set_tas
defaults), and the scheduled-traffic gate (TC 2) is open only then."""
REG_ARCHS = ("cbs_ats", "tas_ats")
CBS_ARCHS = ("cbs_ats", "tas_cbs")


def regulated(arch: str) -> bool:
    return arch in REG_ARCHS


def num_classes(arch: str) -> int:
    return 3 if arch.startswith("tas") else 2


def egress(arch, shaped, switches, idle, tas=(200e-6, 4e-6)):
    L = []
    for s in shaped:
        L.append(f"*.{s}.hasEgressTrafficShaping = true")
        if arch.startswith("tas"):
            cyc, win = tas
            L += [f"*.{s}.eth[*].macLayer.queue.transmissionGate[{g}].initiallyOpen = false" for g in (0, 1)]
            L += [f"*.{s}.eth[*].macLayer.queue.transmissionGate[{g}].durations = [{win * 1e9:.0f}ns, {(cyc - win) * 1e9:.0f}ns]"
                  for g in (0, 1, 2)]
            L.append(f"*.{s}.eth[*].macLayer.queue.transmissionGate[2].initiallyOpen = true")
        if arch in CBS_ARCHS:
            where = "transmissionSelectionAlgorithm" if arch.startswith("tas") else "transmissionGate"
            L += [f"*.{s}.eth[*].macLayer.queue.{where}[1].typename = \"Ieee8021qCreditBasedGate\"",
                  f"*.{s}.eth[*].macLayer.queue.{where}[1].idleSlope = {idle / 1e6:g}Mbps"]
            if arch.startswith("tas"):
                L.append(f"*.{s}.eth[*].macLayer.queue.{where}[1].accumulateCreditInGuardBand = true")
    if arch in REG_ARCHS:
        for s in switches:
            L += [f"*.{s}.eth[*].macLayer.queue.queue[1].typename = \"EligibilityTimeQueue\"",
                  f"*.{s}.eth[*].macLayer.queue.transmissionSelectionAlgorithm[1].typename = \"Ieee8021qAsynchronousShaper\""]
    return L
