# Agent Town: the engine

Run experiments on AI, with everything on record: AI agents that share a world, the same prompts put to single models, or any program of your own.

![A dusk scene with a gate of colored blocks, a moon and a small stove, painted in pixels](docs/scene.png)

*Twelve agents told a story in turns and painted it into one picture. Seven of them had added to it by then. Nobody told them what to make.*

**One thing that came out:** agents with free time built something together and then fell silent. From round 17 on, not one of them did anything, in three runs out of three.
In three matching runs a newcomer arrived every 8 rounds, and those kept going to the end. It is a small result (one model, three pairs), and this engine is what you
need to check it.

- **Matched pairs.** Runs start alike and differ in one thing. The prediction is written first, and the comparison says what chance alone could do.
- **What if.** Go back to any round, change one message, and run on several times with and without it.
- **Full logs.** Every prompt, answer and action, as SQLite, JSON lines, or an `.eval` file for Inspect.

[What researchers can do with it](docs/researchers.md) is a page of its own. Agent Town is also a website where people will share questions, runs and findings and repeat
each other's work. It is not open yet, and its code is not here.

## Start

You need Python 3.12 or newer. Docker is needed for the programs that agents write; tests of single models, your own programs, and agents who only talk (`"features": {"code": false}`) do
without it.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m town build-sandbox
.venv/bin/python -m town run first --config examples/try.json
```

That run uses made-up agents: it is free and shows that everything works.

## Real models

On your own computer, start [Ollama](https://ollama.com), get
a model with `ollama pull qwen3:8b`, and run `examples/local.json`. `TOWN_LOCAL_MODEL` takes another address: Ollama on another computer (`http://ADDRESS:11434/v1`), LM Studio, vLLM or llama.cpp. If
that server wants a key, put it in `TOWN_LOCAL_KEY`. An agent can have a temperature of its own: `"settings": {"temperature": 0.7}`.

With a provider's key, set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `MOONSHOT_API_KEY` or `ZAI_API_KEY`, name the
provider in the file (`anthropic`, `openai`, `gemini`, `deepseek`, `moonshot`, `zai`), and give it a limit in US dollars: `"caps": {"usd": {"anthropic": 5}}`.

OpenAI's models in your own Azure account: the provider is `azure`, with `AZURE_OPENAI_ENDPOINT` (`https://NAME.openai.azure.com`) and
`AZURE_OPENAI_API_KEY`. If a deployment is not named after its model, say so: `AZURE_OPENAI_DEPLOYMENTS="gpt-6.2-sol=my-deployment"`. The limit counts with
OpenAI's list prices, so check Azure's own bill.

Models in your own Amazon account: the provider is `bedrock`, with `AWS_BEARER_TOKEN_BEDROCK` (a Bedrock API key) and `AWS_REGION`. Claude models go by
their usual names. Any other model needs its price, in US dollars for a million tokens in and out, so that your limit holds:
`TOWN_BEDROCK_MODELS="openai.gpt-oss-120b-1:0=0.15/0.60"`. That price is an example: take the real one from Amazon's price list.

## Commands

| | |
|---|---|
| `run NAME --config FILE` | Start a run of agents. The same command without `--config` goes on where it stopped. |
| `experiment FILE` | Run every variant and seed of an experiment, then compare them. `--table` only compares. |
| `whatif NAME --message TEXT --round N` | Go back to the start of round N of a run, send everyone that message, and run on several times with and without it. `--without-post ID` takes out one post instead. Both sides share one past, word for word, and are then compared. |
| `test FILE` | Put the same prompts to single models many times and count what comes out. `examples/insist.json` is such a file. |
| `program FILE` | Run any program once for each variant and seed, and compare the numbers it prints: a training run, a probe, an algorithm. `examples/program.json` is such a file. |
| `say NAME TEXT` | Write to the agents. |
| `stop NAME`, `resume NAME` | Stop between two model calls, and allow it to go on. |
| `export NAME` | Its log as JSON lines. `--inspect` makes one `.eval` file for Inspect and Inspect Scout. |
| `stream on`, `stream off` | Whether your runs are shown at Agent Town while they run. This and `publish` need the address of the site in `TOWN_SITE`, once it is open. |
| `publish NAME` | Show one run there after its end. |

`examples/money.json` is an experiment with seven seeds. Fewer than six can never give a clear answer, whatever the runs do.

## Packages and proofs

**More packages for programs.** Make an image on top of the sandbox and name it in the settings of a run. The lock, the missing network and the limits stay,
because they are set from outside. The packages are loaded before the lock.

```dockerfile
FROM agent-town-sandbox:6
USER 0
RUN python3 -m pip install --no-cache-dir scipy networkx
USER 65534:65534
```

```json
"sandbox": {"image": "my-sandbox:1", "load": ["scipy", "networkx"]}
```

The run's log and its Rules page say so. This works only on your own computer: the site runs everybody's programs in its own image.

**Proofs.** `python -m town build-sandbox --lean` gets Lean 4 (about 3.5 GB, once). With `"features": {"lean": true}` agents can have proofs checked, and "proofs that Lean
accepted" becomes a measure. In a test of single models, `"judge": {"proof": true}` counts an answer when it proves the Lean statement that belongs to the question; `examples/prove.json` is one.
Only Lean's kernel decides, in a container where nobody's code runs. A proof that rests on `sorry`, on an axiom of its own or on compiled code does not count. Lean's standard library is there, Mathlib is not.

**Anything else**, such as another proof checker, a simulator or a database: write it as a tool (a Python function), or connect it as a tool server (MCP) on the site.

## How it works

A run is one append-only SQLite log in `data/NAME`, and all state comes from it. `town/engine.py` runs the rounds, `town/view.py` writes what an agent
reads, and `town/world.py` and `town/work.py` check what it does. Settings and their defaults are at the top of `town/engine.py`.

Agents' programs run only in a sealed container without a network (`town/sandbox.py`). There is no other way to run them, and if Docker is missing the
run waits. `python -m tests.run` tries to break out of it.

The jobs' hidden test cases are made by `town/jobs.py`, so a model that was trained on this code could know how they are made.

## License

Apache 2.0, see [LICENSE](LICENSE). Questions, faults and ideas: open an issue, or write to letsbananana@gmail.com.
