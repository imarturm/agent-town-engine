"""The engine as a package: built, installed into an empty place that nobody can write to, and used there from start to end with the free mock model. The same through npm/run.js, with a stand-in for uvx."""
import json, pathlib, re, shutil, subprocess, sys, tempfile, tomllib, unittest

from model_experiments import COMMAND, NAME, VERSION

HERE = pathlib.Path(__file__).resolve().parent.parent
UV = shutil.which("uv")


class Package(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.tmp = pathlib.Path(d.name).resolve(); self.copy = HERE
        if not (HERE / "pyproject.toml").exists():      # the private repository: first the open copy is made
            sys.path.insert(0, str(HERE / "deploy")); import open as made
            self.copy = self.tmp / "copy"; made.copy(self.copy)

    def test_the_two_packages_have_one_name_and_version(self):
        a, b = tomllib.loads((self.copy / "pyproject.toml").read_text())["project"], json.loads((self.copy / "npm/package.json").read_text())
        self.assertEqual([(x["name"], x["version"]) for x in (a, b)], [(NAME, VERSION)] * 2); self.assertEqual(set(a["scripts"]), {NAME, COMMAND}); self.assertEqual(set(b["bin"]), {NAME, COMMAND}); self.assertNotIn("scripts", b); self.assertNotIn("dependencies", b)
        for f in [*self.copy.glob("*.md"), *self.copy.glob("docs/*.md"), *self.copy.glob("npm/*"), *self.copy.glob(".github/workflows/*"), self.copy / "pyproject.toml"]:
            self.assertIsNone(re.search(r"@[A-Z]+@|the release -->", f.read_text()), f)

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_npm_hands_everything_on_as_it_is(self):
        box = self.tmp / "bin"; box.mkdir(); uvx = box / "uvx"; uvx.write_text(f'#!{sys.executable}\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], os.environ["MODEL_EXPERIMENTS_COMMAND"]])); sys.exit(7)\n'); uvx.chmod(0o755)
        go = lambda path, **env: subprocess.run([shutil.which("node"), str(self.copy / "npm/run.js"), "say", "a b", '"; $(id) `id` *'], env={"PATH": path, **env}, capture_output=True, text=True, timeout=60)
        r = go(str(box), npm_command="exec"); self.assertEqual((json.loads(r.stdout), r.returncode), ([[f"{NAME}@{VERSION}", "say", "a b", '"; $(id) `id` *'], f"npx {NAME}"], 7))
        r = go(str(self.tmp)); self.assertEqual((r.returncode, r.stdout, "needs uv" in r.stderr), (1, "", True))

    @unittest.skipUnless(UV, "needs uv")
    def test_installed_it_works_and_writes_nothing_into_itself(self):
        def uv(*a):
            r = subprocess.run([UV, *map(str, a)], capture_output=True, text=True, timeout=300)
            if r.returncode and re.search(r"dns error|error sending request|Failed to fetch|network", r.stderr):
                self.skipTest("needs the network once, for the tools that build it")
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        uv("build", "-q", "--out-dir", self.tmp / "dist", self.copy); wheel, = (self.tmp / "dist").glob("*.whl"); v, home, work = self.tmp / "v", self.tmp / "home", self.tmp / "work"; home.mkdir(); work.mkdir()
        uv("venv", "-q", "-p", sys.executable, v); uv("pip", "install", "-q", "-p", v / "bin/python", wheel); files = lambda: sorted(str(f) for f in v.rglob("*")); before = files()
        def go(*a, code=0):
            r = subprocess.run([str(v / "bin" / COMMAND), *a], cwd=work, env={"HOME": str(home), "PATH": f"{v / 'bin'}:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, code, r.stdout[-800:] + r.stderr[-800:]); self.assertNotIn("python -m model_experiments", r.stdout + r.stderr); return r.stdout + r.stderr
        self.assertIn(f"{COMMAND} run examples/first.json", go()); self.assertIn("16 of 16", go("run", "examples/first.json")); self.assertIn("examples [FOLDER]", go("help", "more")); go("examples")      # the first line works before any file is put here
        self.assertIn(f"starts with `{COMMAND}`", (work / "AGENTS.md").read_text()); self.assertNotIn(".venv", (work / "AGENTS.md").read_text())
        self.assertIn("16 of 16", go("run", "examples/first.json")); self.assertIn(f"{COMMAND} show", go("show")); go("help", "credits")
        (work / "AGENTS.md").write_text("mine"); self.assertIn("Left as they were: AGENTS.md", go("examples")); self.assertEqual((work / "AGENTS.md").read_text(), "mine")
        self.assertTrue((home / ".model-experiments/x-first-usual-1/run.db").exists()); self.assertEqual(files(), before)


if __name__ == "__main__":
    unittest.main()
