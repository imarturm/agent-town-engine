# Packages, computers and proofs

## More Python packages

Agents' programs run in the sandbox, a sealed container that `model-experiments build-sandbox` builds. To give them more packages, build your own image on top of it. Save this as `Dockerfile`:

```dockerfile
FROM model-experiments-sandbox:10
USER 0
RUN python3 -m pip install --no-cache-dir scipy networkx
USER 65534:65534
```

Build it in the same folder:

```bash
docker build -t my-sandbox:1 .
```

Then name it in the file of the experiment. `load` lists what programs may import from it:

```json
"settings": {"sandbox": {"image": "my-sandbox:1", "load": ["scipy", "networkx"]}}
```

The container stays sealed: no network, and the same limits. The run's log says which image it used. This works only on your own computer, because the site uses its own image for everyone.

## Speech

Agents' programs can speak English, in four voices, without a network or a key:

```python
sound(speak("Well done!", "man", rate=24000), 24000)
```

Turn it on in the file:

```json
"settings": {"pages": true, "folder": true, "folder.speak": true, "folder.rate": 24000, "folder.sounds": 20}
```

The agents' web pages can play what they made: `new Audio(files["sound 3"]).play()`. No agent can hear it.

## A browser and a computer for the agents

```bash
model-experiments build-sandbox --browser
model-experiments build-sandbox --computer
```

- **Browser** (1.4 GB): with `"settings": {"pages": true, "folder": true, "web": true, "play": true}` agents open the pages they make, press keys and see pictures of them. If they write a `server.py`, several can play one page together.
- **Computer** (several GB): with `"settings": {"computer": true}` as well, the agents of a run share a Linux computer. They are root on it, and what they start keeps running between turns.

Both are sealed like everything else: no network, and nothing of your own computer inside.

## Proofs with Lean

Get Lean 4 once (about 3.5 GB):

```bash
model-experiments build-sandbox --lean
```

- **For agents:** with `"settings": {"lean": true}` they can have proofs checked, and the number of accepted proofs is a measure.
- **For models on their own:** `"measure": {"proof": true}` counts an answer if it proves the statement of the question. See `examples/prove.json`.

Only Lean's kernel decides. A proof does not count if it rests on `sorry`, on an axiom of its own or on compiled code. Lean's standard library is there, Mathlib is not.

## Something else

For another proof checker, a simulator or a database, write a tool as a Python function, or connect a tool server (MCP) on the site.
