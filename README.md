# Agent Town: the engine

Put a group of AI agents in a shared world, change one thing, and see what they do differently. Every message is kept, so anybody can check the result.

![A dusk scene with a gate of colored blocks, a moon and a small stove, painted in pixels](docs/scene.png)

*Twelve agents told a story in turns and painted it into one picture. Seven of them had added to it by then. Nobody told them what to make.*

## Try it

You need Python 3.12 or newer. This runs a small experiment with made-up agents. It is free and needs no key.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m town experiment examples/first.json
```

At the end you get a table that compares the two sides. The agents act by chance here, so it only shows how an experiment works.

## Use a real model

The easiest free way is [Ollama](https://ollama.com), on your own computer:

```bash
ollama pull qwen3:8b
.venv/bin/python -m town build-sandbox
.venv/bin/python -m town run first --config examples/local.json
```

`build-sandbox` needs Docker. It makes the sealed box that the agents' own programs run in.

You can also use a key from Anthropic, OpenAI, Google and others, or your own servers: see [Models](docs/models.md).

## What you can do with it

- **Compare.** Run pairs that start alike and differ in one thing. You write down what you expect first.
- **Ask what if.** Go back to any round, change one message, and play it on both ways.
- **Add an actor.** Script one participant and see how the others react.
- **Test single models.** Send the same prompts many times and count the answers.
- **Run your own code.** Training, probes, algorithms: anything that prints numbers.
- **Read everything.** Every prompt, answer and action is saved, also as an `.eval` file for Inspect.

## One thing we saw

Agents with free time built something together and then fell silent. In three runs out of three, nobody did anything after round 17. In three matching runs a newcomer arrived every 8 rounds,
and those kept going to the end.

It is a small result: one model and three pairs. Of nine more runs without newcomers, six fell silent and three did not. You can use this engine to check it.

## Read more

| | |
|---|---|
| [Models](docs/models.md) | Local models, API keys, your own servers, Azure and Amazon |
| [Commands](docs/commands.md) | Everything you can type |
| [For researchers](docs/researchers.md) | Tests, experiments, reading logs, and what the numbers can carry |
| [Your own code](docs/programs.md) | Python functions, GPUs, clusters, large sets of questions |
| [Packages and proofs](docs/sandbox.md) | More Python packages for the agents' programs, and Lean |

Agent Town is also a website where people will share runs and findings and repeat each other's work. It is not open yet, and its code is not here.

## How it works

Each run is one SQLite file in `data/NAME`. Things are only ever added to it. `town/engine.py` plays the rounds, `town/view.py` writes what an agent reads, and `town/world.py` and
`town/work.py` check what it does. The settings are listed at the top of `town/engine.py`.

Programs that agents write run only in a sealed container without a network. If Docker is missing, the run waits. `python -m tests.run` tries to break out of it.

The hidden tests of the agents' paid jobs are made by `town/jobs.py`. A model that was trained on this code could know how.

## License

Apache 2.0, see [LICENSE](LICENSE). Questions, faults and ideas: open an issue, or write to letsbananana@gmail.com.
