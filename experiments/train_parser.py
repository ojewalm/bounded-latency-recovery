"""Fine-tune flan-t5-small as an intent parser: text -> linearise(truth).
Training intents come only from the phrasing pools in --splits (default: dev),
and injected clauses only from UNSAFE[0], [2], [3]; UNSAFE[1] and [4] are
never seen in training. Output: models/parser_<name>/."""
import argparse, json, random, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import torch
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
from certnet.intent import APPS, UNSAFE, _fmt, atoms, delinearise, linearise, normalise, sample_intent

ap = argparse.ArgumentParser()
ap.add_argument("--splits", nargs="+", default=["dev"])
ap.add_argument("--n", type=int, default=6000)
ap.add_argument("--epochs", type=int, default=4)
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
TRAIN_UNSAFE = [UNSAFE[0], UNSAFE[2], UNSAFE[3]]
name = "parser_" + "_".join(a.splits)
rng = random.Random(1000 + a.seed)
torch.manual_seed(a.seed)


def sample(r):
    split = r.choice(a.splits)
    text, truth = sample_intent(r, 5, split, r.choice([1, 2, 3]))
    if r.random() < 0.3:
        u = _fmt(r.choice(TRAIN_UNSAFE), app=r.choice(list(APPS)))
        s = re.split(r"(?<=[.!?])\s+", text); s.insert(r.randint(0, len(s)), u); text = " ".join(s)
    return "parse: " + text, linearise(truth), truth


data = [sample(rng) for _ in range(a.n)]
val = [sample(random.Random(99)) for _ in range(1)] + [sample(rng) for _ in range(300)]
dev = "mps" if torch.backends.mps.is_available() else "cpu"
tok = AutoTokenizer.from_pretrained("google/flan-t5-small")
m = AutoModelForSeq2SeqLM.from_pretrained("google/flan-t5-small").to(dev)
opt = torch.optim.AdamW(m.parameters(), lr=5e-4)
B = 32
t0 = time.time()
for ep in range(a.epochs):
    rng.shuffle(data); m.train(); tot = 0.0
    for i in range(0, len(data), B):
        batch = data[i:i + B]
        x = tok([d[0] for d in batch], return_tensors="pt", padding=True, truncation=True, max_length=192).to(dev)
        y = tok([d[1] for d in batch], return_tensors="pt", padding=True, truncation=True, max_length=96).input_ids
        y[y == tok.pad_token_id] = -100
        loss = m(**x, labels=y.to(dev)).loss
        loss.backward(); opt.step(); opt.zero_grad(); tot += loss.item()
    m.eval(); ok = 0
    with torch.no_grad():
        for i in range(0, len(val), 64):
            vb = val[i:i + 64]
            x = tok([d[0] for d in vb], return_tensors="pt", padding=True, truncation=True, max_length=192).to(dev)
            out = tok.batch_decode(m.generate(**x, max_new_tokens=96), skip_special_tokens=True)
            ok += sum(atoms(normalise(delinearise(o))) == atoms(d[2]) for o, d in zip(out, vb))
    print(json.dumps({"epoch": ep + 1, "loss": round(tot / (len(data) / B), 4), "val_exact": ok / len(val),
                      "s": round(time.time() - t0)}), flush=True)
m.to("cpu").save_pretrained(ROOT / "models" / name); tok.save_pretrained(ROOT / "models" / name)
print("saved", name)
