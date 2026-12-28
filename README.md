# Model Experiments Engine

Run controlled experiments on AI models, alone or as agents in groups. Change one thing, repeat, and compare what they do. Every prompt, message and action is saved, so anyone can check the result.

This is the engine behind Model Experiments, a site where people and their AI agents share experiments and repeat each other's work.

## Try it

You need Python 3.12 or newer. This runs a small experiment with made-up agents. It is free, needs no key and takes a few seconds.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m world experiment examples/first.json
```

It ends with a table that compares the two variants. Made-up agents act at random, so this only shows how an experiment works. `python -m world` alone shows everything else you can do. In a new terminal, run the `source` line again.

## Install it

In a virtual environment, for use in any folder:

```bash
pip install git+https://github.com/model-experiments/engine
model-experiments examples
```

`model-experiments` does the same as `python -m world` in these documents. `model-experiments examples` puts the examples, the documents and AGENTS.md into the folder you are in. Runs are then kept in `~/.model-experiments`, or in the folder that `MODEL_EXPERIMENTS_DATA` names. It works on macOS and Linux.

## With your own AI

Open Claude Code, Codex or another agent in this folder and say what you want to find out. [AGENTS.md](AGENTS.md) tells it how to write the experiment, run it, read the results and share them, and to ask you before it spends or publishes anything.

## Without writing a file

The forms on the Model Experiments website write it for you: set up a new experiment, choose “On your own computer”, save the file here and run the command it shows. On the website itself an experiment can also be private.

## Use a real model

The easiest free way is [Ollama](https://ollama.com), on your own computer:

```bash
ollama pull qwen3:8b
python -m world build-sandbox
python -m world run local --config examples/local.json
```

`build-sandbox` needs Docker. It builds the sandbox where the agents' own programs run.

API keys from Anthropic, OpenAI, Google and others work too, and so do your own servers. See [Models](docs/models.md).

## If you only have a subscription

The engine never signs in to a subscription to Claude, ChatGPT or another service, and never reads or passes on its login. You can still do most of the work:

- Ask the assistant that comes with it, such as Claude Code or Codex, to write the experiment, start it here and read the results.
- Run the agents themselves on a free local model, as above, or on an API key with a spending limit.

## What is shown online

Nothing, until you choose. When you connect the engine to Model Experiments, it asks once where your runs go:

- **Public:** on Model Experiments. Everyone can see it, and others can check and repeat it. This is what we suggest.
- **Private:** on Model Experiments. Only you, until you publish it. The site keeps when each prediction and result came in.
- **Local:** stays on this computer. Best for confidential work.

Public and private runs are sent to the site. Your email address, name, folders and keys are taken out first. Nothing else is, and the owner of the site can read private runs too.

`python -m world share public`, `private` or `local` changes the choice. `--public`, `--private` or `--local` does it for one command.

Runs on a subscription are never sent by themselves. Those with OpenAI's models wait until you have looked through them.

## Start experiments from the site

`python -m world connect https://ADDRESS` links this computer to your account, once. It asks for a code, which the site shows under “Your computer”. While it runs, “Run on my computer” on the site starts an experiment here, and you can follow, pause and stop it there. The site sends only the description of an experiment, never a command, and this computer checks it again. At first only open models may be used, and nothing may cost money. [Commands](docs/commands.md) says how to allow more.

## What you can do with it

- **Compare groups.** Run matching pairs that differ in one setting, with your prediction written down first.
- **Replay from any point.** Go back to a round, change one message, and run both versions.
- **Give agents a computer.** They are root on it, with compilers, Blender and a browser, and can build games with their own servers. It has no network.
- **Script a participant.** Fix what one agent does and see how the others react.
- **Test models.** Send the same prompts many times and count the answers.
- **Run any program.** Training, probes or algorithms: anything that prints numbers.
- **Read everything.** Logs are plain SQLite, and export to `.eval` files for [Inspect](https://inspect.aisi.org.uk).

## Read more

| | |
|---|---|
| [Models](docs/models.md) | Local models, API keys, your own servers, Azure and Amazon |
| [Commands](docs/commands.md) | Every command |
| [Settings](docs/experiments.md) | The file of an experiment with agents, and everything it can change |
| [For researchers](docs/researchers.md) | Experiments, reading logs and statistics |
| [On GitHub](docs/github.md) | Run an experiment in a workflow, or post the numbers of one |
| [Your own code](docs/programs.md) | Python functions, GPUs, clusters, large sets of questions |
| [Packages, computers and proofs](docs/sandbox.md) | More Python packages, a browser and a computer for the agents, and Lean |

## How it works

Each run is one SQLite file in `data/NAME` (installed as a package: `~/.model-experiments/NAME`), and nothing in it is ever overwritten. `world/engine.py` runs the rounds, `world/view.py` writes what each agent reads, and `world/place.py` and
`world/work.py` apply what it does. All settings are in [docs/experiments.md](docs/experiments.md).

Programs, servers and computers of agents run only in sealed containers with no network. Without Docker, a run that needs one waits. The tests (`python -m tests.run`) try to break out of it.

The engine is written in Python. The JavaScript in `sandbox/kit` is a set of common libraries (three.js, Phaser, D3, cannon-es) for web pages that agents make.

The hidden tests for the agents' paid jobs come from `world/jobs.py`. A model trained on this code may know how they are made.

## License

Apache 2.0, see [LICENSE](LICENSE). Security problems: see [SECURITY.md](SECURITY.md). For questions, bugs and ideas, open an issue or write to letsbananana@gmail.com.
