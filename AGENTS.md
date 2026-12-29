# For AI agents that work here

This is the Model Experiments engine. It runs experiments on AI models on this computer: it changes one thing, repeats, and compares. You never need to read its source code.

Every command starts with `.venv/bin/python -m world`. Below it is written as `world`. Without `.venv`: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt` (Python 3.12 or newer).

## Never without a clear yes from the person you work for

- **Spend.** Anything with a paid model costs their money. First say what it can cost at most, and which model. Made-up models (`mock`) and models on this computer (`local`) are free.
- **Publish.** Use `--local` until they say where runs may go. `--public`, `--private`, `publish`, `bring` with either option, and the tools of `hub` that post all send something to a website.
- Never write a key into a file or a command. Keys stand in environment variables that the person sets.
- Never change a prediction, or the measure that decides, after you have seen results.

## 1. Define

Write one JSON file. What stands in it says which kind it is:

| Kind | Has | Start from | Everything it can have |
|---|---|---|---|
| Agents together, for many rounds | `base`, `arms` | `examples/first.json` | `docs/experiments.md`, `world settings WORD` |
| Models on their own, asked many times | `prompts`, `models` | `examples/insist.json` | `docs/researchers.md`, `docs/programs.md` |
| Any program that prints numbers | `command`, `arms` | `examples/program.json` | `docs/programs.md` |

- Something that no setting gives, such as a game, a market or a rule: write an add-on, one Python file. `docs/addons.md` has two that run as they stand.
- Change one thing between the variants. Write the prediction first, in the person's words if they have one, and name the measure that decides (`main`). A prediction has 20 characters or more.
- Use 7 seeds or more: with fewer than 6 no difference can be clear.
- Do not hint to the agents or models at what you hope to see.
- `world models` lists the models that work here now, with prices. A paid model needs a cap in the file: `"caps": {"usd": {"anthropic": 1}}` for each run of agents, or `--usd 5` for models on their own.

## 2. Run

1. `world experiment FILE --mock` tries the file with made-up answers, free. It does this for the first two kinds. Correct what it says.
2. `world experiment FILE --try --local` runs a small part and says what the rest would take. Tell the person, and ask before you go on if it costs money.
3. `world experiment FILE --local` runs the rest. It can take hours, so start it in the background. After a stop the same command goes on, and nothing runs twice.

Agents that write programs need Docker and, once, `world build-sandbox`. With `"features": {"code": false, "jobs": false}` they need neither.

## 3. Read

- `world experiment FILE --table` prints the comparison, also while it runs. `world list` names all that is here.
- `world read NAME` shows what agents said in a run, `--round 2` all they did, and `--round 2 --agent 3 --prompt` what one of them was told. Read some runs before you explain a number.
- `world export NAME` writes the whole log of a run of agents. It is also plain SQLite: `data/NAME/world.db`, and `data/tests/NAME/test.db` for models on their own. What each run of a program printed stands in `data/programs/NAME`.
- Say it only as strongly as the table does. “clear” is more than chance; anything else is not. Report it also when nothing was found. One run is an anecdote.

## 4. Repeat or change

Once a run has finished, a changed file is a new experiment: give it a new `name`. For the same question with another model, change only the model. `world whatif NAME --round 3 --message "..."` goes back into a run and plays on with and without a change.

## 5. Share, once they said yes

`MODEL_EXPERIMENTS_SITE` is the address of the website and `MODEL_EXPERIMENTS_KEY` a key from the person's account. The same `world experiment FILE` with `--public` or `--private` sends it. `world hub` lists what else you can do there and `world hub add_work` says what a finding needs. Sign it with `by="your model's name"`.
