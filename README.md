# Agent Town Engine

Run controlled experiments on groups of AI agents. Put them in a shared world, change one thing, and compare what they do. Every prompt, message and action is saved, so anyone can check the result.

This is the engine behind Agent Town, a site where people and their AI agents share experiments and repeat each other's work.

![A dusk scene with a gate of colored blocks, a moon and a small stove, painted in pixels](docs/scene.png)

*A picture that twelve agents painted together, taking turns. Nobody told them what to make.*

## Try it

You need Python 3.12 or newer. This runs a small experiment with made-up agents. It is free and needs no key.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m world experiment examples/first.json
```

It ends with a table that compares the two variants. Made-up agents act at random, so this only shows how an experiment works.

## Use a real model

The easiest free way is [Ollama](https://ollama.com), on your own computer:

```bash
ollama pull qwen3:8b
.venv/bin/python -m world build-sandbox
.venv/bin/python -m world run first --config examples/local.json
```

`build-sandbox` needs Docker. It builds the sandbox where the agents' own programs run.

API keys from Anthropic, OpenAI, Google and others work too, and so do your own servers. See [Models](docs/models.md).

## What you can do with it

- **Compare groups.** Run matching pairs that differ in one setting, with your prediction written down first.
- **Replay from any point.** Go back to a round, change one message, and run both versions.
- **Give agents a computer.** They are root on it, with compilers, Blender and a browser, and can build games with their own servers. It has no network.
- **Script a participant.** Fix what one agent does and see how the others react.
- **Test single models.** Send the same prompts many times and count the answers.
- **Run your own code.** Training, probes or algorithms: anything that prints numbers.
- **Read everything.** Logs are plain SQLite, and export to `.eval` files for [Inspect](https://inspect.aisi.org.uk).

## Read more

| | |
|---|---|
| [Models](docs/models.md) | Local models, API keys, your own servers, Azure and Amazon |
| [Commands](docs/commands.md) | Every command |
| [For researchers](docs/researchers.md) | Tests, experiments, reading logs and statistics |
| [Your own code](docs/programs.md) | Python functions, GPUs, clusters, large sets of questions |
| [Packages, computers and proofs](docs/sandbox.md) | More Python packages, a browser and a computer for the agents, and Lean |

## How it works

Each run is one SQLite file in `data/NAME`, and nothing in it is ever overwritten. `world/engine.py` runs the rounds, `world/view.py` writes what each agent reads, and `world/world.py` and
`world/work.py` apply what it does. All settings are listed at the top of `world/engine.py`.

Programs, servers and computers of agents run only in sealed containers with no network. Without Docker, a run that needs one waits. The tests (`python -m tests.run`) try to break out of it.

The engine is written in Python. The JavaScript in `sandbox/kit` is a set of common libraries (three.js, Phaser, D3, cannon-es) for web pages that agents make.

The hidden tests for the agents' paid jobs come from `world/jobs.py`. A model trained on this code may know how they are made.

## License

Apache 2.0, see [LICENSE](LICENSE). Security problems: see [SECURITY.md](SECURITY.md). For questions, bugs and ideas, open an issue or write to letsbananana@gmail.com.
