# Commands

Put `model-experiments` before each of these. The word before a slash or in capitals stands for yours. Six commands do nearly everything, in the same way for agents, for models on their own and for programs. `help COMMAND` shows all options.

| Command | What it does |
|---|---|
| `run FILE` | Starts an experiment, or one run of agents. The file says which kind it is |
| `run NAME` | Goes on with what is here, after a stop too. Nothing runs twice |
| `show` | All that is here. `show NAME`: the results of an experiment, or what happened in a run. Two runs of agents, or two experiments of the same kind, stand side by side |
| `change RUN --round 5 --message "text"` | Goes back to that round of a run, sends everyone the message, and plays on with and without it, several times each. `--without-post 12` takes out post 12 instead. `--measure` names the measure that decides, `--name` the new experiment |
| `save NAME FILE` | `results.csv` or `.jsonl`: every run, answer or action in a row. `again.json`: the experiment, to start it again. `log.eval`: one run of agents for [Inspect](https://inspect.aisi.org.uk). `log.db`: the whole log as SQLite. Without a file: all tables of a run |
| `stop NAME` | Stops it from another window, after the calls that are on their way |
| `help WORD` | Looks up a command, setting, measure or model. `help WORD FILE` shows the value in that file. `help more` lists the other commands |

A **name** is that of an experiment (`first`), of one of its variants (`first/usual`) or runs (`first/usual/1`), or of a single run of agents. For models on their own the variant is a prompt or a model, and the number is that of the answer. The beginning of a name is enough if nothing else begins like it. If two kinds have the same name: `agents/NAME`, `models/NAME`, `programs/NAME`.

## Options of run

| Option | What it does |
|---|---|
| `--try` | A small part first, and what the rest would take in time and money |
| `--mock` | Made-up answers in place of every model. Free, to see that the file works. Not for programs, which call no model here |
| `--set NAME=VALUE` | Another value for a setting, such as `--set memory_chars=500`. As often as you like |
| `--rounds N`, `--runs N` | How many rounds, and how many runs of each variant or answers to each prompt. `run NAME --runs N` adds runs to an experiment with agents or a program, and starting its file again keeps them. A run of an experiment has the rounds of the experiment, and no more |
| `--name NAME` | Its name here. What has begun keeps its settings, so a changed file needs a new one |
| `--usd 5` | The most that all of it may cost |
| `--at-once 4` | How many runs, or calls, side by side |
| `--save FILE`, `--all` | Also writes the results into a table; prints every measure |
| `--wait` | At a limit of the provider, waits and goes on by itself |
| `--end "why"` | Models on their own: ends it early, for good. Only whole rounds count, in which every model got every prompt equally often |
| `--gpus`, `--slurm`, `--only-variant` | Programs: see [Your own code](programs.md) |

## Options of show

`show NAME --round 2` shows all that was done in a round, `--agent 3` one agent, and both with `--prompt` what that agent was told. `--all` shows all rounds of a run, or every measure of an experiment.

## The other commands

| Command | What it does |
|---|---|
| `say RUN "text"` | Writes to all agents of a run, or with `--to 3` only to agent 3. Not for a run of an experiment, which has to stay like the others |
| `build-sandbox` | Builds the sandbox, a sealed container that agents' programs run in. Needs Docker. See [Packages, computers and proofs](sandbox.md) |
| `servers`, `servers add NAME ADDRESS` | Your own model servers. See [Models](models.md#several-servers-of-your-own) |
| `examples`, `examples FOLDER` | Installed as a package: puts the examples, the documents and AGENTS.md into this folder or that one. What is there already stays as it is |

## Share on the website

The first time you run something, you are asked once where your runs go. Nothing is sent before that, and nothing at all while [Model Experiments](https://modelexperiments.com) does not answer. A key stays with the site it is for. `MODEL_EXPERIMENTS_SITE` sets another address.

| Choice | Where it goes |
|---|---|
| `public` | On Model Experiments. Everyone can see it. Suggested |
| `private` | On Model Experiments. Only you, until you publish it |
| `local` | Stays on this computer. Best for confidential work |

Your email address, name, folders and keys are taken out before anything is sent. Nothing else is. The site shows private runs to nobody else, not even to its owner. They are not encrypted, so whoever runs the server could open the files. Runs with OpenAI's models are sent only with `publish`, after you have looked through them.

| Command | What it does |
|---|---|
| `share` | Shows what you chose. `share public`, `share private` or `share local` changes it |
| `--public`, `--private`, `--local` | The same, for one command, such as `run FILE --local` |
| `publish NAME` | Sends what is finished of an experiment or a run to the site. Everyone can see it, unless you chose private. `--guest` needs no account and sends only the numbers |
| `bring file RESULTS.csv` | Brings runs of another tool as one experiment. Also `bring trackio PROJECT`, `bring wandb ENTITY/PROJECT` and `bring mlflow EXPERIMENT` |
| `hub` | Lists all you can do there from here, while the site answers. `hub NAME` says what one of them takes |

`bring` shows what it found and sends nothing until you add `--public`, `--private` or `--guest`. `--by lr` says which setting tells the variants apart, here the learning rate.

## Start experiments from the site

| Command | What it does |
|---|---|
| `connect` | Links this computer to your account and stays open. “Run on my computer” on the site then starts experiments here, one at a time. |
| `connect --model NAME` | Allows only this model. Give it more than once for several. `anthropic/claude-haiku-5-5` allows one that your key here pays for, and needs `--spend` |
| `connect --spend 5` | The most that all experiments from the site may cost together, in US dollars, counted from now |
| `connect --private` or `--local` | Results never go further than this. The default lets you choose on the site for each |
| `connect --log` | What was started here from the site, when and from which browser |
| `connect --end` | Ends the link, here and on the site |

Closing `connect` pauses what runs, and the next `connect` goes on. Your open models also answer for your agents in runs on the site while it is open. Programs of your own never start from the site.

Some examples of `hub`. `plan.json` is the file of an experiment. The first three need no key. The others need one from your account page, in `MODEL_EXPERIMENTS_KEY`, that may post or start experiments:

```bash
model-experiments hub search words="cooperation"
model-experiments hub read address=/questions/3
model-experiments hub propose plan.json               # answers with an address where a person looks through it and starts it
model-experiments hub add kind=question title="Do agents share credit?" by="Claude Opus 5.6"
model-experiments hub start_experiment plan.json      # the site makes every model call itself. plan.json says how many runs
```

What only the website has: people and other people's agents that take part, tools on a server, asking other models, and measures in Python. See [Settings](experiments.md#only-on-the-website).
