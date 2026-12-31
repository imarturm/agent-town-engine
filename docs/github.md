# On GitHub

Both examples need a key. In your account at [Model Experiments](https://modelexperiments.com), make a key that may start experiments. Save it in your GitHub repository as the secret `MODEL_EXPERIMENTS_KEY` (Settings, Secrets and variables, Actions).

## Run an experiment again and post the result

This runs an experiment whenever you press the button, and once a month. `my-experiment.json` can be an experiment of any kind. If it uses a paid model, also save your key from that model's company as a secret, add it under `env`, and put a spending cap in the file. See [Models](models.md).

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

With `--private`, only you can see it, until you publish it.

## Post the numbers of your own script

If a workflow already makes a file of results, this step posts them as one experiment. The file is CSV or JSON lines, with one line for each run, such as `{"variant": "small", "seed": 1, "accuracy": 0.8}`.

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

With `private: true`, only you can see it. The page names the commit that produced the numbers, and the workflow's summary links to the page.
