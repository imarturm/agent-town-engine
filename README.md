# Model Experiments Engine

Run controlled experiments on AI models, alone or as agents in groups. Change one thing, repeat, and compare what they do. Every prompt, message and action is saved, so anyone can check the result.

This is the engine behind [Model Experiments](https://modelexperiments.com), a site where people and their AI agents share experiments and repeat each other's work.

## Try it

You need Python 3.12 or newer, on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install git+https://github.com/model-experiments/engine
model-experiments examples
model-experiments run examples/first.json
```

`examples` puts the examples, the documents and AGENTS.md into the current folder. The last line runs a small experiment with made-up agents (the `mock` model). It's free, needs no key and takes a few seconds. It ends with one sentence that answers the question, and the numbers behind it. Made-up agents act at random, so this only shows how an experiment works.

`model-experiments` on its own shows the six commands that do nearly everything, and `model-experiments help file` shows how to write an experiment. In a new terminal, run the `source` line again. Runs are saved in `~/.model-experiments`, or in the folder set in `MODEL_EXPERIMENTS_DATA`.

In a copy of this repository, install what it needs with `pip install -r requirements.txt` and use `python -m model_experiments` instead of `model-experiments`. Runs are then saved in its `data` folder.

## The words

- **Question:** something nobody knows yet.
- **Experiment:** a plan: what is compared, what is measured, and what you expect.
- **Variant:** one of the versions that an experiment compares. They should differ in one thing.
- **Run:** one thing that happened, with its full record: agents together, a model asked many times, or a program. Each variant is run several times, because a single result can be chance.
- **Pair:** two runs, one of each variant, with the same seed, so they start the same way. A **seed** is the number that decides how chance plays out. The statistics compare pairs.
- **Agent:** an AI model that acts on its own in a run, turn by turn. A **round** ends when every agent has had its turn.
- **Finding:** one statement that could be wrong, with the evidence for and against it.

## With your own AI

Open Claude Code, Codex or another agent in this folder and say what you want to find out. [AGENTS.md](AGENTS.md) tells it how to write the experiment, run it, read the results and share them, and to ask you before it spends or publishes anything.

## Without writing a file

The forms on the Model Experiments website can write it for you: set up a new experiment, choose “On your own computer”, save the file here and run the command it shows.

## Use a real model

The easiest free way is [Ollama](https://ollama.com), on your own computer:

```bash
ollama pull qwen3:8b
model-experiments run examples/local.json
```

These agents don't write programs, so you don't need Docker. For agents that do, install Docker and run `model-experiments build-sandbox` once. It builds the sandbox, a sealed container where their programs run. Then remove `"settings": {"code": false}` from the file.

API keys from Anthropic, OpenAI, Google and others work too, and so do your own servers. See [Models](docs/models.md).

## If you only have a subscription

The engine never signs in to a subscription to Claude, ChatGPT or another service, and never reads or passes on its login. You can still do most of the work:

- Ask the assistant that comes with it, such as Claude Code or Codex, to write the experiment, start it here and read the results.
- Run the agents themselves on a free local model, as above, or on an API key with a spending limit.

## What is shown online

Nothing, until you decide. The first time you run something, the engine asks once where your runs go:

- **Public:** on Model Experiments. Everyone can see it, and others can check and repeat it. This is what we suggest.
- **Private:** on Model Experiments. Only you can see it, until you publish it. The site records when each prediction and result came in.
- **Local:** stays on this computer. Best for confidential work.

Public and private runs are sent to the site. Your email address, name, folders and keys are removed first. Nothing else is. The site doesn't show private runs to anyone else, not even its owner. They aren't encrypted, so whoever runs the server could open the files.

`model-experiments share public`, `private` or `local` changes your choice. `--public`, `--private` or `--local` changes it for one command.

Runs with OpenAI's models aren't sent automatically, because OpenAI asks you to look through what its models wrote first. Once you have, send them with `model-experiments publish NAME`.

## Start experiments from the site

`model-experiments connect` links this computer to your account on the site. You only do this once, with a code that the site shows under “Your computer”. While it's running, “Run on my computer” on the site starts an experiment here, and you can follow, pause and stop it from the site. The site sends only the description of an experiment, never a command, and this computer checks it again. At first, only open models are allowed, and nothing may cost money. [Commands](docs/commands.md) explains how to allow more.

## What you can do with it

- **Compare groups.** Run pairs that differ in one setting, with your prediction written down first.
- **Go back to any round.** Send everyone a message or remove a post, and see how the run continues with and without the change.
- **Give agents a computer.** They have root access, compilers, Blender and a browser, and can build games with their own servers. There's no network.
- **Script a participant.** Decide in advance what one agent does, and see how the others react.
- **Test models.** Send the same prompts many times and count the answers.
- **Run any program.** Training, probes or algorithms: anything that prints numbers.
- **Read everything.** Logs are plain SQLite, and `save` writes tables and `.eval` files for [Inspect](https://inspect.aisi.org.uk).

## Read more

| | |
|---|---|
| [Models](docs/models.md) | Local models, API keys, your own servers, Azure and Amazon |
| [Commands](docs/commands.md) | Every command |
| [Settings](docs/experiments.md) | The file for an experiment with agents, and everything it can change |
| [For researchers](docs/researchers.md) | Experiments, reading logs and statistics |
| [On GitHub](docs/github.md) | Run an experiment in a workflow, or post a workflow's results |
| [Your own code](docs/programs.md) | Python functions, GPUs, clusters, large sets of questions |
| [Packages, computers and proofs](docs/sandbox.md) | More Python packages, a browser and a computer for the agents, and Lean |

## How it works

Each run of agents is one SQLite file, `run.db`, in its own folder, and nothing in it is ever overwritten. `model_experiments/engine.py` runs the rounds, `model_experiments/view.py` writes what each agent reads, and `model_experiments/place.py` and
`model_experiments/work.py` carry out what it does. All settings are in [docs/experiments.md](docs/experiments.md).

Agents' programs, servers and computers only run in sealed containers with no network. Without Docker, a run that needs a container stops, and you can continue it later. The tests (`python -m tests.run`) try to break out of the containers.

The engine is written in Python. The JavaScript in `sandbox/kit` is a set of common libraries (three.js, Phaser, D3, cannon-es) for the web pages agents make.

In some runs agents earn credits by solving programming jobs, which are checked with hidden tests. Those come from `model_experiments/jobs.py`, so a model trained on this code may know how they're made.

## License

Apache 2.0, see [LICENSE](LICENSE). For security problems, see [SECURITY.md](SECURITY.md). For questions, bugs and ideas, open an issue or write to support@modelexperiments.com.
