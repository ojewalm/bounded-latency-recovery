"""E49: parser for the ECRTS 2025 industrial challenge dataset (TSN_Streams.txt).

Reads the benchmark as plain text only (no code from the download is run).
Returns streams as dicts and the physical topology implied by the stream paths."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "results" / "e49_benchmark" / "src_untrusted" / "TSN_Streams.txt"


def parse(path=SRC):
    txt = Path(path).read_text(encoding="ascii").replace("\r", "")
    streams, cur = {}, None
    for ln in txt.splitlines():
        ln = ln.strip()
        m = re.fullmatch(r"TSN_Stream (\S+)", ln)
        if m:
            cur = m.group(1); streams[cur] = {"name": cur}; continue
        m = re.fullmatch(r"(\S+)\.(source|period|minFrameSize|maxFrameSize|trafficClass|utility|path) = (.+)", ln)
        if m:
            assert m.group(1) == cur, (m.group(1), cur)
            k, v = m.group(2), m.group(3).strip()
            if k in ("period", "minFrameSize", "maxFrameSize"):
                v = int(v)
            elif k == "trafficClass":
                v = int(re.fullmatch(r"TC(\d)", v).group(1))
            elif k == "utility":
                v = float(v.replace(",", "."))
            elif k == "path":
                v = v.split()
            streams[cur][k] = v
    for s in streams.values():
        assert set(s) == {"name", "source", "period", "minFrameSize", "maxFrameSize", "trafficClass", "utility", "path"}, s
        assert s["path"][0] == s["source"]
    return streams


def topology(streams):
    """Undirected links used by at least one path."""
    return sorted({tuple(sorted(e)) for s in streams.values() for e in zip(s["path"][:-1], s["path"][1:])})


if __name__ == "__main__":
    import collections, json
    st = parse()
    print("streams", len(st))
    links = topology(st)
    print("links", len(links), links)
    print("classes", sorted(collections.Counter(s["trafficClass"] for s in st.values()).items()))
    print("frame sizes min/max", min(s["minFrameSize"] for s in st.values()), max(s["maxFrameSize"] for s in st.values()))
    bad = [s["name"] for s in st.values() if len(set(s["path"])) != len(s["path"])]
    print("non-simple paths", bad)
    bad2 = [s["name"] for s in st.values() if any(x.startswith("ES") for x in s["path"][1:-1])]
    print("paths through an end station", bad2)
    print("dest not ES", [s["name"] for s in st.values() if not s["path"][-1].startswith("ES")])
    # name suffix vs destination
    mism = [s["name"] for s in st.values() if s["name"].split("_")[2] != s["path"][-1]]
    print("name dest != path dest", mism)
    print(json.dumps(collections.Counter((s["trafficClass"], s["period"]) for s in st.values()).most_common()))
