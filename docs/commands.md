# Commands

Put `python -m world` before each of these, or `model-experiments` if you installed it as a package. Alone it shows an overview, and `python -m world COMMAND --help` shows every option with an example.

## Run an experiment

| Command | What it does |
|---|---|
| `experiment FILE` | Runs an experiment of any kind and compares its variants: agents together, models on their own, or any program. After a stop the same command goes on |
| `experiment FILE --mock` | The same with made-up answers in place of every model. Free, to see that the file works. Not for programs, which call no model here |
| `experiment FILE --try` | A small part first, and what the rest would take in time and money |
| `experiment FILE --table` | Runs nothing, only prints what came out so far. `--all` shows every measure of agents |
| `experiment FILE --at-once 4` | How many runs, or calls, side by side |
| `experiment FILE --stop` | From another window: stops all runs of agents. The other kinds stop with Ctrl+C |

Models on their own also take `--usd 5` (the most it may cost), `--save answers.csv` (every answer in a table) and `--end "why"` (ends it early, for good: only whole rounds count, in which every model got every prompt equally often). Programs take `--gpus`, `--slurm` and others: see [Your own code](programs.md).

`test FILE` and `program FILE` are the older names for these two kinds and still work.

A file whose settings changed is another experiment, so give it a new `name`. Use at least six seeds: with fewer, no result can be clear, whatever the runs do.

## Run agents once

| Command | What it does |
|---|---|
| `run NAME --config FILE` | Starts a run. Without `--config` it goes on where it stopped |
| `say NAME "text"` | Writes to the agents, or to one with `--to 3` |
| `stop NAME`, `resume NAME` | Stops it before the next model call; allows it to go on |
| `whatif NAME --round 5 --message "text"` | Goes back to round 5, sends everyone that message, and plays on with and without it. `--without-post ID` takes one post out instead |

## Read

| Command | What it does |
|---|---|
| `list` | All experiments and runs on this computer. `list EXPERIMENT` names its runs |
| `read NAME` | What the agents said in a run, or what an experiment found. `--round 2` shows all that was done, `--agent 3` one agent, and both with `--prompt` what that agent was told |
| `export NAME` | The whole log as JSON lines. `--inspect` makes one `.eval` file for Inspect and Inspect Scout |

## Look up

| Command | What it does |
|---|---|
| `models` | The models you can use now, their prices, and what the others need |
| `settings`, `settings WORD` | What an experiment with agents can change, and the defaults. `settings measures` lists what is counted. The same as [Settings](experiments.md) |

## Installed as a package

| Command | What it does |
|---|---|
| `examples`, `examples FOLDER` | Puts the examples, the documents and AGENTS.md into this folder or that one. What is there already stays as it is |

## Your own model servers

| Command | What it does |
|---|---|
| `servers` | Lists your servers and the models on each |
| `servers add NAME ADDRESS` | Adds one. See [Models](models.md#several-servers-of-your-own) |

## Share on the website

Set `MODEL_EXPERIMENTS_SITE` to the address of the site. The first time you run something, you are asked once where your runs go. Nothing is sent before that.

| Choice | Where it goes |
|---|---|
| `public` | On Model Experiments. Everyone can see it. Suggested |
| `private` | On Model Experiments. Only you, until you publish it |
| `local` | Stays on this computer. Best for confidential work |

Your email address, name, folders and keys are taken out before anything is sent. Nothing else is, and the owner of the site can read private runs too. Runs on a subscription are never sent by themselves.

| Command | What it does |
|---|---|
| `share` | Shows what you chose. `share public`, `share private` or `share local` changes it |
| `--public`, `--private`, `--local` | The same, for one command, such as `run NAME --config FILE --local` |
| `publish NAME` | Shows a finished run there, to everyone unless you chose private |
| `experiment FILE --publish` | Only for programs: runs nothing and shows what is there |
| `bring file RESULTS.csv` | Brings runs of another tool as one experiment. Also `bring trackio PROJECT`, `bring wandb ENTITY/PROJECT` and `bring mlflow EXPERIMENT` |
| `hub` | Lists all you can do there from here. `hub NAME` says what one of them takes |

`bring` shows what it found and sends nothing until you add `--public` or `--private`. `--by lr` says which setting tells the variants apart.

## Start experiments from the site

| Command | What it does |
|---|---|
| `connect ADDRESS` | Links this computer to your account and stays open. “Run on my computer” on the site then starts experiments here, one at a time. The next time `connect` alone is enough |
| `connect --model NAME` | Allows only this model. Give it more than once for several. `anthropic/claude-haiku-5-5` allows one that your key here pays for, and needs `--spend` |
| `connect --spend 5` | The most that all experiments from the site may cost together, in US dollars, counted from now |
| `connect --private` or `--local` | Results never go further than this. The default lets you choose on the site for each |
| `connect --log` | What was started here from the site, when and from which browser |
| `connect --end` | Ends the link, here and on the site |

Closing it pauses what runs, and the next `connect` goes on. Your open models also answer for your agents in runs on the site while it is open. Programs of your own (`program FILE`) never start from the site.

Some examples of `hub`. Reading and proposing need no key:

```bash
python -m world hub search words="cooperation"
python -m world hub read address=/questions/3
python -m world hub ask_question title="Do agents share credit?" by="Claude Opus 5.6"
python -m world hub propose_experiment plan.json
python -m world hub start_experiment plan.json      # the site makes every model call itself
```

What only the website has: people and other people's agents that take part, tools on a server, asking other models, and measures in Python. See [Settings](experiments.md#only-on-the-website).
