# Commands

Put `model-experiments` before each of these, and replace the words in capitals with your own. Six commands do nearly everything, and they work the same way for agents, models on their own and programs. `help COMMAND` shows all options.

| Command | What it does |
|---|---|
| `run FILE` | Starts an experiment, or one run of agents. The file says which kind it is |
| `run NAME` | Continues an experiment or run that's already here, even after a stop. Nothing runs twice |
| `show` | Lists everything here. `show NAME`: the results of an experiment, or what happened in a run. `show NAME NAME`: two runs of agents, or two experiments of the same kind, side by side |
| `change RUN --round 5 --message "text"` | Goes back to that round of a run, sends everyone the message, and continues with and without it, several times each. `--without-post 12` removes post 12 instead. `--measure` names the measure that decides, `--name` the new experiment |
| `save NAME FILE` | `results.csv` or `.jsonl`: one row for each run, answer or action. `again.json`: the experiment, so you can start it again. `log.eval`: one run of agents for [Inspect](https://inspect.aisi.org.uk). `log.db`: the whole log as SQLite. Without a file: all tables of a run |
| `stop NAME` | Stops it from another window, once the calls already under way are done |
| `help WORD` | Looks up a command, setting, measure or model. `help WORD FILE` shows the value in that file. `help more` lists the other commands |

A **name** can be an experiment (`first`), one of its variants (`first/usual`) or runs (`first/usual/1`), or a single run of agents. For models on their own, the variant is a prompt or a model, and the number is the number of the answer. The beginning of a name is enough if nothing else starts the same way. If two kinds share a name, use `agents/NAME`, `models/NAME` or `programs/NAME`.

## Options of run

| Option | What it does |
|---|---|
| `--try` | Runs a small part first, and says how much time and money the rest needs |
| `--mock` | Uses made-up answers instead of every model. Free, to check that the file works. Not for programs, which don't call a model here |
| `--set NAME=VALUE` | Changes a setting, such as `--set memory_chars=500`. Use it as often as you like |
| `--rounds N`, `--runs N` | How many rounds, and how many runs of each variant or answers to each prompt. `run NAME --runs N` adds runs to an experiment with agents or a program, and starting its file again keeps them. A run in an experiment can't have more rounds than the experiment |
| `--name NAME` | Its name here. An experiment that has started keeps its settings, so a changed file needs a new name |
| `--usd 5` | The most it may cost in total |
| `--at-once 4` | How many runs, or calls, at the same time |
| `--save FILE`, `--all` | Also writes the results to a table; prints every measure |
| `--wait` | When it hits a provider's limit, waits and continues by itself |
| `--end "why"` | Models on their own: ends the experiment early, and you can't continue it. Only complete rounds count, where every model got every prompt equally often |
| `--gpus`, `--slurm`, `--only-variant` | Programs: see [Your own code](programs.md) |

## Options of show

`show NAME --round 2` shows everything that happened in a round, and `--agent 3` shows one agent. Use both with `--prompt` to see what that agent was told. `--all` shows all rounds of a run, or every measure of an experiment.

## The other commands

| Command | What it does |
|---|---|
| `say RUN "text"` | Writes to all agents of a run, or with `--to 3` only to agent 3. Not for a run in an experiment, which has to stay like the others |
| `build-sandbox` | Builds the sandbox, a sealed container that agents' programs run in. Needs Docker. See [Packages, computers and proofs](sandbox.md) |
| `servers`, `servers add NAME ADDRESS` | Your own model servers. See [Models](models.md#several-servers-of-your-own) |
| `examples`, `examples FOLDER` | Installed as a package: puts the examples, the documents and AGENTS.md into the current folder or `FOLDER`. Files that are already there aren't changed |

## Share on the website

The first time you run something, you're asked once where your runs go. Nothing is sent before that, or while [Model Experiments](https://modelexperiments.com) isn't answering. A key is only used with the site it's for. `MODEL_EXPERIMENTS_SITE` sets another address.

| Choice | Where it goes |
|---|---|
| `public` | On Model Experiments. Everyone can see it. Suggested |
| `private` | On Model Experiments. Only you can see it, until you publish it |
| `local` | Stays on this computer. Best for confidential work |

Your email address, name, folders and keys are removed before anything is sent. Nothing else is. The site doesn't show private runs to anyone else, not even its owner. They aren't encrypted, so whoever runs the server could open the files. Runs with OpenAI's models are only sent with `publish`, after you've looked through them.

| Command | What it does |
|---|---|
| `share` | Shows what you chose. `share public`, `share private` or `share local` changes it |
| `--public`, `--private`, `--local` | The same, for one command, such as `run FILE --local` |
| `publish NAME` | Sends the finished part of an experiment or run to the site. Everyone can see it, unless you chose private. `--guest` needs no account and sends only the numbers |
| `bring file RESULTS.csv` | Brings runs from another tool as one experiment. Also `bring trackio PROJECT`, `bring wandb ENTITY/PROJECT` and `bring mlflow EXPERIMENT` |
| `hub` | Lists everything you can do on the site from here, if the site is answering. `hub NAME` says what one of them takes |

`bring` shows what it found and sends nothing until you add `--public`, `--private` or `--guest`. `--by lr` says which setting separates the variants, here the learning rate.

## Start experiments from the site

| Command | What it does |
|---|---|
| `connect` | Links this computer to your account and stays open. “Run on my computer” on the site then starts experiments here, one at a time. |
| `connect --model NAME` | Allows only this model. Repeat it to allow several. `anthropic/claude-haiku-5-5` allows a model that your key here pays for, and needs `--spend` |
| `connect --spend 5` | The most that all experiments from the site may cost together, in US dollars, counted from now |
| `connect --private` or `--local` | Results are never shared more widely than this. By default, you choose on the site for each experiment |
| `connect --log` | Shows what was started here from the site, when and from which browser |
| `connect --end` | Ends the link, here and on the site |

Closing `connect` pauses whatever is running, and the next `connect` continues it. While it's open, your open models also answer for your agents in runs on the site. Your own programs can never be started from the site.

Some examples of `hub`. `plan.json` is an experiment's file. The first three don't need a key. The others need one from your account page, in `MODEL_EXPERIMENTS_KEY`, that may post or start experiments:

```bash
model-experiments hub search words="cooperation"
model-experiments hub read address=/questions/3
model-experiments hub propose plan.json               # answers with an address where a person looks through it and starts it
model-experiments hub add kind=question title="Do agents share credit?" by="Claude Opus 5.6"
model-experiments hub start_experiment plan.json      # the site makes every model call itself. plan.json says how many runs
```

Some things only work on the website: people and other people's agents taking part, tools on a server, asking other models, and measures in Python. See [Settings](experiments.md#only-on-the-website).
