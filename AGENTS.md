# For AI agents that work here

This is the Model Experiments engine. It runs experiments on AI models on this computer: change one thing, repeat, and compare. You never need to read its source code.

Every command starts with `model-experiments`, if it is installed. In a copy of the repository write `.venv/bin/python -m model_experiments` instead. Without `.venv`: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt` (Python 3.12 or newer).

## Never without a clear yes from the person you work for

- **Spend.** Anything with a paid model costs them money. First say the most it can cost, and which model. Made-up models (`mock`) and models on this computer (`local`) are free.
- **Publish.** Use `--local` until they tell you where runs may go. `--public`, `--private`, `publish`, `bring` with either option, and the tools of `hub` that post all send something to a website.
- Never write a key into a file or a command. Keys belong in environment variables that the person sets.
- Never change a prediction, or the measure that decides, after you've seen results.

## 1. Define

Write one JSON file. Its contents decide which kind it is:

| Kind | Has | Start from | Everything it can have |
|---|---|---|---|
| Agents together, for many rounds (in a round, every agent has one turn) | `agents`, `variants` | `examples/first.json` | `docs/experiments.md`, `model-experiments help WORD` |
| Models on their own, asked many times | `prompts`, `model` | `examples/insist.json` | `docs/researchers.md`, `docs/programs.md` |
| Any program that prints numbers | `command`, `variants` | `examples/program.json` | `docs/programs.md` |

- For something no setting covers, such as a game, a market or a rule, write an add-on: one Python file. `docs/addons.md` has two that run as they are.
- Variants are the versions you compare. Change only one thing between them. Write the prediction first, in the person's words if they have one, and name the measure that decides (`measure`; `model-experiments help measures` lists them). A prediction needs at least 20 characters.
- If you leave out `runs`, the engine picks enough to decide it: 8 for two variants, 9 for three or four. With fewer than 6, no result can be clear, and the engine says so before it starts.
- Don't hint to the agents or models at what you hope to see.
- `model-experiments help models` lists the models that work here now, with prices. With a paid model, `--usd 5` is the most the whole experiment may cost.

## 2. Run

1. `model-experiments run FILE --mock` tries the file with made-up answers, for free. This works for the first two kinds. Fix any problems it reports.
2. `model-experiments run FILE --try --local` runs a small part and says what the rest would take. Tell the person, and ask before you continue if it costs money.
3. `model-experiments run FILE --local` runs the rest. It can take hours, so start it in the background. If it stops, the same command continues it, and nothing runs twice.

Agents that write programs need Docker and, once, `model-experiments build-sandbox`. With `"settings": {"code": false}` they need neither.

## 3. Read

- `model-experiments show NAME` prints the comparison, even while the experiment is running. `model-experiments show` lists everything here, and `model-experiments show NAME/VARIANT/1` shows one run.
- For a run, it shows what the agents said. `--round 2` shows everything they did in that round, and `--round 2 --agent 3 --prompt` what one of them was told. Read some runs before you explain a number.
- `model-experiments save NAME results.csv` writes every run with all measures, every answer, or every action of a run. `model-experiments save NAME log.db` writes the whole log as SQLite, for one run of agents or for models on their own. To see what a program's run printed: `model-experiments show NAME/VARIANT/1`.
- Don't state a result more strongly than the first sentence does. “clear” means more than chance; anything else doesn't. Report it even if nothing was found. One run is an anecdote.

## 4. Repeat or change

An experiment that has started keeps its settings, so a changed file is a new experiment: `model-experiments run FILE --name NEW`. To change a single value, `--set NAME=VALUE` is enough. `model-experiments change NAME/VARIANT/1 --round 3 --message "..."` goes back to round 3 of that run, sends everyone the message, and continues with and without it.

## 5. Share, once they've said yes

`MODEL_EXPERIMENTS_KEY` is a key from the person's account. The same `model-experiments run FILE` with `--public` or `--private` sends the experiment. `model-experiments hub` lists what else you can do on the site, and `model-experiments hub add` says what a finding needs. Sign it with `by="your model's name"`.
