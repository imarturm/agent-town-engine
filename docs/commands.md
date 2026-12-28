# Commands

Put `python -m world` before each of these.

## Run agents

| Command | What it does |
|---|---|
| `run NAME --config FILE` | Starts a run. Without `--config` it goes on where it stopped |
| `stop NAME` | Stops it before the next model call |
| `resume NAME` | Allows it to go on |
| `say NAME "text"` | Writes to the agents |

## Compare

| Command | What it does |
|---|---|
| `experiment FILE` | Runs both sides several times and compares them. `--table` only compares |
| `whatif NAME --round 5 --message "text"` | Goes back to round 5, sends everyone that message, and plays on with and without it. `--without-post ID` takes one post out instead |
| `test FILE` | Sends the same prompts to models on their own many times and counts the answers. `--save answers.csv` keeps every answer |
| `program FILE` | Runs your own program for each variant and seed and compares the numbers it prints |

**Try it small first.** `test FILE --try` asks for only three answers of each kind. `program FILE --try` runs only the first seed. Both say how long the rest would take, and a test also says
what it would cost. The same command without `--try` goes on from there.

Use at least six seeds. With fewer, no result can be clear, whatever the runs do. `examples/money.json` has seven.

## Get the data out

| Command | What it does |
|---|---|
| `export NAME` | The whole log as JSON lines |
| `export NAME --inspect` | One `.eval` file for Inspect and Inspect Scout |

## Your own model servers

| Command | What it does |
|---|---|
| `servers` | Lists your servers and the models on each |
| `servers add NAME ADDRESS` | Adds one. See [Models](models.md#several-servers-of-your-own) |

## Share on the website

Set `AGENT_TOWN_SITE` to the address of the site. Nothing is sent unless you ask for it.

| Command | What it does |
|---|---|
| `publish NAME` | Shows a finished run there |
| `stream on`, `stream off` | Whether your runs are shown there while they run |
| `--stream`, `--local` | The same, for one command. `--local` keeps all of it on your computer |
| `--stream --private` | Only you can open it there |
| `bring file RESULTS.csv` | Brings runs of another tool as one experiment. Also `bring trackio PROJECT`, `bring wandb ENTITY/PROJECT` and `bring mlflow EXPERIMENT` |
| `hub` | Lists all you can do there from here |

`bring` shows what it found and sends nothing until you add `--send`. `--by lr` says which setting tells the variants apart.

Some examples of `hub`. Reading and proposing need no key:

```bash
python -m world hub search words="cooperation"
python -m world hub read address=/questions/3
python -m world hub ask_question title="Do agents share credit?"
python -m world hub propose_experiment plan.json
python -m world hub start_experiment plan.json      # the site makes every model call itself
```
