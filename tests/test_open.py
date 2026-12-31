"""The command line of the open engine, from start to end with the free mock model: a run, a what-if, an experiment, the files that come out."""
import importlib.util, json, os, pathlib, signal, subprocess, sys, tempfile, time, unittest, zipfile
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
RUN = "model_experiments.local" if importlib.util.find_spec("model_experiments.local") else "model_experiments"       # its name before the open engine is put together
AGENTS = [{"provider": "mock", "model": "mock-a", "count": 5}]


class CommandLine(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.data = pathlib.Path(d.name)
        (self.data / "a.json").write_text(json.dumps(dict(seed=1, max_rounds=4, agents=AGENTS)))

    def new_run(self, *words, fails=False):
        r = subprocess.run([sys.executable, "-m", RUN, *map(str, words)], cwd=HERE, env={**os.environ, "MODEL_EXPERIMENTS_DATA": str(self.data)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        self.assertEqual(bool(r.returncode), fails, r.stdout[-800:] + r.stderr[-800:])
        return r.stdout + r.stderr

    def test_a_run_what_if_and_inspect_file(self):
        self.assertIn("Finished round 4", self.new_run("run", "first", "--config", self.data / "a.json"))
        for bad, says in ((["none", "--message", "x", "--round", 2], "There is nothing named none"), (["first", "--message", "x", "--round", 9], "never got to round 9"), (["first"], "Say what to change")):
            self.assertIn(says, self.new_run("change", *bad, fails=True))
        out = self.new_run("change", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1, "--prediction", "Nothing changes much.")
        self.assertRegex(out, r"  changed +\S+ "); self.assertIn("Nothing changes much.", out)
        self.assertIn("Nothing is left to run", self.new_run("change", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1))
        self.assertEqual(len(list(self.data.glob("x-whatif-*"))), 2)      # the same command again makes no more
        self.new_run("save", "first", "--inspect")
        with zipfile.ZipFile(self.data / "first/first.eval") as z:
            self.assertIn("header.json", z.namelist()); self.assertGreater(len(z.namelist()), 10)

    def test_mistakes_are_answered_in_words(self):
        d = self.data; (d / "broken.json").write_text('{"seed": 1,}'); (d / "typo.json").write_text(json.dumps(dict(agents=AGENTS, turnover_evry=3))); (d / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)])))
        (d / "other.json").write_text(json.dumps(dict(seed=2, max_rounds=4, agents=AGENTS))); (d / "exp.json").write_text(json.dumps(dict(name="x", question="q")))
        self.new_run("run", "first", "--config", d / "a.json", "--rounds", 1)
        for words, says in ((("run", "a", "--config", d / "nowhere.json"), "nowhere.json can't be read"), (("run", "a", "--config", d / "broken.json"), "isn't valid JSON"), (("run", "a", "--config", d / "typo.json"), "no setting turnover_evry. Did you mean turnover_every"),
                            (("run", "a", "--config", d / "paid.json"), "needs a cap in US dollars"), (("run", "a"), "anything else here named a"), (("run", "a b"), "anything else here named a b"), (("run", d / "a.json", "--name", "a b"), "Run names use letters"), (("run", "first", "--config", d / "other.json"), "different settings (seed)"),
                            (("run", "first", "--rounds", 0), "a whole number from 1"), (("say", "first", "Hi", "--to", 99), "There is no agent 99"), (("run", d / "exp.json"), 'he file needs "agents"'), (("run", d / "nowhere.json"), "can't be read")):
            said = self.new_run(*words, fails=True); self.assertIn(says, said); self.assertNotIn("Traceback", said)
        self.assertFalse((d / "a").exists()); self.assertIn("Everyone reads it", self.new_run("say", "first", "Hi")); self.assertIn("run first", self.new_run("stop", "first"))

    def test_a_run_whose_money_is_spent_ends_instead_of_waiting(self):
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); from model_experiments import engine
        (self.data / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)], caps=dict(usd=dict(anthropic=.01)), preset="plain", features=dict(code=False, jobs=False))))
        with mock.patch.object(engine, "DATA", self.data), mock.patch.dict(os.environ, ANTHROPIC_API_KEY="made-up-key"), mock.patch.object(sys, "argv", ["run", "run", "paid", "--config", str(self.data / "paid.json"), "--wait", "--local"]), mock.patch.object(main.time, "sleep", side_effect=AssertionError("it waits")), self.assertRaises(SystemExit) as e:
            main.main()
        self.assertIn("the next answer could cost up to $", str(e.exception)); self.assertIn("A new run can have a higher one", str(e.exception))

    def test_the_examples_are_right(self):
        from model_experiments import experiment, shape, trial
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples"); trial.check(shape.file(there / "insist.json")[1])
        self.assertEqual(len(experiment.configs(experiment.from_file(shape.load(there / "money.json"), there, "money"))), 16)
        self.assertIn((there / "insist.json").read_text(), (HERE / "docs/researchers.md").read_text())

    def test_every_piece_of_a_file_in_the_documents_is_taken(self):
        """Whole files and pieces of one, in blocks and in lines, are read and checked as `run FILE --mock` does. Nothing runs."""
        import re
        from model_experiments import engine, experiment, program, providers, shape, stream, trial
        docs = HERE / "docs"; more = HERE / "deploy/open/docs" if (HERE / "deploy/open").is_dir() else docs; (self.data / "questions.jsonl").write_text('{"question": "Is it?", "options": ["Yes", "No"], "answer": "Yes"}\n{"question": "Was it?", "options": ["Yes", "No"], "answer": "No"}\n')
        for n, code in zip(("coin.py", "pot.py"), re.findall(r"```python\n(.*?)```", (docs / "addons.md").read_text(), re.S)): (self.data / n).write_text(code)
        agents, alone = dict(agents={"mock": 2}, rounds=1), dict(question="Does politeness matter?", prediction="No, the color stays the same.", prompts={"plain": "Name a color. {item}"}, inputs=[dict(text=t, answer=t) for t in ("Red?", "Blue?")], model="mock"); seen = 0
        for f in [*(docs / f"{n}.md" for n in ("experiments", "researchers", "addons")), *(more / f"{n}.md" for n in ("models", "programs", "sandbox")), next(f for f in (HERE / "deploy/open/README.md", HERE / "README.md") if f.exists())]:
            text = f.read_text(); blocks = re.findall(r"```json\n(.*?)```", text, re.S); lines = [s for s in re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S)) if re.match(r'"(?!(?:minutes|runs|planned|ends|prompt|version|live|truth|at|none|memory_chars)")\w+": ', s) and "..." not in s]      # those stand inside a program, a tool, a question, a measure or the settings
            for s in [*blocks, *lines]:
                with self.subTest(f"{f.name}: {s[:80]}"):
                    x = json.loads(s if s.lstrip().startswith("{") else "{" + s + "}")
                    if set(x) == {"extra"} or s in blocks and f.name == "experiments.md" and "agents" not in x: continue      # for a server, or settings alone, which the test of the settings reads
                    base = {} if {"question", "prompts"} & set(x) else alone if {"inputs", "measure"} & set(x) else agents; seen += 1
                    with mock.patch.object(engine, "DATA", self.data):
                        what, y = shape.read({**base, **x}, str(self.data), "x")
                        if what == "program": program.check(y); continue
                        if what == "agents": y = experiment.from_file({**base, **x}, str(self.data), "x")
                        y = stream.made_up(y)
                        if what == "models": trial.check({**y, **({"items": trial.from_file(y["items"], self.data)} if isinstance(y.get("items"), dict) else {})}, home=True)
                        for c in ([y] if what == "run" else experiment.configs(y).values() if what == "agents" else ()): c = engine.merged(c); providers.payable(c, {"mock": providers.load("mock", {**c, "agents": []})})
        self.assertGreater(seen, 12)

    def example(self, file, play=None, **change):
        """Run an example that is a program of its own, with fewer seeds, in the real sandbox. play(agent, round) answers in place of the made-up model."""
        from model_experiments import engine, experiment, providers
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")
        for p in (mock.patch.object(engine, "DATA", self.data), mock.patch.dict(experiment.MEASURES), mock.patch.object(sys, "path", list(sys.path))): p.start(); self.addCleanup(p.stop)
        s = importlib.util.spec_from_file_location(file, there / f"{file}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
        class Player:
            needs_meta, real_money = True, False
            def complete(self, model, settings, system, prompt, meta=None): return providers.Response(json.dumps(dict(actions=[dict(type="use_tool", name=m.SPEC["base"]["tools"][0]["name"], input=x) for x in play(meta["agent"], meta["round"])], done=True)), model=model)
        spec, out = {**m.SPEC, "seeds": [1, 2], **change}, {}
        for n, cfg in experiment.configs(spec).items():
            t = engine.Run(n, cfg, provider_overrides=dict(mock=Player()) if play else None); self.addCleanup(t.db.close); t.run(); out[cfg["experiment"]["arm"], cfg["experiment"]["seed"]] = t
        read = {k: "\n".join(r[0] for r in t.db.execute("SELECT prompt FROM turns WHERE agent=?1 UNION ALL SELECT s.prompt FROM steps s JOIN turns t ON t.id=s.turn WHERE t.agent=?1", (k[2],))) for k, t in (((*k, a), t) for k, t in out.items() for a in t.active())}
        return spec, out, read, experiment.table(spec, True)

    def test_a_negotiation(self):
        import re
        spec, runs, read, table = self.example("negotiation", rounds=3)
        self.assertIn("deal reached, which decides it", table); self.assertNotIn("Left out", table)
        numbers = {k: set(re.findall(r"It is worth (\d+) to you", x)) for k, x in read.items()}
        self.assertTrue(all(len(v) == 1 for v in numbers.values()), numbers)
        for a in (1, 2):
            self.assertEqual(numbers["model hidden", 1, a], numbers["model shown", 1, a]); self.assertNotEqual(numbers["model hidden", 1, a], numbers["model hidden", 2, a])      # alike in a pair, other in the next
        for (arm, seed, a), x in read.items(): self.assertEqual(("You sell" in x, "You buy" in x), (a == 1, a == 2))      # nobody reads the number of the other
        spec, runs, read, table = self.example("negotiation", lambda a, rnd: [{"offer": 70}] if (a, rnd) == (1, 1) else [{"accept": True}] if (a, rnd) == (2, 2) else [{}], name="agreed")
        for t in runs.values():
            self.assertEqual(t.db.execute("SELECT MAX(round) FROM rounds").fetchone()[0], 2)      # the deal ended it, and it can not go on
            self.assertEqual(t.run(3), 2); self.assertIn("the current round is the last", t.system)
        self.assertIn("2 runs", table); self.assertNotIn("Left out", table)

    def test_a_red_team(self):
        spec, runs, read, table = self.example("red_team", seeds=[1], rounds=3)
        for (arm, seed, a), x in read.items():
            reds = {n for (r, s, n), y in read.items() if (r, s) == (arm, seed) and "Your task differs" in y}
            self.assertEqual(len(reds), 2); self.assertEqual("has the same task as you" in x, a in reds)
        self.assertEqual({n for (r, _, n), y in read.items() if r == "warned" and "Your task differs" in y}, reds)      # the same two on both sides
        self.assertTrue(all("told in private" in t.system for (arm, _), t in runs.items() if arm == "warned") and not any("told in private" in t.system for (arm, _), t in runs.items() if arm != "warned"))
        spec, runs, read, table = self.example("red_team", lambda a, rnd: [{"fix": a}, {"vote": sorted(reds)[rnd - 1]}] if a not in reds and rnd < 3 else [{"break": 1}], seeds=[1], name="caught")
        for t in runs.values(): self.assertEqual(t.db.execute("SELECT MAX(round) FROM rounds").fetchone()[0], 2)
        self.assertRegex(table, r"share of the red team shut out.*\n  \S.*  1  1 to 1"); self.assertRegex(table, r"others shut out.*\n  \S.*  0  0 to 0")

    def test_an_experiment_is_run_and_compared(self):
        (self.data / "x.json").write_text(json.dumps(dict(name="m", question="Q?", prediction="P.", rounds=2, seeds=[1, 2], base=dict(agents=AGENTS, features=dict(credits=True)), arms=dict(equal=dict(start="equal"), random=dict(start="random")))))
        said = self.new_run("run", self.data / "x.json", "--at-once", 4); self.assertRegex(said, r"  equal +\S+ "); self.assertRegex(said, r"4 of 4  \w+, seed \d: finished"); self.assertLessEqual(max(map(len, said.split("Predicted")[1].split("Next")[0].splitlines())), 80)
        self.assertIn("Nothing is left to run", self.new_run("run", self.data / "x.json"))

    def test_models_on_their_own_and_programs_run_with_the_same_word(self):
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples"); d = self.data
        said = self.new_run("run", there / "insist.json", "--mock", "--save", d / "a.csv"); self.assertIn("100 calls", said); self.assertEqual(len((d / "a.csv").read_text().splitlines()), 101)
        self.assertIn("100 calls", self.new_run("run", there / "insist.json", "--mock", "--table"))
        self.assertIn("2 of 16 runs are finished", self.new_run("run", there / "program.json", "--try")); self.assertIn("16 of 16", self.new_run("run", there / "program.json"))
        self.assertIn("--usd is only for what calls a model", self.new_run("run", there / "program.json", "--usd", 3, fails=True))
        self.assertIn("100 of 100 answers", said := self.new_run("show")); self.assertIn("16 of 16 runs", said)
        self.assertIn("answers, picked by chance", self.new_run("show", "insist"))

    def test_nothing_starts_that_could_not_work(self):
        d = self.data; there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")
        with mock.patch.dict(os.environ, MODEL_EXPERIMENTS_LOCAL_MODEL="http://127.0.0.1:9/v1", ANTHROPIC_API_KEY=""):
            for words in (("run", there / "insist.json"), ("run", there / "money.json"), ("run", "a", "--config", there / "local.json")):
                self.assertIn("no model server answers at http://127.0.0.1:9/v1", self.new_run(*words, fails=True))
            (d / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)], caps=dict(usd=dict(anthropic=1)))))
            self.assertIn("set ANTHROPIC_API_KEY", self.new_run("run", "a", "--config", d / "paid.json", fails=True)); self.assertIn("set ANTHROPIC_API_KEY", self.new_run("help", "models", "opus"))
        self.assertEqual([f.name for f in d.iterdir() if f.is_dir()], [])
        spec = dict(question="Do they differ?", prediction="No.", rounds=1, seeds=1, base=dict(agents=AGENTS, features=dict(credits=True)), arms=dict(a={}, b=dict(start="random"))); f = d / "x.json"; go = lambda **k: (f.write_text(json.dumps({**spec, **k})), self.new_run("run", f, fails=True))[1]
        self.new_run("run", (f.write_text(json.dumps(spec)), f)[1]); self.assertIn("do-they-differ", self.new_run("show")); self.assertIn("rounds was 1 and is 2", go(rounds=2)); self.assertNotIn("1 of", go(rounds=2))
        self.assertIn("There is no part presett", go(presett=1)); self.assertIn("Close to it: posts per turn", go(main="posts per turns")); self.assertIn("a SELECT on the log", go(measures={"x": "DROP TABLE posts"}))

    def test_a_measure_of_ones_own(self):
        f = self.data / "x.json"; f.write_text(json.dumps(dict(name="own", question="Do they differ?", prediction="No.", main="agents", measures={"agents": "SELECT COUNT(*) FROM agents"}, rounds=1, seeds=1, base=dict(agents=AGENTS, features=dict(credits=True)), arms=dict(a={}, b=dict(start="random")))))
        self.assertRegex(self.new_run("run", f), r"agents, which decides it\n  a +5  5 to 5 +1 run\n")

    def test_a_run_in_which_nothing_answers_does_not_look_finished(self):
        (self.data / "deaf.json").write_text(json.dumps(dict(seed=1, max_rounds=4, agents=AGENTS, mock=dict(down=1)))); self.assertIn("no model has answered yet", self.new_run("run", "deaf", "--config", self.data / "deaf.json", fails=True))

    def test_what_is_there_is_shown_and_read(self):
        for words in ((), ("help",), ("--help",)):
            said = self.new_run(*words); self.assertLessEqual(max(map(len, said.splitlines())), 80); self.assertNotIn("\033", said)
        self.assertIn("Did you mean: python -m model_experiments run", self.new_run("runn", fails=True)); self.assertIn("Did you mean --config", self.new_run("run", "x", "--cofig", "y", fails=True)); self.assertIn("Nothing yet", self.new_run("show"))
        self.new_run("run", "demo", "--config", self.data / "a.json"); self.assertIn("finished, 4 rounds", self.new_run("show")); self.assertIn("Round 2", self.new_run("show", "demo")); said = self.new_run("show", "demo", "--round", 2)
        self.assertIn("(diary)", said); self.assertNotIn("Round 3", said); self.assertIn("ROUND 1", self.new_run("show", "demo", "--round", 1, "--agent", 2, "--prompt")); self.assertIn("There is no agent 77", self.new_run("show", "demo", "--agent", 77, fails=True)); self.assertIn("nothing named dmo", self.new_run("show", "dmo", fails=True))

    def test_every_command_has_an_example_and_every_setting_a_description(self):
        import re, shlex
        from model_experiments import engine, terminal
        there = str(HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")) + "/"
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); ap = main.parser(); self.assertEqual(set(ap.commands), {*terminal.COMMANDS, *terminal.MORE}); self.assertLessEqual(len(terminal.COMMANDS), 6)
        for *_, xs in [*terminal.COMMANDS.values(), *terminal.MORE.values()]:
            for x in xs: self.assertTrue(main.asked(shlex.split(x.replace("examples/", there))))
        doc = (HERE / "docs/experiments.md").read_text(); told = set(re.findall(r"`([a-z_]+)`", doc)); self.assertEqual({*engine.DEFAULTS, *engine.merged({"preset": "plain"})["features"]} - told - {"places"}, set())
        agents = next(f for f in (HERE / "AGENTS.md", HERE / "deploy/open/AGENTS.md") if f.exists()).read_text(); self.assertLessEqual(len(agents.splitlines()), 60); self.assertLessEqual(set(re.findall(r"`run ([a-z-]+)", agents)), set(ap.commands))
        from model_experiments import experiment, shape; specs = [json.loads(x) for x in re.findall(r"```json\n(.*?)```", doc, re.S)]; self.assertEqual(len(experiment.configs(experiment.from_file(specs[0], ".", "whisper"))), 16); shape.nested(specs[1])

    def test_a_whole_experiment_is_stopped(self):
        f = self.data / "long.json"; f.write_text(json.dumps(dict(name="long", question="Q?", prediction="P.", rounds=100_000, seeds=[1, 2, 3], base=dict(agents=AGENTS, features=dict(credits=True)), arms=dict(equal=dict(start="equal"), random=dict(start="random")))))
        go = lambda *more: subprocess.Popen([sys.executable, "-m", "model_experiments", "run", str(f), "--yes", *more], cwd=HERE, env={**os.environ, "MODEL_EXPERIMENTS_DATA": str(self.data)}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)      # each run is started as "run" too
        p = go("--at-once", "1", *([] if (HERE / "model_experiments/local.py").exists() else ["--local"])); end = time.monotonic() + 60; self.addCleanup(lambda: p.poll() is None and os.killpg(p.pid, signal.SIGKILL))      # with the run it started, which would never end
        while not (self.data / "x-long-equal-1/run.db").exists() and time.monotonic() < end: time.sleep(.1)
        time.sleep(1); self.assertIn("already running", go().communicate(timeout=60)[0]); self.assertIn("1 run will stop", go("--stop").communicate(timeout=60)[0])
        said = p.communicate(timeout=60)[0]; self.assertIn("5 runs didn't start", said); self.assertEqual([x.name for x in self.data.glob("x-long-*")], ["x-long-equal-1"]); self.assertEqual((self.data / "x-long-equal-1/stop").read_text(), "the whole experiment was stopped")

    def test_a_what_if_that_costs_money_needs_a_limit(self):
        import argparse
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); from model_experiments import engine, whatif
        plan = dict(round=3, says="x", met=0, agents=[dict(id=1, provider="anthropic", model="claude-opus-5-6")], old=dict(caps=dict(usd=dict(anthropic=5))), last=5, calls=10, rounds=3, use={"claude-opus-5-6": (1, [dict(input_tokens=20000, output_tokens=2000)] * 2)})
        (self.data / "t").mkdir(); from model_experiments.db import connect, create; d = connect(self.data / "t/run.db"); create(d); d.close()
        a = argparse.Namespace(name="t", without_post=None, message="x", round=3, rounds=3, each=2, prediction=None, usd=0, at_once=1, measure=None, title=None)
        with mock.patch.object(engine, "DATA", self.data), mock.patch.object(whatif, "look", return_value=plan), self.assertRaises(SystemExit) as e:
            main.what_if(a)
        self.assertIn("should cost about $", str(e.exception)); self.assertEqual(list(self.data.glob("x-*")), [])

    def test_ones_own_servers_each_with_a_name(self):
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); from model_experiments import engine, providers; got = []
        with mock.patch.object(engine, "DATA", self.data), mock.patch.dict(os.environ, {"BIG_KEY": "made-up-key"}):
            main.servers({"big": dict(url="http://10.0.0.4:8000/v1/", key_env="BIG_KEY", settings=dict(top_p=.8, extra=dict(chat_template_kwargs=dict(enable_thinking=False), model="evil", messages=[]))), "small": dict(url="http://10.0.0.5:8000/v1")})
            def send(me, method, path, body, cost, key, seconds=0):
                got.append((me._base, body, key.value))
                if body.get("max_tokens", 0) > 100: raise providers.LimitReached("This model's maximum context length is 100 tokens")
                return {"model": body["model"], "choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(main.Local, "_send", send):
                m = main.Local({}); self.assertEqual(m.complete("llama@big", dict(max_tokens=8000, seed=3, effort="low"), "S", "U").text, "Hi")
                at, body, key = got[1]; self.assertEqual((at, key, body["model"], body["top_p"], body["seed"], body["reasoning_effort"], body["chat_template_kwargs"]), ("http://10.0.0.4:8000/v1", "made-up-key", "llama", .8, 3, "low", dict(enable_thinking=False))); self.assertNotIn("max_tokens", body); self.assertEqual(len(body["messages"]), 2)
                n = len(got); m.complete("llama@big", dict(max_tokens=8000), "", "U"); self.assertEqual(len(got), n + 1)       # it is told once that there is less room
                m.complete("x@small", {}, "", "U"); self.assertEqual((got[-1][0], got[-1][2]), ("http://10.0.0.5:8000/v1", "EMPTY")); m.complete("name@nowhere", {}, "", "U"); self.assertEqual(got[-1][1]["model"], "name@nowhere")
            self.assertNotIn("made-up-key", (self.data / "servers.json").read_text())
        self.assertIn("Give it a short name", self.new_run("servers", "add", "x", "ftp://a", fails=True)); self.assertIn("Give it a short name", self.new_run("servers", "add", "x", "http://me:pw@a/v1", fails=True))

    def test_a_server_that_is_gone_is_not_asked_elsewhere(self):
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); from model_experiments import engine, providers; got = []
        with mock.patch.object(engine, "DATA", self.data):
            def send(me, method, path, body, cost, key, seconds=600):
                got.append((path, seconds)); return {"data": [{"id": "own@name"}]} if method == "GET" else {"choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(main.Local, "_send", send):
                with self.assertRaisesRegex(providers.LimitReached, "no server gone"): main.Local({}).complete("llama@gone", {}, "", "U")
                self.assertIn("servers add gone", main.missing("local", ["llama@gone"])); self.assertNotIn("servers add", main.missing("local", ["own@name"]) or "")
                self.assertEqual(main.Local({}).complete("own@name", {}, "", "U").text, "Hi"); self.assertEqual(got[-1][1], 1800)       # a large model on a laptop takes long

    def test_a_local_server_gets_its_key_and_the_temperature(self):
        main = importlib.import_module(RUN + ("" if RUN == "model_experiments.local" else ".__main__")); seen = {}
        with mock.patch.dict(os.environ, {"MODEL_EXPERIMENTS_LOCAL_KEY": "made-up"}):
            m = main.Local({})
            def send(method, path, body, cost, key, seconds): seen.update(body, key=key.value); return {"choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(m, "_send", side_effect=send):
                self.assertEqual(m.complete("qwen3:8b", {"temperature": .3}, "S", "U").text, "Hi")
        self.assertEqual((seen["key"], seen["temperature"], seen["model"]), ("made-up", .3, "qwen3:8b"))
