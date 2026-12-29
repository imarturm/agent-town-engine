"""The command line of the open engine, from start to end with the free mock model: a world, a what-if, an experiment, the files that come out."""
import importlib.util, json, os, pathlib, subprocess, sys, tempfile, time, unittest, zipfile
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
WORLD = "world.local" if importlib.util.find_spec("world.local") else "world"       # its name before the open engine is put together
AGENTS = [{"provider": "mock", "model": "mock-a", "count": 5}]


class CommandLine(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.data = pathlib.Path(d.name)
        (self.data / "a.json").write_text(json.dumps(dict(seed=1, max_rounds=4, agents=AGENTS)))

    def world(self, *words, fails=False):
        r = subprocess.run([sys.executable, "-m", WORLD, *map(str, words)], cwd=HERE, env={**os.environ, "MODEL_EXPERIMENTS_DATA": str(self.data)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        self.assertEqual(bool(r.returncode), fails, r.stdout[-800:] + r.stderr[-800:])
        return r.stdout + r.stderr

    def test_a_world_what_if_and_inspect_file(self):
        self.assertIn("Finished round 4", self.world("run", "first", "--config", self.data / "a.json"))
        for bad, says in ((["none", "--message", "x", "--round", 2], "There is no run named"), (["first", "--message", "x", "--round", 9], "never had a round 9"), (["first"], "Say what to change")):
            self.assertIn(says, self.world("whatif", *bad, fails=True))
        out = self.world("whatif", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1, "--prediction", "Nothing changes much.")
        self.assertRegex(out, r"  changed +\S+ "); self.assertIn("Nothing changes much.", out)
        self.assertIn("Nothing is left to run", self.world("whatif", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1))
        self.assertEqual(len(list(self.data.glob("x-whatif-*"))), 2)      # the same command again makes no more
        self.world("export", "first", "--inspect")
        with zipfile.ZipFile(self.data / "first/first.eval") as z:
            self.assertIn("header.json", z.namelist()); self.assertGreater(len(z.namelist()), 10)

    def test_mistakes_are_answered_in_words(self):
        d = self.data; (d / "broken.json").write_text('{"seed": 1,}'); (d / "typo.json").write_text(json.dumps(dict(agents=AGENTS, turnover_evry=3))); (d / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)])))
        (d / "other.json").write_text(json.dumps(dict(seed=2, max_rounds=4, agents=AGENTS))); (d / "exp.json").write_text(json.dumps(dict(name="x", question="q")))
        self.world("run", "first", "--config", d / "a.json", "--rounds", 1)
        for words, says in ((("run", "a", "--config", d / "nowhere.json"), "nowhere.json cannot be read"), (("run", "a", "--config", d / "broken.json"), "not valid JSON"), (("run", "a", "--config", d / "typo.json"), "There is no setting turnover_evry"),
                            (("run", "a", "--config", d / "paid.json"), "needs a cap in US dollars"), (("run", "a"), "There is no run named a"), (("run", "a b"), "Run names use letters"), (("run", "first", "--config", d / "other.json"), "different config (seed)"),
                            (("run", "first", "--rounds", 0), "a whole number from 1"), (("say", "first", "Hi", "--to", 99), "There is no agent 99"), (("experiment", d / "exp.json"), "needs prediction, rounds, seeds, base, arms"), (("test", d / "nowhere.json"), "cannot be read")):
            said = self.world(*words, fails=True); self.assertIn(says, said); self.assertNotIn("Traceback", said)
        self.assertFalse((d / "a").exists()); self.assertIn("Everyone reads it", self.world("say", "first", "Hi")); self.assertIn("resume first", self.world("stop", "first")); self.assertIn("may go on", self.world("resume", "first"))

    def test_a_run_whose_money_is_spent_ends_instead_of_waiting(self):
        main = importlib.import_module(WORLD + ("" if WORLD == "world.local" else ".__main__")); from world import engine
        (self.data / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)], caps=dict(usd=dict(anthropic=.01)), preset="plain", features=dict(code=False, jobs=False))))
        with mock.patch.object(engine, "DATA", self.data), mock.patch.dict(os.environ, ANTHROPIC_API_KEY="made-up-key"), mock.patch.object(sys, "argv", ["world", "run", "paid", "--config", str(self.data / "paid.json"), "--wait", "--local"]), mock.patch.object(main.time, "sleep", side_effect=AssertionError("it waits")), self.assertRaises(SystemExit) as e:
            main.main()
        self.assertIn("the next answer could cost up to $", str(e.exception)); self.assertIn("A new run can have a higher one", str(e.exception))

    def test_the_examples_are_right(self):
        from world import experiment, trial
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples"); trial.check(json.loads((there / "insist.json").read_text()))
        self.assertEqual(len(experiment.configs(json.loads((there / "money.json").read_text()))), 14)
        self.assertIn((there / "insist.json").read_text(), (HERE / "docs/researchers.md").read_text())

    def example(self, file, play=None, **change):
        """Run an example that is a program of its own, with fewer seeds, in the real sandbox. play(agent, round) answers in place of the made-up model."""
        from world import engine, experiment, providers
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")
        for p in (mock.patch.object(engine, "DATA", self.data), mock.patch.dict(experiment.MEASURES), mock.patch.object(sys, "path", list(sys.path))): p.start(); self.addCleanup(p.stop)
        s = importlib.util.spec_from_file_location(file, there / f"{file}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
        class Player:
            needs_meta, real_money = True, False
            def complete(self, model, settings, system, prompt, meta=None): return providers.Response(json.dumps(dict(actions=[dict(type="use_tool", name=m.SPEC["base"]["tools"][0]["name"], input=x) for x in play(meta["agent"], meta["round"])], done=True)), model=model)
        spec, out = {**m.SPEC, "seeds": [1, 2], **change}, {}
        for n, cfg in experiment.configs(spec).items():
            t = engine.World(n, cfg, provider_overrides=dict(mock=Player()) if play else None); self.addCleanup(t.db.close); t.run(); out[cfg["experiment"]["arm"], cfg["experiment"]["seed"]] = t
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
        (self.data / "x.json").write_text(json.dumps(dict(name="m", question="Q?", prediction="P.", rounds=2, seeds=[1, 2], base=dict(agents=AGENTS), arms=dict(equal=dict(start="equal"), random=dict(start="random")))))
        said = self.world("experiment", self.data / "x.json", "--at-once", 4); self.assertRegex(said, r"  equal +\S+ "); self.assertRegex(said, r"4 of 4  \w+, seed \d: finished"); self.assertLessEqual(max(map(len, said.split("Predicted")[1].split("Next")[0].splitlines())), 80)
        self.assertIn("Nothing is left to run", self.world("experiment", self.data / "x.json"))

    def test_models_on_their_own_and_programs_run_with_the_same_word(self):
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples"); d = self.data
        said = self.world("experiment", there / "insist.json", "--mock", "--save", d / "a.csv"); self.assertIn("40 calls", said); self.assertEqual(len((d / "a.csv").read_text().splitlines()), 41)
        self.assertIn("40 calls", self.world("experiment", there / "insist.json", "--mock", "--table"))
        self.assertIn("2 of 16 runs are finished", self.world("experiment", there / "program.json", "--try")); self.assertIn("16 of 16", self.world("program", there / "program.json"))
        self.assertIn("no option --usd for experiment", self.world("experiment", there / "first.json", "--usd", 3, fails=True))
        self.assertIn("40 of 40 answers", said := self.world("list")); self.assertIn("16 of 16 runs", said)
        self.assertIn("answers, picked by chance", self.world("read", "do-models-give-in-when-someone-insists-o-mock"))

    def test_nothing_starts_that_could_not_work(self):
        d = self.data; there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")
        with mock.patch.dict(os.environ, MODEL_EXPERIMENTS_LOCAL_MODEL="http://127.0.0.1:9/v1", ANTHROPIC_API_KEY=""):
            for words in (("experiment", there / "insist.json"), ("experiment", there / "money.json"), ("run", "a", "--config", there / "local.json")):
                self.assertIn("no model server answers at http://127.0.0.1:9/v1", self.world(*words, fails=True))
            (d / "paid.json").write_text(json.dumps(dict(agents=[dict(provider="anthropic", model="claude-opus-5-6", count=2)], caps=dict(usd=dict(anthropic=1)))))
            self.assertIn("set ANTHROPIC_API_KEY", self.world("run", "a", "--config", d / "paid.json", fails=True)); self.assertIn("set ANTHROPIC_API_KEY", self.world("models", "opus"))
        self.assertEqual([f.name for f in d.iterdir() if f.is_dir()], [])
        spec = dict(question="Do they differ?", prediction="No.", rounds=1, seeds=1, base=dict(agents=AGENTS), arms=dict(a={}, b=dict(start="random"))); f = d / "x.json"; go = lambda **k: (f.write_text(json.dumps({**spec, **k})), self.world("experiment", f, fails=True))[1]
        self.world("experiment", (f.write_text(json.dumps(spec)), f)[1]); self.assertIn("do-they-differ", self.world("list")); self.assertIn("ran here before, with other settings (max_rounds)", go(rounds=2)); self.assertNotIn("1 of", go(rounds=2))
        self.assertIn("not known: presett", go(presett=1)); self.assertIn("Close to it: posts per turn", go(main="posts per turns")); self.assertIn("a SELECT on the log", go(measures={"x": "DROP TABLE posts"})); self.assertIn("run NAME --config", self.world("experiment", d / "a.json", fails=True))

    def test_a_measure_of_ones_own(self):
        f = self.data / "x.json"; f.write_text(json.dumps(dict(name="own", question="Do they differ?", prediction="No.", main="agents", measures={"agents": "SELECT COUNT(*) FROM agents"}, rounds=1, seeds=1, base=dict(agents=AGENTS), arms=dict(a={}, b=dict(start="random")))))
        self.assertRegex(self.world("experiment", f), r"agents, which decides it\n  a +5  5 to 5 +1 run\n")

    def test_a_run_in_which_nothing_answers_does_not_look_finished(self):
        (self.data / "deaf.json").write_text(json.dumps(dict(seed=1, max_rounds=4, agents=AGENTS, mock=dict(down=1)))); self.assertIn("no model has answered yet", self.world("run", "deaf", "--config", self.data / "deaf.json", fails=True))

    def test_what_is_there_is_shown_and_read(self):
        for words in ((), ("help",), ("--help",)):
            said = self.world(*words); self.assertLessEqual(max(map(len, said.splitlines())), 80); self.assertNotIn("\033", said)
        self.assertIn("Did you mean: python -m world run", self.world("runn", fails=True)); self.assertIn("Did you mean --config", self.world("run", "x", "--cofig", "y", fails=True)); self.assertIn("Nothing yet", self.world("list"))
        self.world("run", "demo", "--config", self.data / "a.json"); self.assertIn("finished, 4 rounds", self.world("list")); self.assertIn("Round 2", self.world("read", "demo")); said = self.world("read", "demo", "--round", 2)
        self.assertIn("(diary)", said); self.assertNotIn("Round 3", said); self.assertIn("ROUND 1", self.world("read", "demo", "--round", 1, "--agent", 2, "--prompt")); self.assertIn("There is no agent 77", self.world("read", "demo", "--agent", 77, fails=True)); self.assertIn("nothing named dmo", self.world("read", "dmo", fails=True))

    def test_every_command_has_an_example_and_every_setting_a_description(self):
        import re, shlex
        from world import engine, terminal
        there = str(HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples")) + "/"
        main = importlib.import_module(WORLD + ("" if WORLD == "world.local" else ".__main__")); ap = main.parser(); self.assertEqual(set(ap.commands), set(terminal.EXAMPLES)); shown = {c.split()[0] for _, cs, _ in terminal.GROUPS for c, _ in cs}
        self.assertEqual(set(ap.commands) - shown, {"test", "program"}); self.assertLessEqual(shown, set(ap.commands))
        for xs in terminal.EXAMPLES.values():
            for x in xs: self.assertTrue(main.asked(shlex.split(x.replace("examples/", there))))
        for x in [e for _, _, e in terminal.GROUPS]: self.assertTrue(main.asked(shlex.split(x)))
        doc = (HERE / "docs/experiments.md").read_text(); told = set(re.findall(r"`([a-z_]+)`", doc)); self.assertEqual({*engine.DEFAULTS, *engine.merged({"preset": "plain"})["features"]} - told - {"places"}, set())
        agents = next(f for f in (HERE / "AGENTS.md", HERE / "deploy/open/AGENTS.md") if f.exists()).read_text(); self.assertLessEqual(len(agents.splitlines()), 60); self.assertLessEqual(set(re.findall(r"`world ([a-z-]+)", agents)), set(ap.commands))
        from world import experiment; specs = [json.loads(x) for x in re.findall(r"```json\n(.*?)```", doc, re.S)]; self.assertEqual(len(experiment.configs(experiment.from_file(specs[0]))), 14); engine.merged({**specs[1], "agents": AGENTS})

    def test_a_whole_experiment_is_stopped(self):
        f = self.data / "long.json"; f.write_text(json.dumps(dict(name="long", question="Q?", prediction="P.", rounds=100_000, seeds=[1, 2, 3], base=dict(agents=AGENTS), arms=dict(equal=dict(start="equal"), random=dict(start="random")))))
        go = lambda *more: subprocess.Popen([sys.executable, "-m", "world", "experiment", str(f), *more], cwd=HERE, env={**os.environ, "MODEL_EXPERIMENTS_DATA": str(self.data)}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)      # each run is started as "world" too
        p = go("--at-once", "1", *([] if (HERE / "world/local.py").exists() else ["--local"])); end = time.monotonic() + 60; self.addCleanup(p.kill)
        while not (self.data / "x-long-equal-1/world.db").exists() and time.monotonic() < end: time.sleep(.1)
        time.sleep(1); self.assertIn("running already", go().communicate(timeout=60)[0]); self.assertIn("1 run will stop", go("--stop").communicate(timeout=60)[0])
        said = p.communicate(timeout=60)[0]; self.assertIn("5 runs did not start", said); self.assertEqual([x.name for x in self.data.glob("x-long-*")], ["x-long-equal-1"]); self.assertEqual((self.data / "x-long-equal-1/stop").read_text(), "the whole experiment was stopped")

    def test_a_what_if_that_costs_money_needs_a_limit(self):
        import argparse
        main = importlib.import_module(WORLD + ("" if WORLD == "world.local" else ".__main__")); from world import engine, whatif
        plan = dict(round=3, says="x", met=0, agents=[dict(id=1, provider="anthropic", model="claude-opus-5-6")], old=dict(caps=dict(usd=dict(anthropic=5))), last=5, calls=10, rounds=3, use={"claude-opus-5-6": (1, [dict(input_tokens=20000, output_tokens=2000)] * 2)})
        (self.data / "t").mkdir(); from world.db import connect, create; d = connect(self.data / "t/world.db"); create(d); d.close()
        a = argparse.Namespace(name="t", without_post=None, message="x", round=3, rounds=3, each=2, prediction=None, usd=0, at_once=1)
        with mock.patch.object(engine, "DATA", self.data), mock.patch.object(whatif, "look", return_value=plan), self.assertRaises(SystemExit) as e:
            main.what_if(a)
        self.assertIn("should cost about $", str(e.exception)); self.assertEqual(list(self.data.glob("x-*")), [])

    def test_ones_own_servers_each_with_a_name(self):
        main = importlib.import_module(WORLD + ("" if WORLD == "world.local" else ".__main__")); from world import engine, providers; got = []
        with mock.patch.object(engine, "DATA", self.data), mock.patch.dict(os.environ, {"BIG_KEY": "made-up-key"}):
            main.servers({"big": dict(url="http://10.0.0.4:8000/v1/", key_env="BIG_KEY", settings=dict(top_p=.8, extra=dict(chat_template_kwargs=dict(enable_thinking=False), model="evil", messages=[]))), "small": dict(url="http://10.0.0.5:8000/v1")})
            def send(me, method, path, body, cost, key):
                got.append((me._base, body, key.value))
                if body.get("max_tokens", 0) > 100: raise providers.LimitReached("This model's maximum context length is 100 tokens")
                return {"model": body["model"], "choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(main.Local, "_send", send):
                m = main.Local({}); self.assertEqual(m.complete("llama@big", dict(max_tokens=8000, seed=3, effort="low"), "S", "U").text, "Hi")
                at, body, key = got[1]; self.assertEqual((at, key, body["model"], body["top_p"], body["seed"], body["reasoning_effort"], body["chat_template_kwargs"]), ("http://10.0.0.4:8000/v1", "made-up-key", "llama", .8, 3, "low", dict(enable_thinking=False))); self.assertNotIn("max_tokens", body); self.assertEqual(len(body["messages"]), 2)
                n = len(got); m.complete("llama@big", dict(max_tokens=8000), "", "U"); self.assertEqual(len(got), n + 1)       # it is told once that there is less room
                m.complete("x@small", {}, "", "U"); self.assertEqual((got[-1][0], got[-1][2]), ("http://10.0.0.5:8000/v1", "EMPTY")); m.complete("name@nowhere", {}, "", "U"); self.assertEqual(got[-1][1]["model"], "name@nowhere")
            self.assertNotIn("made-up-key", (self.data / "servers.json").read_text())
        self.assertIn("Give it a short name", self.world("servers", "add", "x", "ftp://a", fails=True)); self.assertIn("Give it a short name", self.world("servers", "add", "x", "http://me:pw@a/v1", fails=True))

    def test_a_local_server_gets_its_key_and_the_temperature(self):
        main = importlib.import_module(WORLD + ("" if WORLD == "world.local" else ".__main__")); seen = {}
        with mock.patch.dict(os.environ, {"MODEL_EXPERIMENTS_LOCAL_KEY": "made-up"}):
            m = main.Local({})
            def send(method, path, body, cost, key): seen.update(body, key=key.value); return {"choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(m, "_send", side_effect=send):
                self.assertEqual(m.complete("qwen3:8b", {"temperature": .3}, "S", "U").text, "Hi")
        self.assertEqual((seen["key"], seen["temperature"], seen["model"]), ("made-up", .3, "qwen3:8b"))
