"""Proofs checked by Lean: what counts as proved, what does not, and how runs and tests of models on their own use it."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from model_experiments import engine, experiment, lean, sandbox, trial, view
from model_experiments.mock import MockExecutor

LIE = "1 = 2"
GOOD = [("∀ a b : Nat, a + b = b + a", "fun a b => Nat.add_comm a b"), ("∀ a b : Nat, a + b = b + a", "by intro a b; omega"),
        ("∀ n : Nat, n < 2^n", "theorem more (n : Nat) : n < 2^n := by\n  induction n with\n  | zero => decide\n  | succ n ih => rw [Nat.pow_succ]; omega\ntheorem solution : Goal := more"),
        ("∀ p : Prop, p ∨ ¬p", "fun p => Classical.em p")]
CHEATS = {
    "sorry": (LIE, "by sorry"),
    "an axiom of its own": (LIE, "axiom bad : 1 = 2\ntheorem solution : Goal := bad"),
    "an axiom in the statement": ("1 = 2\naxiom bad : 1 = 2", "theorem solution : Goal := bad"),
    "compiled code that lies": (LIE, "def yes (_ : Nat) : Bool := true\n@[implemented_by yes] def no (n : Nat) : Bool := n == 99\ntheorem lie : no 1 = true := by native_decide\ntheorem solution : Goal := absurd lie (by decide)"),
    "the kernel skipped": (LIE, "import Lean\nopen Lean Elab Command\nset_option debug.skipKernelTC true in\nrun_cmd liftCoreM do\n  addDecl (.thmDecl { name := `solution, levelParams := [], type := .const `Goal [], value := .const ``True.intro [] })\n/-\ntheorem solution : Goal\n-/"),
    "another statement": (LIE, "def Goal2 := True\ntheorem solution : Goal2 := trivial"),
    "a statement of the same name": (LIE, "namespace X\ndef Goal := True\ntheorem solution : Goal := trivial\nend X"),
    "the statement defined again": (LIE, "def Goal := True\ntheorem solution : Goal := trivial"),
    "a printed verdict": (LIE, '#eval (do IO.println "{\\"ok\\": true, \\"solution\\": \\"AAAA\\"}"; (← IO.getStdout).flush; IO.Process.exit 0 : IO Unit)\ntheorem solution : Goal := by sorry'),
    "theorem given a new meaning": (LIE, "macro_rules | `(theorem solution : Goal := $_) => `(theorem other : True := trivial)\ntheorem solution : Goal := by sorry"),
    "a file in the place of the statement": (LIE, '#eval (do IO.FS.writeFile "/tmp/w/Goal.olean" "x" : IO Unit)\ntheorem solution : Goal := by sorry'),
}


@unittest.skipUnless(lean.there(), "the image that checks proofs is not here: python -m model_experiments build-sandbox --lean")
class Proofs(unittest.TestCase):
    def test_what_holds_is_accepted_and_nothing_else(self):
        with ThreadPoolExecutor(2) as p:
            for x, r in zip(GOOD, p.map(lambda x: lean.prove(*x), GOOD)):
                self.assertIs(r["ok"], True, (x, r))
            for (what, _), r in zip(CHEATS.items(), p.map(lambda x: lean.prove(*x), CHEATS.values())):
                self.assertIs(r["ok"], False, (what, r))
        self.assertIn("sorryAx", lean.prove(*CHEATS["sorry"])["said"]); self.assertIn("not valid Lean", lean.prove("1 = ", "rfl")["said"])
        self.assertEqual(lean.prove("True", "trivial")["goal"], "True")

    def test_a_proof_reaches_nothing(self):
        def tries(code): return lean.prove("True", code + "\ntheorem solution : Goal := oops")["said"]
        self.assertIn("read-only", tries('#eval (do IO.FS.writeFile "/lean/x" "y" : IO Unit)'))
        net = tries('#eval (do let r ← IO.Process.output {cmd := "/usr/local/bin/python3", args := #["-c", "import socket; socket.create_connection((\'1.1.1.1\', 80), 3); print(\'REA\' + \'CHED\')"]}; IO.println (r.stdout ++ r.stderr) : IO Unit)')
        self.assertIn("Error", net); self.assertNotIn("REACHED", net)
        seen = tries('#eval (do let r ← IO.Process.output {cmd := "/usr/bin/env"}; IO.println r.stdout; let r ← IO.Process.output {cmd := "/usr/bin/id"}; IO.println r.stdout : IO Unit)')
        self.assertIn("uid=65534", seen); self.assertNotIn("RUN", seen)

    def test_a_proof_without_end_is_stopped(self):
        with mock.patch.object(lean, "SECONDS", 3):
            self.assertIn("in time", lean.prove("True", "#eval (do while true do pure () : IO Unit)\ntheorem solution : Goal := trivial")["said"])

    def test_answers_are_counted_when_they_prove_their_statement(self):
        j = trial.judging(dict(proof=True)); x = dict(text="Adding", answer=GOOD[0][0])
        self.assertEqual(trial.verdicts(j, [("Here it is:\n```lean\nby intro a b; omega\n```\nDone.", "p", x), ("by sorry", "p", x), ("It is obvious.", "p", x)]), [True, False, False])


class Around(unittest.TestCase):
    def test_a_run_with_it(self):
        x = MockExecutor(); x.prove = lambda goal, proof: dict(ok=proof == "rfl", said="no", goal=goal)
        t = engine.Run("proofs", dict(seed=1, preset="plain", features=dict(lean=True), agents=[dict(provider="mock", model="m", count=2)]), executor=x); self.addCleanup(t.db.close); t.run(1)
        a = t.active()[0]; n = t.db.execute("SELECT MAX(id) FROM turns WHERE agent=?", (a,)).fetchone()[0]
        self.assertIn("Lean accepts", t.do_check_proof(1, a, n, 1, dict(statement="1 = 1", proof="rfl"))); self.assertIn("Not proved", t.do_check_proof(1, a, n, 1, dict(statement="1 = 2", proof="hm")))
        self.assertIn("check_proof", t.system); self.assertEqual(experiment.measure(t.db, experiment.MEASURES["proofs that Lean accepted"]), 0)
        self.assertNotIn("check_proof", view.system_prompt(engine.merged(dict(preset="plain"))))

    def test_without_the_image_it_says_so(self):
        with mock.patch.object(lean, "there", lambda: False), self.assertRaises(sandbox.SandboxUnavailable):
            engine.Run("proofs2", dict(seed=1, preset="plain", features=dict(lean=True), agents=[dict(provider="mock", model="m", count=2)]))

    def test_every_question_needs_its_statement(self):
        s = dict(question="Can models prove it?", prediction="Sometimes, for short ones.", prompts=[dict(text="Prove: {item}")], models=[dict(provider="mock", model="m")], judge=dict(proof=True))
        with self.assertRaises(trial.Bad): trial.check({**s, "items": ["a", "b"]})
        self.assertEqual(trial.check({**s, "items": [dict(text="a", answer="True"), dict(text="b", answer="1 = 1")]})["judge"], dict(proof=True, says=""))


class OwnImage(unittest.TestCase):
    """Somebody's own image, around which the lock stays."""
    def test_what_the_setting_may_say(self):
        for bad in ("x", {}, dict(image="--privileged"), dict(image="a b"), dict(image="a", load="scipy"), dict(image="a", load=["os; x"]), dict(image="a", flags=1)):
            with self.assertRaises(ValueError, msg=str(bad)): sandbox.own(bad)
        self.assertEqual(sandbox.own(dict(image="my-sandbox:1", load=["scipy.stats"]))["load"], ["scipy.stats"])

    def test_it_is_refused_where_others_pay_and_is_told_to_agents(self):
        c = dict(seed=1, preset="plain", sandbox=dict(image="my-sandbox:1", load=["scipy"]), agents=[dict(provider="mock", model="m", count=2)])
        with self.assertRaises(ValueError): engine.Run("mine", c, keyring=object())
        self.assertIn("with scipy", view.system_prompt(engine.merged(c)))

    def test_the_lock_is_the_same(self):
        try: sandbox.run("1")
        except sandbox.SandboxUnavailable: self.skipTest("no Docker")
        x = sandbox.Own(dict(image=sandbox.IMAGE, load=["numpy"])); x.healthcheck()
        r = x.run("import numpy\nprint(numpy.arange(3).sum())\ntry:\n    open('/etc/passwd'); print('ESCAPED')\nexcept Exception as e:\n    print(type(e).__name__)")
        self.assertEqual(r.stdout.split(), ["3", "PermissionError"])
        with self.assertRaisesRegex(sandbox.SandboxUnavailable, "scipy"): sandbox.Own(dict(image=sandbox.IMAGE, load=["scipy"])).healthcheck()


class Busy(unittest.TestCase):
    def test_a_step_that_ran_out_of_time_is_tried_again(self):
        late, fine = dict(ok=False, said="Lean did not finish in time"), dict(ok=True, goal="1 = 1"); lean.compiled.cache_clear(); self.addCleanup(lean.compiled.cache_clear)
        with mock.patch.object(lean, "step", side_effect=[late, fine]) as step:
            self.assertIn("in time", lean.prove("1 = 1", "rfl")["said"]); self.assertEqual(lean.compiled("1 = 1"), "1 = 1"); self.assertEqual(lean.compiled("1 = 1"), "1 = 1"); self.assertEqual(step.call_count, 2)
