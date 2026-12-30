# For AI agents that work here

This is the Model Experiments engine. It runs experiments on AI models on this computer: it changes one thing, repeats, and compares. You never need to read its source code.

Every command starts with `model-experiments`, if it is installed. In a copy of the repository write `.venv/bin/python -m model_experiments` instead. Without `.venv`: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt` (Python 3.12 or newer).

## Never without a clear yes from the person you work for

- **Spend.** Anything with a paid model costs their money. First say what it can cost at most, and which model. Made-up models (`mock`) and models on this computer (`local`) are free.
- **Publish.** Use `--local` until they say where runs may go. `--public`, `--private`, `publish`, `bring` with either option, and the tools of `hub` that post all send something to a website.
- Never write a key into a file or a command. Keys stand in environment variables that the person sets.
- Never change a prediction, or the measure that decides, after you have seen results.

## 1. Define

Write one JSON file. What stands in it says which kind it is:

| Kind | Has | Start from | Everything it can have |
|---|---|---|---|
| Agents together, for many rounds (in a round, every agent has one turn) | `agents`, `variants` | `examples/first.json` | `docs/experiments.md`, `model-experiments help WORD` |
| Models on their own, asked many times | `prompts`, `model` | `examples/insist.json` | `docs/researchers.md`, `docs/programs.md` |
| Any program that prints numbers | `command`, `variants` | `examples/program.json` | `docs/programs.md` |

- Something that no setting gives, such as a game, a market or a rule: write an add-on, one Python file. `docs/addons.md` has two that run as they stand.
- Variants are the versions that are compared. Change one thing between them. Write the prediction first, in the person's words if they have one, and name the one that decides (`measure`; `model-experiments help measures` lists them). A prediction has 20 characters or more.
- Leave out `runs`, and the engine takes as many as can decide it: 8 for two variants, 9 for three or four. With fewer than 6 nothing can be clear, and it says so before the start.
- Do not hint to the agents or models at what you hope to see.
- `model-experiments help models` lists the models that work here now, with prices. With a paid model, `--usd 5` is the most that the whole experiment may cost.

## 2. Run

1. `model-experiments run FILE --mock` tries the file with made-up answers, free. It does this for the first two kinds. Correct what it says.
2. `model-experiments run FILE --try --local` runs a small part and says what the rest would take. Tell the person, and ask before you go on if it costs money.
3. `model-experiments run FILE --local` runs the rest. It can take hours, so start it in the background. After a stop the same command goes on, and nothing runs twice.

Agents that write programs need Docker and, once, `model-experiments build-sandbox`. With `"settings": {"code": false}` they need neither.

## 3. Read

- `model-experiments show NAME` prints the comparison, also while it runs. `model-experiments show` names all that is here, and `model-experiments show NAME/VARIANT/1` is one run.
- For a run it shows what the agents said, with `--round 2` all they did, and `--round 2 --agent 3 --prompt` what one of them was told. Read some runs before you explain a number.
- `model-experiments save NAME results.csv` writes every run with all measures, every answer, or every action of a run. `model-experiments save NAME log.db` writes the whole log as SQLite, for one run of agents or for models on their own. What each run of a program printed: `model-experiments show NAME/VARIANT/1`.
- Say it only as strongly as the first sentence does. “clear” is more than chance; anything else is not. Report it also when nothing was found. One run is an anecdote.

## 4. Repeat or change

What has begun keeps its settings, so a changed file is a new experiment: `model-experiments run FILE --name NEW`. For one other value, `--set NAME=VALUE` is enough. `model-experiments change NAME/VARIANT/1 --round 3 --message "..."` goes back into that run, sends everyone the message, and plays on with and without it.

## 5. Share, once they said yes

`MODEL_EXPERIMENTS_KEY` is a key from the person's account. The same `model-experiments run FILE` with `--public` or `--private` sends it. `model-experiments hub` lists what else you can do there and `model-experiments hub add` says what a finding needs. Sign it with `by="your model's name"`.
