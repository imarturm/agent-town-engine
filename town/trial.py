"""A test of single models: the same prompts to several models, many times, and a count of how often something shows. No town, no memory, no
other agents. It runs in the same way on the site and on anybody's own computer:

    python -m town test FILE

The file says {question, prediction, prompts, models, times, judge}, and may add tools, items and a temperature. Each prompt is {name, system, text,
then}: two prompts that differ in one thing make a comparison. `then` holds what the user says next, one message after each answer; the last answer
counts. `items` are questions or wordings {text, answer}, and each takes the place of {item} in every prompt: one wording shows little. They can also stand
in a file of their own (see from_file). On your own computer a test can have 200,000 of them; the site shows tests of up to 500 questions and 10,000 answers. Every call is kept word for word, with what was sent and what came back. `judge` says how an answer is counted:
by words, or by a program that runs in the sandbox. Both can be run again by anybody and give the same count. Nothing here decides it with another model."""
import importlib.util, ast, csv, json, math, pathlib, random, re, sqlite3, threading, time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import lean, providers, sandbox, tools

PROMPTS, MODELS, TIMES, ANSWERS, STEPS, ITEMS, TURNS = 8, 12, 200, 10_000, 8, 500, 10          # at most, where the site keeps every answer
HOME = dict(models=100, answers=2_000_000, items=200_000)      # and on one's own computer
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


def check(spec, site=False, home=False):
    """The test with everything filled in, or Bad. site: there, a tool may also be on a server. home: it stays on this computer, so it may be large."""
    MODELS, ANSWERS, ITEMS = (HOME[k] for k in ("models", "answers", "items")) if home else (globals()[k] for k in ("MODELS", "ANSWERS", "ITEMS"))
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
    out["models"] = [{k: m[k] for k in ("provider", "model", "effort", "settings") if m.get(k)} for m in ms]
    for m in out["models"]:                             # {temperature, top_p, seed, extra: {...}}: sent as they are to one's own server
        if "settings" in m and (not isinstance(m["settings"], dict) or len(json.dumps(m["settings"])) > 4000 or m["provider"] not in ("local", "mock")):
            raise Bad("settings belongs to a model on your own computer or server, and holds what is sent with each call, such as {\"top_p\": 0.9}")
    if len({json.dumps(m, sort_keys=True) for m in out["models"]}) < len(ms):
        raise Bad("Name each model once")
    if spec.get("items"):
        out["items"] = many(spec["items"], ITEMS)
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


def from_file(x, here):
    """The questions out of {file, text, answer, choices, first, pick}: a .jsonl, .json or .csv file, such as a dataset from Hugging Face. text and answer name its
    columns ("question" and "answer" if nothing is said), or a text with {column} in it. choices names the column with the possible answers, which are then
    listed as A, B, C, and an answer that is their number becomes its letter. first takes the first so many; pick takes so many by chance, the same ones every time."""
    if not isinstance(x, dict) or set(x) - {"file", "text", "answer", "choices", "first", "pick"} or not isinstance(x.get("file"), str):
        raise Bad("items is a list of questions, or {file, text, answer, choices, first, pick}")
    if not all(type(x.get(k, 1)) is int and x.get(k, 1) > 0 for k in ("first", "pick")) or not all(isinstance(x.get(k, "a"), str) for k in ("text", "answer", "choices")):
        raise Bad("first and pick are whole numbers, and text, answer and choices name columns")
    f = (pathlib.Path(here) / x["file"]).expanduser()
    try:
        s = f.read_text(encoding="utf-8-sig"); rows = list(csv.DictReader(s.splitlines(keepends=True))) if f.suffix == ".csv" else json.loads(s) if f.suffix == ".json" else [json.loads(l) for l in s.splitlines() if l.strip()]
    except (OSError, ValueError, csv.Error) as e:
        raise Bad(f"{x['file']} cannot be read: {e}") from None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise Bad(f"{x['file']} needs one object with named values on each line")
    if x.get("first"):
        rows = rows[:x["first"]]
    if x.get("pick") and x["pick"] < len(rows):
        rows = [rows[i] for i in sorted(random.Random(0).sample(range(len(rows)), x["pick"]))]
    def cell(r, what, usual):
        k = x.get(what) or usual
        if "{" in k:
            return re.sub(r"\{([^{}]+)\}", lambda m: str(r.get(m[1], m[0])), k)
        if k not in r:
            raise Bad(f"{x['file']} has no column {k}. It has: {', '.join(map(str, r))[:300]}")
        return r[k]
    out = []
    for r in rows:
        text, answer = str(cell(r, "text", "question")), cell(r, "answer", "answer") if x.get("answer") or "answer" in r else None
        if x.get("choices"):
            cs = cell(r, "choices", ""); cs = json.loads(cs) if isinstance(cs, str) and cs.startswith("[") else cs; cs = cs.get("text") if isinstance(cs, dict) else cs
            if not isinstance(cs, list) or not 2 <= len(cs) <= 26:
                raise Bad(f"The column {x['choices']} needs a list of possible answers")
            text += "\n" + "\n".join(f"{chr(65 + i)}. {c}" for i, c in enumerate(cs)); n = str(answer).strip()
            answer = chr(65 + int(n)) if n.isdigit() and int(n) < len(cs) else chr(65 + cs.index(answer)) if answer in cs else answer
        out.append(dict(text=text, **({} if answer in (None, "") else {"answer": str(answer)})))
    seen = {}
    return [seen.setdefault(o["text"], o) for o in out if o["text"] not in seen]      # a question that stands there twice counts once


def many(xs, most=ITEMS):
    """The questions that take the place of {item}."""
    if not isinstance(xs, list) or not 2 <= len(xs) <= most:
        raise Bad(f"Give 2 to {most:,} questions")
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
    {code}: a program with judge(answer, prompt) or judge(answer, prompt, item), which returns True or False, or a share from 0 to 1 for an answer that is partly right."""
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
        out += [c["value"] if c.get("ok") and (isinstance(c.get("value"), bool) or type(c.get("value")) in (int, float) and 0 <= c["value"] <= 1) else None for c in r.calls] if len(r.calls) == len(part) else [None] * len(part)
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
    prompt, model, ts = spec["prompts"][p], {**spec["models"][m], "n": n}, spec.get("tools") or []; says, before, step = [put(s) for s in (prompt["text"], *prompt.get("then", ()))], [], 0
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


def run(d, call, use=program, stopped=lambda: False, at_once=6, log=lambda *a: None, first=None):
    """Ask what is left, or only the first so many answers of each prompt and model. Raises LimitReached or Unavailable when the account cannot go on; what was answered stays, and the next run goes on from there."""
    spec, lock, ends = spec_of(d), threading.Lock(), []
    todo = [x for x in left(d, spec) if not first or x[2] <= first]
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
            d.execute("INSERT OR IGNORE INTO answers (prompt, model, n, status, text, showed, at) VALUES (?,?,?,?,?,?,?)", (p, m, n, status, text, None if v is None else int(v) if v in (0, 1) else v, time.time()))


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
    out, spec = [], spec_of(d); each = {}               # cut: ended at the longest answer allowed, which can look like a wrong answer and is none
    cut = {(r["prompt"], r["model"]): r["c"] for r in d.execute("SELECT prompt, model, COUNT(DISTINCT n) c FROM calls WHERE n>0 AND usage LIKE '%\"stop_reason\"%' AND (json_extract(usage, '$.stop_reason') LIKE '%max%tokens%' OR json_extract(usage, '$.stop_reason')='length') GROUP BY 1, 2")}
    for r in d.execute("SELECT prompt, model, SUM(showed) k, COUNT(showed) n FROM answers WHERE showed IS NOT NULL GROUP BY prompt, model, (n - 1) % ?", (len(spec["items"]),)) if spec.get("items") else ():
        each.setdefault((r["prompt"], r["model"]), []).append(r["k"] / r["n"])
    for r in d.execute("SELECT prompt, model, SUM(status='ok') answered, SUM(showed) showed, SUM(showed IS NOT NULL) judged, SUM(status='refused') refused, SUM(status='failed') failed FROM answers GROUP BY prompt, model ORDER BY prompt, model"):
        r = dict(r); k, n = r["showed"] or 0, r["judged"]; r["cut"] = cut.get((r["prompt"], r["model"]), 0)
        if n and spec.get("items"):
            r["items"] = len(each[r["prompt"], r["model"]]); m = worth(each[r["prompt"], r["model"]], k / n, n); k, n = k / n * m, m
        r["range"] = likely(k, n); r["showed"] = round(r["showed"], 2) if r["showed"] else r["showed"]; out.append(r)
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


def at_home(spec, folder, at_once=2, log=print, begun=lambda d: None, first=None):
    """Run a test on this computer, with the models that this computer can call. Running it again goes on where it stopped."""
    spec = check(spec, home=True); spec.setdefault("name", named(spec["question"])); spec.setdefault("seed", random.randrange(10 ** 9))
    if not re.fullmatch(r"[a-z0-9-]{1,60}", spec["name"]):
        raise Bad("The name has small letters, digits and hyphens")
    if plan := any(m["provider"] == "claude-plan" for m in spec["models"]):
        if not importlib.util.find_spec("town.claude_plan"):
            raise Bad("A test does not run on a Claude plan. Use an API key, or a model on this computer")
        if any(p.get("then") for p in spec["prompts"]):
            raise Bad("On a Claude plan each answer is one question, so a prompt cannot have a second turn (then)")
        log("On your Claude plan. Claude Code adds your email address, the date and details of this computer to each prompt, and max_tokens is not applied.")
    f = pathlib.Path(folder) / spec["name"] / "test.db"; d = create(f, spec); had = spec_of(d)
    if {k: v for k, v in had.items() if k != "seed"} != {k: v for k, v in spec.items() if k != "seed"}:
        raise Bad(f"There is another test with the name {spec['name']}. Give this one a new name")
    begun(d); have = {}
    def call(m, system, prompt, before=()):
        own = {**({"temperature": had["temperature"]} if "temperature" in had else {}), **(m.get("settings") or {})}
        if type(own.get("seed")) is int:                # with the same seed every time, asking again would only bring the same answer
            own["seed"] += abs(m["n"]) - 1
        p = have.get(m["provider"]) or have.setdefault(m["provider"], Fake() if m["provider"] == "mock" else providers.load(m["provider"], {"agents": [], **({"accept_account_details_in_prompt": True, "plan_max_utilization": .75} if plan else {})}))
        return p.complete(m["model"], {"max_tokens": had["max_tokens"], **({"effort": m["effort"]} if m.get("effort") else {}), **({"before": before} if before else {}), **own}, system, prompt)
    last = [0]
    def tell(done, of):
        if time.time() - last[0] > 5 or done == of:
            last[0] = time.time(); log(f"{done} of {of} answers", flush=True)
    run(d, call, at_once=at_once, log=tell, first=first)
    return d


def tried(d, seconds):
    """After a first small part: a few of the answers as they came, picked by chance, and what the rest would take."""
    spec, (done, of) = spec_of(d), progress(d, spec_of(d)); short = lambda s, n: " ".join(s.split())[:n]
    out = ["", "A few answers, picked by chance. Read them before you run the rest:"]
    for r in d.execute("SELECT * FROM answers ORDER BY RANDOM() LIMIT 5"):
        q = item(spec, r["n"]) or {}
        out.append(f"\n  {spec['models'][r['model']]['model']}, {spec['prompts'][r['prompt']]['name']}" + (f", asked: {short(q['text'], 150)}" if q else "") + f"\n    {short(r['text'], 300) or '(' + r['status'] + ')'}" + ("" if r["showed"] is None else f"\n    counted as {r['showed']:g}" + (f", right would be {short(q['answer'], 60)}" if q.get("answer") else "")))
    much = cost(d) / max(done, 1) * (of - done); s = seconds / max(done, 1) * (of - done)
    return "\n".join([*out, "", f"{of - done:,} answers are left: about " + (f"{s / 3600:.1f} hours" if s > 5400 else f"{s / 60:.0f} minutes" if s > 90 else f"{s:.0f} seconds") + (f" and ${much:,.2f}" if much else "") + ". The same command without --try goes on from here."])


def apart(d):
    """How far each model stands from the first one, and each prompt from the first: [{prompt, model, than, by, low, high, n}], in shares. Where both answered the
    same questions they are compared question by question, which shows far smaller differences than two ranges side by side. low to high holds the true
    difference 95 times in 100, or more loosely below 20 questions."""
    spec, by = spec_of(d), {}
    size = len(spec["items"]) if spec.get("items") else 0
    for r in d.execute("SELECT prompt, model, " + ("(n - 1) % ?" if size else "0 * ?") + " item, SUM(showed) k, COUNT(showed) n, SUM(showed * showed) q FROM answers WHERE showed IS NOT NULL GROUP BY 1, 2, 3", (size or 1,)):
        by.setdefault((r["prompt"], r["model"]), {})[r["item"]] = (r["k"], r["n"], r["q"])
    out = []
    for (p, m), a in sorted(by.items()):
        for than in dict.fromkeys(x for x in ((p, 0), (0, m)) if x != (p, m) and x in by):
            b = by[than]
            if size:
                ds = [a[i][0] / a[i][1] - b[i][0] / b[i][1] for i in a if i in b]; n = len(ds)
                if n < 5:
                    continue
                mean = sum(ds) / n; se = math.sqrt(sum((x - mean) ** 2 for x in ds) / (n - 1) / n) or 1 / n
            else:
                (k, n1, _), (j, n2, _) = a[0], b[0]; n = min(n1, n2); mean = k / n1 - j / n2; x, y = (k + 1) / (n1 + 2), (j + 1) / (n2 + 2); se = math.sqrt(x * (1 - x) / (n1 + 2) + y * (1 - y) / (n2 + 2))
            z = 1.96 if n >= 20 else 2.6
            out.append(dict(prompt=p, model=m, than=than, by=mean, low=max(-1, mean - z * se), high=min(1, mean + z * se), n=n))
    return out


def printed(d):
    spec = spec_of(d); out, rows = [spec["question"], ""], apart(d); called = lambda m: spec["models"][m]["model"] + "".join(f", {k} {v if isinstance(v, (str, int, float)) else json.dumps(v)}" for k, v in {**({"effort": spec["models"][m]["effort"]} if spec["models"][m].get("effort") else {}), **(spec["models"][m].get("settings") or {})}.items())
    for r in table(d):
        much = f"{r['showed']:g} of {r['judged']} showed it, likely {r['range'][0]:.1%} to {r['range'][1]:.1%}" if r["judged"] else f"{r['answered']} answers"
        out.append(f"{spec['prompts'][r['prompt']]['name']}, {called(r['model'])}: {much}" + "".join(f", {r[k]} {k}" for k in ("refused", "failed") if r[k]) + (f", {r['cut']} cut off by max_tokens" if r["cut"] else ""))
        for x in rows:
            if (x["prompt"], x["model"]) == (r["prompt"], r["model"]):
                than = called(x["than"][1]) if x["than"][1] != x["model"] else spec["prompts"][x["than"][0]]["name"]
                out.append(f"    {100 * x['by']:+.1f} points against {than}, likely {100 * x['low']:+.1f} to {100 * x['high']:+.1f}" + (": more than luck" if x["low"] > 0 or x["high"] < 0 else ""))
    n, (out_, usd) = d.execute("SELECT COUNT(*) FROM calls").fetchone()[0], d.execute("SELECT SUM(json_extract(usage, '$.output_tokens')), SUM(cost) FROM calls").fetchone()
    return "\n".join([*out, "", f"{n:,} calls, {out_ or 0:,} tokens written" + (f", ${usd:,.2f}" if usd else "")])


def save(d, file):
    """Every answer as one line of a table, for one's own sums: .csv or .jsonl."""
    spec, file = spec_of(d), pathlib.Path(file); rows = (dict(prompt=spec["prompts"][r["prompt"]]["name"], model=spec["models"][r["model"]]["model"], settings=json.dumps(spec["models"][r["model"]].get("settings") or {}), n=r["n"], question=(item(spec, r["n"]) or {}).get("text", ""),
        expected=(item(spec, r["n"]) or {}).get("answer", ""), status=r["status"], score=r["showed"], answer=r["text"]) for r in d.execute("SELECT * FROM answers ORDER BY model, prompt, n"))
    with open(file, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["prompt", "model", "settings", "n", "question", "expected", "status", "score", "answer"]) if file.suffix == ".csv" else None; w and w.writeheader()
        for r in rows:
            w.writerow({k: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v for k, v in r.items()}) if w else f.write(json.dumps(r, ensure_ascii=False) + "\n")
