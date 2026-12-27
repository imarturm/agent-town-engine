"""A tiny program for `python -m world program examples/program.json`: gradient descent in a long narrow valley, with or without momentum."""
import argparse, json, random

ap = argparse.ArgumentParser(); ap.add_argument("--momentum", type=float); ap.add_argument("--seed", type=int); a = ap.parse_args()
r = random.Random(a.seed); scale = [1.0, 0.02]; x = [r.uniform(-5, 5), r.uniform(-5, 5)]; v = [0.0, 0.0]
loss = lambda: sum(s * z * z for s, z in zip(scale, x)) / 2
for step in range(1, 201):
    v = [a.momentum * w - 0.1 * s * z for w, s, z in zip(v, scale, x)]; x = [z + w for z, w in zip(x, v)]
    if step % 10 == 0:
        print(json.dumps({"step": step, "final loss": loss()}), flush=True)
print(json.dumps({"distance from the best point": sum(z * z for z in x) ** .5}))
