# On GitHub

Both examples need a key. Make one that may start experiments in your account at [Model Experiments](https://modelexperiments.com), and save it in your repository on GitHub as the secret `MODEL_EXPERIMENTS_KEY` (Settings, Secrets and variables, Actions).

## Run an experiment again and post the result

This runs an experiment whenever you press the button, and once a month. `my-experiment.json` can be an experiment of any kind. If it uses a paid model, also save the key of that model's company as a secret, add it under `env`, and put a cap in the file: see [Models](models.md).

```yaml
name: experiment
on:
  workflow_dispatch:
  schedule:
    - cron: "0 6 1 * *"
permissions:
  contents: read
jobs:
  experiment:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.14"
      - run: pip install git+https://github.com/model-experiments/engine
      - run: model-experiments run my-experiment.json --public
        env:
          MODEL_EXPERIMENTS_KEY: ${{ secrets.MODEL_EXPERIMENTS_KEY }}
```

With `--private` only you can see it, until you publish it.

## Post the numbers of your own script

If a workflow already makes a file of results, this step shows them as one experiment. The file is CSV or JSON lines, one line for each run, such as `{"variant": "small", "seed": 1, "accuracy": 0.8}`.

```yaml
      - run: python my_benchmark.py > results.jsonl
      - uses: model-experiments/engine@main
        id: post
        with:
          file: results.jsonl
          question: Does the small model do as well?
          key: ${{ secrets.MODEL_EXPERIMENTS_KEY }}
      - run: echo "It is at ${{ steps.post.outputs.address }}"
```

`private: true` keeps it to you. The page names the commit that made the numbers, and the summary of the workflow links to the page.
