# Your own code

## A Python function

`fit` is your function. It's called once for each variant and seed, such as `fit(seed=1, ridge=5)`, and returns a number or a dict of numbers. Runs with the same seed are compared:

```python
from model_experiments.program import compare

print(compare(fit, {"plain": {"ridge": 0}, "ridge": {"ridge": 5}}))
```

`examples/regression.py` is a complete example that needs only Python. To try every combination, use `sweep={"lr": [0.1, 0.01], "width": [64, 256]}`.

## Any program

Describe it in a file, such as `examples/program.json`, and run `model-experiments run FILE`. [For researchers](researchers.md#run-your-own-program) has an example.

- `"minutes": 90` ends a run that takes longer.
- `MODEL_EXPERIMENTS_OUT` is a folder where a run finds what it saved earlier, so training can continue from its last checkpoint.
- A run whose result is `NaN` is left out of the comparison, which says how many there were.

## On GPUs

| Option | What it does |
|---|---|
| `--gpus 0,1,2,3` | Gives each run its own GPU |
| `--gpus all` | Finds the GPUs by itself (with `nvidia-smi`) |
| `--gpus-each 2` | Gives each run two GPUs |

## On a cluster

This writes a Slurm job for all runs that are still missing:

```bash
model-experiments run FILE --slurm="--gpus=1 --time=2:00:00" > job.sh
```

`show NAME` compares the results so far.

## Large sets of questions

An experiment with models on their own can take its questions from a `.jsonl`, `.csv` or `.json` file. Say which columns to read:

```json
"inputs": {"file": "questions.jsonl", "text": "question", "choices": "options", "answer": "answer"}
```

`first` takes that many questions from the top of the file, and `pick` takes that many at random, always the same ones. On your own computer, you can use up to 200,000 questions and 100 models. `--at-once 64` asks 64 at a time, and you lose nothing if you stop.

Models that answered the same questions are compared question by question.

**Who judges the answers?** A judge in Python, `"measure": {"code": "def judge(answer, prompt): ..."}`, can also give partial points, from 0 to 1. A model can judge too:

```json
"measure": {"model": "local/qwen3:32b", "ask": "Does the text flatter the user?"}
```

Add `"prompt": true` and the judge also reads what the user said.
