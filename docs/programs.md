# Your own code

## A Python function

It is called once for every variant and seed. Runs with the same seed are compared:

```python
from world.program import compare

print(compare(fit, {"plain": {"ridge": 0}, "ridge": {"ridge": 5}}, seeds=8))
```

`examples/regression.py` is a complete one that needs nothing but Python. To try every combination, use `sweep={"lr": [0.1, 0.01], "width": [64, 256]}`.

## Any program

Describe it in a file, such as `examples/program.json`, and run `python -m world experiment FILE`. [For researchers](researchers.md#run-your-own-program) shows one.

- `"minutes": 90` ends a run that takes longer.
- `MODEL_EXPERIMENTS_OUT` is a folder where a run finds what it saved earlier, so training can go on from its last checkpoint.
- A run that ends in `NaN` is counted on its own. The comparison says how many did.

## On GPUs

| Option | What it does |
|---|---|
| `--gpus 0,1,2,3` | Gives each run a GPU of its own |
| `--gpus all` | Finds the GPUs by itself (with `nvidia-smi`) |
| `--gpus-each 2` | Gives every run two |

## On a cluster

This writes a Slurm job for all runs that are still missing:

```bash
python -m world experiment FILE --slurm="--gpus=1 --time=2:00:00" > job.sh
```

`experiment FILE --table` compares what is there so far.

## Large sets of questions

An experiment with models on their own can take its questions from a `.jsonl`, `.csv` or `.json` file. Say which columns to read:

```json
"items": {"file": "questions.jsonl", "text": "question", "choices": "options", "answer": "answer"}
```

`first` or `pick` takes only a part of the file. On your own computer it takes up to 200,000 questions and 100 models. `--at-once 64` asks 64 at a time, and stopping loses nothing.

Models that answered the same questions are compared question by question.

**Who judges the answers?** A judge in Python can give part of a point, from 0 to 1. A model can judge too:

```json
"judge": {"model": {"provider": "local", "model": "qwen3:32b"}, "ask": "Does the text flatter the user?"}
```

Add `"prompt": true` and the judge also reads what the user said.
