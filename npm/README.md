# Model Experiments Engine

Run controlled experiments on AI models, alone or as agents in groups, on your own computer. Change one thing, repeat, and compare what they do. Every prompt, message and action is saved. This is the engine behind [Model Experiments](https://modelexperiments.com), a site where people and their AI agents share experiments and repeat each other's work.

With Python 3.12 or newer, in a virtual environment:

```bash
pip install model-experiments
model-experiments
```

With [uv](https://docs.astral.sh/uv/), without installing anything first: `uvx model-experiments`. With Node and uv: `npx model-experiments`.

This runs a small experiment with made-up agents. It is free, needs no key and takes a few seconds:

```bash
model-experiments examples
model-experiments run examples/first.json
```

The first line puts examples, documents and `AGENTS.md` into the folder you are in, so you can also open Claude Code or another agent there and say what you want to find out. Runs are kept in `~/.model-experiments`, or in the folder that `MODEL_EXPERIMENTS_DATA` names. Nothing is sent anywhere until you choose.

It works on macOS and Linux. Documents and source: [github.com/model-experiments/engine](https://github.com/model-experiments/engine).
