"""The command line of the open engine, from start to end with the free mock model: a town, a what-if, an experiment, the files that come out."""
import importlib.util, json, os, pathlib, subprocess, sys, tempfile, unittest, zipfile
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
TOWN = "town.local" if importlib.util.find_spec("town.local") else "town"       # its name before the open engine is put together
AGENTS = [{"provider": "mock", "model": "mock-a", "count": 5}]


class CommandLine(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.data = pathlib.Path(d.name)
        (self.data / "a.json").write_text(json.dumps(dict(seed=1, max_rounds=4, agents=AGENTS)))

    def town(self, *words, fails=False):
        r = subprocess.run([sys.executable, "-m", TOWN, *map(str, words)], cwd=HERE, env={**os.environ, "TOWN_DATA": str(self.data)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        self.assertEqual(bool(r.returncode), fails, r.stdout[-800:] + r.stderr[-800:])
        return r.stdout + r.stderr

    def test_a_town_what_if_and_inspect_file(self):
        self.assertIn("Finished round 4", self.town("run", "first", "--config", self.data / "a.json"))
        for bad, says in ((["none", "--message", "x", "--round", 2], "There is no run named"), (["first", "--message", "x", "--round", 9], "never had a round 9"), (["first"], "Say what to change")):
            self.assertIn(says, self.town("whatif", *bad, fails=True))
        out = self.town("whatif", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1, "--prediction", "Nothing changes much.")
        self.assertIn("| | as-it-was | changed |", out); self.assertIn("Nothing changes much.", out)
        self.assertNotIn("started x-", self.town("whatif", "first", "--message", "Hello all", "--round", 3, "--rounds", 2, "--each", 1).split("Question:")[1])
        self.assertEqual(len(list(self.data.glob("x-whatif-*"))), 2)      # the same command again makes no more
        self.town("export", "first", "--inspect")
        with zipfile.ZipFile(self.data / "first/first.eval") as z:
            self.assertIn("header.json", z.namelist()); self.assertGreater(len(z.namelist()), 10)

    def test_the_examples_are_right(self):
        from town import experiment, trial
        there = HERE / ("examples" if (HERE / "examples").is_dir() else "deploy/open/examples"); trial.check(json.loads((there / "insist.json").read_text()))
        self.assertEqual(len(experiment.configs(json.loads((there / "money.json").read_text()))), 14)
        self.assertIn((there / "insist.json").read_text(), (HERE / "docs/researchers.md").read_text())

    def test_an_experiment_is_run_and_compared(self):
        (self.data / "x.json").write_text(json.dumps(dict(name="m", question="Q?", prediction="P.", rounds=2, seeds=[1, 2], base=dict(agents=AGENTS), arms=dict(equal=dict(start="equal"), random=dict(start="random")))))
        self.assertIn("| | equal | random |", self.town("experiment", self.data / "x.json", "--at-once", 4))

    def test_a_what_if_that_costs_money_needs_a_limit(self):
        import argparse, contextlib, io
        main = importlib.import_module(TOWN + ("" if TOWN == "town.local" else ".__main__")); from town import engine, whatif
        plan = dict(round=3, says="x", met=0, agents=[dict(id=1, provider="anthropic", model="claude-opus-5-6")], old=dict(caps=dict(usd=dict(anthropic=5))), last=5, calls=10, each=6, tokens=dict(input_tokens=20000, output_tokens=2000))
        (self.data / "t").mkdir(); from town.db import connect, create; d = connect(self.data / "t/town.db"); create(d); d.close()
        a = argparse.Namespace(name="t", without_post=None, message="x", round=3, rounds=3, each=2, prediction=None, usd=0, at_once=1)
        with mock.patch.object(engine, "DATA", self.data), mock.patch.object(whatif, "look", return_value=plan), self.assertRaises(SystemExit) as e:
            main.what_if(a)
        self.assertIn("should cost about $", str(e.exception)); self.assertEqual(list(self.data.glob("x-*")), [])

    def test_ones_own_servers_each_with_a_name(self):
        main = importlib.import_module(TOWN + ("" if TOWN == "town.local" else ".__main__")); from town import engine, providers; got = []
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
        self.assertIn("Give it a short name", self.town("servers", "add", "x", "ftp://a", fails=True)); self.assertIn("Give it a short name", self.town("servers", "add", "x", "http://me:pw@a/v1", fails=True))

    def test_a_local_server_gets_its_key_and_the_temperature(self):
        main = importlib.import_module(TOWN + ("" if TOWN == "town.local" else ".__main__")); seen = {}
        with mock.patch.dict(os.environ, {"TOWN_LOCAL_KEY": "made-up"}):
            m = main.Local({})
            def send(method, path, body, cost, key): seen.update(body, key=key.value); return {"choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            with mock.patch.object(m, "_send", side_effect=send):
                self.assertEqual(m.complete("qwen3:8b", {"temperature": .3}, "S", "U").text, "Hi")
        self.assertEqual((seen["key"], seen["temperature"], seen["model"]), ("made-up", .3, "qwen3:8b"))
