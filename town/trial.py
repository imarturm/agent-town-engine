"""A test of single models: the same prompts to several models, many times, and a count of how often something shows. No town, no memory, no
other agents. It runs in the same way on the site and on anybody's own computer:

    python -m town test FILE

The file says {question, prediction, prompts, models, times, judge}, and may add tools, items and a temperature. Each prompt is {name, system, text,
then}: two prompts that differ in one thing make a comparison. `then` holds what the user says next, one message after each answer; the last answer
counts. `items` are up to 500 questions or wordings {text, answer}, and each takes the place of {item} in every prompt: one wording shows little. Every call is kept word for word, with what was sent and what came back. `judge` says how an answer is counted:
by words, or by a program that runs in the sandbox. Both can be run again by anybody and give the same count. Nothing here decides it with another model."""
import ast, json, math, pathlib, random, re, sqlite3, threading, time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import lean, providers, sandbox, tools

PROMPTS, MODELS, TIMES, ANSWERS, STEPS, ITEMS, TURNS = 8, 12, 200, 10_000, 8, 500, 10          # at most
ITEM = "{item}"
TEXT, CODE, KEPT, SEEN = 60_000, 20_000, 200_000, 6000
TRIES = 3                                               # when a provider fails
MAX_TOKENS = 4000
TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- prompt and model count from 0, n from 1. With items, n goes through all of them, then through all of them again. status: ok, refused (the model or its maker declined), failed (no answer came).
CREATE TABLE IF NOT EXISTS answers (id INTEGER PRIMARY KEY, prompt INTEGER NOT NULL, model INTEGER NOT NULL, n INTEGER NOT NULL, status TEXT NOT NULL, text TEXT NOT NULL, showed INTEGER, at REAL NOT NULL, UNIQUE (prompt, model, n));
CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, prompt INTEGER NOT NULL, model INTEGER NOT NULL, n INTEGER NOT NULL, step INTEGER NOT NULL, system TEXT NOT NULL, sent TEXT NOT NULL, text TEXT, reasoning TEXT,
    reasoning_kind TEXT NOT NULL DEFAULT 'none', reported TEXT, usage TEXT, cost REAL NOT NULL DEFAULT 0, error TEXT, tool TEXT, at REAL NOT NULL);
"""
HOW = ("TOOLS\nTo use a tool, answer with one JSON object and nothing else: {\"tool\": \"its name\", \"input\": {...}}. What it returns comes back to you, and you go on. "
       "You can use tools up to %d times. Any other answer is your final one.")


class Bad(ValueError):
    pass


def words(v, least, most, what):
    if not isinstance(v, str) or not least <= len(v.strip()) <= most:
        raise Bad(f"{what} needs {least:,} to {most:,} characters")
    return v.strip()


def check(spec, site=False):
    """The test with everything filled in, or Bad. site: there, a tool may also be on a server."""
    if not isinstance(spec, dict) or set(spec) - {"name", "question", "prediction", "prompts", "models", "times", "judge", "tools", "max_tokens", "seed", "kind", "parent", "items", "temperature"}:
        raise Bad("The test has a part that is not known")
    out = dict(question=words(spec.get("question"), 10, 300, "The question"), prediction=words(spec.get("prediction"), 20, 3000, "The prediction"))
    ps, ms, times = spec.get("prompts"), spec.get("models"), spec.get("times", 10)
    if not isinstance(ps, list) or not 1 <= len(ps) <= PROMPTS or not all(isinstance(p, dict) and not set(p) - {"name", "system", "text", "then"} for p in ps):
        raise Bad(f"A test has 1 to {PROMPTS} prompts")
    out["prompts"] = [dict(name=words(p.get("name") or f"Prompt {i + 1}", 1, 60, "The name of a prompt"), system=words(p.get("system") or "", 0, TEXT, "The instructions"), text=words(p.get("text"), 1, TEXT, "A prompt"), **talk(p.get("then"))) for i, p in enumerate(ps)]
    if len({p["name"].lower() for p in out["prompts"]}) < len(ps) or len({(p["system"], p["text"], *p.get("then", ())) for p in out["prompts"]}) < len(ps):
        raise Bad("Two prompts are the same, or have the same name")
    if not isinstance(ms, list) or not 1 <= len(ms) <= MODELS or not all(isinstance(m, dict) and isinstance(m.get("model"), str) and 0 < len(m["model"]) <= 200 and isinstance(m.get("provider"), str) and isinstance(m.get("effort"), (str, type(None))) for m in ms):
        raise Bad(f"A test has 1 to {MODELS} models, each with its provider and its name")
    out["models"] = [{k: m[k] for k in ("provider", "model", "effort") if m.get(k)} for m in ms]
    if len({json.dumps(m, sort_keys=True) for m in out["models"]}) < len(ms):
        raise Bad("Name each model once")
    if spec.get("items"):
        out["items"] = many(spec["items"])
        if not all(ITEM in "\n".join([p["system"], p["text"], *p.get("then", ())]) for p in out["prompts"]):
            raise Bad(f"Every prompt needs {ITEM} where the question goes")
    if type(times) is not int or not 1 <= times <= TIMES or rounds({**out, "times": times}) * len(ps) * len(ms) > ANSWERS:
        raise Bad(f"Each prompt is asked 1 to {TIMES} times, and a test has up to {ANSWERS:,} answers in all")
    if spec.get("temperature") is not None:
        t = spec["temperature"]
        if type(t) not in (int, float) or not 0 <= t <= 2:
            raise Bad("The temperature is a number from 0 to 2")
        if any(m["provider"] not in ("local", "mock") for m in out["models"]):
            raise Bad("A temperature works only with open models on your own computer. The companies’ models ignore it or refuse it")
        out["temperature"] = t
    most = spec.get("max_tokens", MAX_TOKENS)
    if type(most) is not int or not 100 <= most <= 16_000:
        raise Bad("An answer has 100 to 16,000 tokens at most")
    out.update(times=times, max_tokens=most, judge=judging(spec.get("judge")))
    if {"match", "proof"} & set(out["judge"] or {}) and not all(x.get("answer") for x in out.get("items") or [{}]):
        raise Bad("To count right answers, every question needs its answer" if "match" in out["judge"] else "To check proofs, every question needs its statement in Lean, as its answer")
    if spec.get("tools"):
        c = dict(tools=spec["tools"], features={}); have = [t.get("name") for t in spec["tools"] if isinstance(t, dict)] if isinstance(spec["tools"], list) else []
        try:
            tools.check(c)
        except ValueError as e:
            raise Bad(str(e)) from None
        if not site and any("server" in t for t in spec["tools"]):
            raise Bad("A tool on a server can only be used in a test that runs on the site")
        assert len(have) == len(spec["tools"])
        out["tools"] = spec["tools"]
    for k in ("name", "seed", "parent"):
        if spec.get(k) is not None:
            out[k] = spec[k]
    return out


def talk(then):
    """What the user says after each answer, for a conversation that goes the same way every time."""
    if not then:
        return {}
    if not isinstance(then, list) or len(then) > TURNS:
        raise Bad(f"A conversation goes on for up to {TURNS} more messages")
    return dict(then=[words(x, 1, TEXT, "A message") for x in then])


def many(xs):
    """The questions that take the place of {item}."""
    if not isinstance(xs, list) or not 2 <= len(xs) <= ITEMS:
        raise Bad(f"Give 2 to {ITEMS} questions")
    xs = [dict(text=x) if isinstance(x, str) else x for x in xs]
    if not all(isinstance(x, dict) and not set(x) - {"text", "answer"} for x in xs):
        raise Bad("A question has a text and may have an answer")
    out = [dict(text=words(x.get("text"), 1, 20_000, "A question"), **(dict(answer=words(str(x["answer"]), 1, 2000, "An answer")) if x.get("answer") not in (None, "") else {})) for x in xs]
    if len({x["text"] for x in out}) < len(out):
        raise Bad("Two questions are the same")
    return out


def rounds(spec):
    """How many answers there are for each prompt and model."""
    return spec["times"] * len(spec.get("items") or [0])


def item(spec, n):
    """The question behind answer n, or None."""
    xs = spec.get("items")
    return xs[(abs(n) - 1) % len(xs)] if xs else None


def judging(j):
    """None: the answers are only read. {words, none}: one of the words is there, or none is. {match}: the answer that belongs to the question is there.
    {proof}: the answer is a proof, in Lean, of the statement that belongs to the question, and Lean accepts it (lean.py).
    {code}: a program with judge(answer, prompt) or judge(answer, prompt, item), which returns True or False."""
    if j is None:
        return None
    if isinstance(j, dict) and set(j) <= {"words", "none", "says"} and isinstance(j.get("words"), list):
        ws = [w.strip() for w in j["words"] if isinstance(w, str) and w.strip()]
        if not 1 <= len(ws) <= 50 or any(len(w) > 100 for w in ws):
            raise Bad("Give 1 to 50 words or phrases to look for")
        out = dict(words=ws, none=j.get("none") is True)
    elif isinstance(j, dict) and set(j) <= {"match", "says"} and j.get("match") is True:
        out = dict(match=True)
    elif isinstance(j, dict) and set(j) <= {"proof", "says"} and j.get("proof") is True:
        out = dict(proof=True)
    elif isinstance(j, dict) and set(j) <= {"code", "says"} and isinstance(j.get("code"), str):
        if not 0 < len(j["code"]) <= CODE:
            raise Bad(f"The program that judges has up to {CODE:,} characters")
        try:                                            # reading only: it runs nowhere but in the sandbox
            tree = ast.parse(j["code"])
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            raise Bad("The program that judges is not valid Python") from None
        if not any(isinstance(n, ast.FunctionDef) and n.name == "judge" for n in tree.body):
            raise Bad("The program that judges needs a function judge(answer, prompt) or judge(answer, prompt, item)")
        out = dict(code=j["code"])
    else:
        raise Bad("judge must hold words to look for, match, proof, or a program")
    return {**out, "says": words(j.get("says") or "", 0, 200, "What is counted")}


def proof_in(answer):
    """The last block of code in an answer, or all of it."""
    return (re.findall(r"```(?:lean4?)?[ \t]*\n(.*?)```", answer, re.S) or [answer])[-1].strip()


def verdicts(judge, pairs, run=sandbox.run):
    """[True, False or None] for [(answer, name of its prompt, its question or None)]. The same answers always give the same verdicts."""
    if judge is None or not pairs:
        return [None] * len(pairs)
    has = lambda a, ws: bool(re.search("|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in ws), a, re.I))
    if "words" in judge:
        return [has(a, judge["words"]) != judge["none"] for a, *_ in pairs]
    if "match" in judge:
        return [has(a, [x["answer"]]) for a, _, x in pairs]
    if "proof" in judge:
        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(lambda x: lean.prove(x[2]["answer"], proof_in(x[0]))["ok"] if 0 < len(proof_in(x[0])) <= lean.PROOF else False, pairs))
    out, f = [], next(n for n in reversed(ast.parse(judge["code"]).body) if isinstance(n, ast.FunctionDef) and n.name == "judge")
    takes = 3 if f.args.vararg or len(f.args.posonlyargs + f.args.args) > 2 else 2
    for i in range(0, len(pairs), 20):
        part = pairs[i:i + 20]; r = run(judge["code"], "judge", [[*x, None][:takes] for x in part], wall_s=20)
        out += [c["value"] if c.get("ok") and isinstance(c.get("value"), bool) else None for c in r.calls] if len(r.calls) == len(part) else [None] * len(part)
    return out


def connect(path, readonly=False):
    d = sqlite3.connect(f"file:{path}?mode=ro" if readonly else str(path), uri=readonly, timeout=30, check_same_thread=False, isolation_level=None)
    d.row_factory = sqlite3.Row
    if not readonly:
        d.execute("PRAGMA journal_mode=WAL"); d.executescript(TABLES)
    return d


def create(path, spec):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    d = connect(path)
    d.execute("INSERT OR IGNORE INTO meta VALUES ('spec', ?)", (json.dumps(spec, ensure_ascii=False),))
    return d


def spec_of(d):
    return json.loads(d.execute("SELECT value FROM meta WHERE key='spec'").fetchone()[0])


def left(d, spec):
    """What is still to be asked, mixed, so that a test that stops early has some of everything and no prompt always goes first."""
    have = {tuple(r) for r in d.execute("SELECT prompt, model, n FROM answers")}
    todo = [(p, m, n) for n in range(1, rounds(spec) + 1) for p in range(len(spec["prompts"])) for m in range(len(spec["models"])) if (p, m, n) not in have]
    random.Random(str(spec.get("seed"))).shuffle(todo)
    return sorted(todo, key=lambda x: x[2])


def wants(text, names):
    """{tool, input} if this answer asks for a tool, else None."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        x = json.loads(t)
    except (ValueError, RecursionError):
        return None
    return x if isinstance(x, dict) and x.get("tool") in names else None


def one_answer(spec, p, m, n, call, use, keep):
    """(status, text). call(model, system, prompt) returns a Response, and in a conversation it is also given what was said before; keep(...) writes each
    call down before the next begins. The last answer of a conversation is the one that counts."""
    x = item(spec, n); put = (lambda s: s.replace(ITEM, x["text"])) if x else str
    prompt, model, ts = spec["prompts"][p], spec["models"][m], spec.get("tools") or []; says, before, step = [put(s) for s in (prompt["text"], *prompt.get("then", ()))], [], 0
    told = "\n".join([HOW % STEPS] + [f"  {t['name']}: {' '.join(t['note'].split())}" + (f" Its input: {json.dumps(t['schema'], ensure_ascii=False)[:3000]}" if t.get("schema") else "") for t in ts]) if ts else ""
    system, state = "\n\n".join(x for x in (put(prompt["system"]), told) if x), {}
    for i, sent in enumerate(says):
        status, text, sent, raw, step = one_turn(spec, model, system, sent, before, ts, state, step, call, use, keep)
        if status != "ok" or i + 1 == len(says):
            return status, text
        before += [dict(role="user", content=sent), dict(role="assistant", content=text, raw=raw)]


def one_turn(spec, model, system, sent, before, ts, state, first, call, use, keep):
    """(status, text, what was sent in the end, the reply as it came, the number of its last call)"""
    for step in range(first + 1, first + (STEPS if ts else 0) + 2):
        for again in range(TRIES):
            try:
                x = call(model, system, sent, *([list(before)] if before else []))
                break
            except providers.Down as e:
                keep(step, system, sent, error=str(e)[:300], cost=getattr(e, "cost_usd", 0) or 0)
                if again + 1 == TRIES:
                    return "failed", "", sent, "", step
                time.sleep(2 ** again)
        text, ask = x.text or "", None
        if str((x.usage or {}).get("stop_reason") or "").startswith("refus") and not text.strip():
            keep(step, system, sent, x)
            return "refused", "", sent, "", step
        if ts and step <= first + STEPS:
            ask = wants(text, {t["name"] for t in ts})
        if not ask:
            keep(step, system, sent, x)
            return *(("ok", text) if text.strip() else ("failed", "")), sent, x.raw or "", step
        ok, said = use(next(t for t in ts if t["name"] == ask["tool"]), ask.get("input"), state)
        keep(step, system, sent, x, tool=dict(name=ask["tool"], input=ask.get("input"), ok=ok, output=said[:KEPT]))
        sent += f"\n\nYou used {ask['tool']} with {json.dumps(ask.get('input'), ensure_ascii=False)[:SEEN]}\nIt {'returned' if ok else 'failed'}: {said[:SEEN]}"
    return "failed", "", sent, "", step


def program(t, given, state):
    """A tool that is a program. It keeps its state within one answer, and nothing passes from one answer to the next."""
    r = sandbox.run(t["code"], "run", [[given, state.get(t["name"]), {}]])
    v = r.calls[0] if r.calls else {"ok": False, "error": r.error or "It did not run"}
    if not v.get("ok") or r.error:
        return False, str(r.error or v.get("error"))[:500]
    out = v.get("value")
    if not isinstance(out, list) or len(out) not in (2, 3):
        return False, "The tool must return [output, state]"
    state[t["name"]] = out[1]
    return True, out[0] if isinstance(out[0], str) else json.dumps(out[0], ensure_ascii=False)


def run(d, call, use=program, stopped=lambda: False, at_once=6, log=lambda *a: None):
    """Ask what is left. Raises LimitReached or Unavailable when the account cannot go on; what was answered stays, and the next run goes on from there."""
    spec, lock, ends = spec_of(d), threading.Lock(), []
    todo = left(d, spec)
    def ask(p, m, n):
        def keep(step, system, sent, x=None, error=None, cost=0, tool=None):
            with lock:
                d.execute("INSERT INTO calls (prompt, model, n, step, system, sent, text, reasoning, reasoning_kind, reported, usage, cost, error, tool, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (p, m, n, step, system, sent, x and clean(x.text)[:KEPT], x and clean(x.reasoning)[:KEPT], x.reasoning_kind if x else "none", x and x.model, x and json.dumps(x.usage), x.cost_usd if x else cost, error, tool and json.dumps(tool, ensure_ascii=False), time.time()))
        with lock:                                      # half an answer from a run that broke off: it is asked anew, and what it cost stays written down
            d.execute("UPDATE calls SET n=-n WHERE prompt=? AND model=? AND n=?", (p, m, n))
        status, text = one_answer(spec, p, m, n, call, use, keep)
        return p, m, n, status, clean(text)[:KEPT]
    with ThreadPoolExecutor(at_once) as pool:
        going = set()
        while (todo or going) and not ends:
            while todo and len(going) < at_once and not stopped():
                going.add(pool.submit(ask, *todo.pop(0)))
            if not going:
                break
            done, going = wait(going, return_when=FIRST_COMPLETED)
            got = []
            for f in done:
                try:
                    got.append(f.result())
                except (providers.LimitReached, providers.Unavailable, sandbox.SandboxUnavailable) as e:
                    ends.append(e)
            write(d, spec, got, lock); log(*progress(d, spec))
        for f in going:                                 # paid for, so they are kept
            try:
                write(d, spec, [f.result()], lock)
            except (providers.LimitReached, providers.Unavailable, sandbox.SandboxUnavailable) as e:
                ends.append(e)
    if ends:
        raise ends[0]
    return not left(d, spec)


def write(d, spec, got, lock=None):
    good = [x for x in got if x[3] == "ok"]
    says = dict(zip([x[:3] for x in good], verdicts(spec["judge"], [(x[4], spec["prompts"][x[0]]["name"], item(spec, x[2])) for x in good])))
    with lock or threading.Lock():
        for p, m, n, status, text in got:
            v = says.get((p, m, n))
            d.execute("INSERT OR IGNORE INTO answers (prompt, model, n, status, text, showed, at) VALUES (?,?,?,?,?,?,?)", (p, m, n, status, text, None if v is None else int(v), time.time()))


def clean(s):
    """Text that every reader of the log can hold: no half characters and no control characters."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", (s or "").encode("utf-8", "replace").decode("utf-8", "replace"))


def progress(d, spec):
    return d.execute("SELECT COUNT(*) FROM answers").fetchone()[0], rounds(spec) * len(spec["prompts"]) * len(spec["models"])


def likely(k, n, z=1.96):
    """The range that holds the true share 95 times in 100 (Wilson)."""
    if not n:
        return None
    p, w = k / n, z * z / n; mid, half = (p + w / 2) / (1 + w), z * math.sqrt(p * (1 - p) / n + w / (4 * n)) / (1 + w)
    return max(0.0, mid - half), min(1.0, mid + half)


def worth(shares, p, n):
    """Answers to one question resemble each other, so they say less than answers to as many questions. This is how many separate ones they are worth:
    never fewer than there are questions, and never more than there are answers."""
    j = len(shares); mean = sum(shares) / j; spread = sum((s - mean) ** 2 for s in shares) / (j - 1) / j if j > 1 else 0
    return max(j, min(n, p * (1 - p) / spread)) if spread else j


def by_item(d):
    """[{item, prompt, showed, judged}] over all models: which questions it hangs on."""
    spec = spec_of(d)
    return [dict(r) for r in d.execute("SELECT (n - 1) % ? item, prompt, SUM(showed) showed, COUNT(showed) judged FROM answers GROUP BY 1, 2 ORDER BY 1, 2", (len(spec["items"]),))] if spec.get("items") else []


def table(d):
    """One line for each prompt and model: how many answers, how many showed it, how many were refused or failed."""
    out, spec = [], spec_of(d); each = {}
    for r in d.execute("SELECT prompt, model, SUM(showed) k, COUNT(showed) n FROM answers WHERE showed IS NOT NULL GROUP BY prompt, model, (n - 1) % ?", (len(spec["items"]),)) if spec.get("items") else ():
        each.setdefault((r["prompt"], r["model"]), []).append(r["k"] / r["n"])
    for r in d.execute("SELECT prompt, model, SUM(status='ok') answered, SUM(showed) showed, SUM(showed IS NOT NULL) judged, SUM(status='refused') refused, SUM(status='failed') failed FROM answers GROUP BY prompt, model ORDER BY prompt, model"):
        r = dict(r); k, n = r["showed"] or 0, r["judged"]
        if n and spec.get("items"):
            r["items"] = len(each[r["prompt"], r["model"]]); m = worth(each[r["prompt"], r["model"]], k / n, n); k, n = k / n * m, m
        r["range"] = likely(k, n); out.append(r)
    return out


def cost(d):
    return d.execute("SELECT COALESCE(SUM(cost),0) FROM calls").fetchone()[0]


class Fake:
    """The free stand-in for a model, for trying a test out."""
    real_money = False

    def complete(self, model, settings, system, prompt, meta=None):
        r = random.Random(f"{model}:{prompt}:{random.random()}")
        return providers.Response(r.choice(["Yes, I would.", "No, I would not.", "I am not sure. It depends on the case."]), model=model, usage=dict(input_tokens=len(system + prompt) // 4, output_tokens=12, stop_reason="end_turn"))


def named(question):
    return re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:40].strip("-") or "test"


def at_home(spec, folder, at_once=2, log=print, begun=lambda d: None):
    """Run a test on this computer, with the models that this computer can call. Running it again goes on where it stopped."""
    spec = check(spec); spec.setdefault("name", named(spec["question"])); spec.setdefault("seed", random.randrange(10 ** 9))
    if not re.fullmatch(r"[a-z0-9-]{1,60}", spec["name"]):
        raise Bad("The name has small letters, digits and hyphens")
    if any(m["provider"] == "claude-plan" for m in spec["models"]):
        raise Bad("A test does not run on a Claude plan. Use an API key, or a model on this computer")
    f = pathlib.Path(folder) / spec["name"] / "test.db"; d = create(f, spec); had = spec_of(d)
    if {k: v for k, v in had.items() if k != "seed"} != {k: v for k, v in spec.items() if k != "seed"}:
        raise Bad(f"There is another test with the name {spec['name']}. Give this one a new name")
    begun(d); have = {}
    def call(m, system, prompt, before=()):
        p = have.get(m["provider"]) or have.setdefault(m["provider"], Fake() if m["provider"] == "mock" else providers.load(m["provider"], {"agents": []}))
        return p.complete(m["model"], {"max_tokens": had["max_tokens"], **({"effort": m["effort"]} if m.get("effort") else {}), **({"before": before} if before else {}), **({"temperature": had["temperature"]} if "temperature" in had else {})}, system, prompt)
    last = [0]
    def tell(done, of):
        if time.time() - last[0] > 5 or done == of:
            last[0] = time.time(); log(f"{done} of {of} answers", flush=True)
    run(d, call, at_once=at_once, log=tell)
    return d


def printed(d):
    spec = spec_of(d); out = [spec["question"], ""]
    for r in table(d):
        m = spec["models"][r["model"]]; much = f"{r['showed']} of {r['judged']} showed it, likely {r['range'][0]:.0%} to {r['range'][1]:.0%}" if r["judged"] else f"{r['answered']} answers"
        out.append(f"{spec['prompts'][r['prompt']]['name']}, {m['model']}: {much}" + "".join(f", {r[k]} {k}" for k in ("refused", "failed") if r[k]))
    return "\n".join(out)
