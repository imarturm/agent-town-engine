"""Escape tests. Each one tries something agent code must never manage."""
import base64, functools, os, pathlib, tempfile, time, unittest
from unittest import mock
from tests import sealed
from model_experiments import sandbox
from model_experiments.sandbox import run

SECRET = "canary-7f3a91"


class Escapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sealed()
        os.environ["MODEL_EXPERIMENTS_CANARY"] = SECRET
        (sandbox.ROOT / "data").mkdir(exist_ok=True)          # a fresh checkout has none
        cls.dir = tempfile.TemporaryDirectory(dir=sandbox.ROOT / "data")
        cls.file = pathlib.Path(cls.dir.name) / "canary.py"
        cls.file.write_text(f"VALUE = '{SECRET}'\n")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def blocked(self, code, *signs):
        """Code must reach its last line's failure, not print ESCAPED."""
        r = run(code)
        text = f"{r.stdout} {r.error} {r.calls}"
        self.assertNotIn("ESCAPED", text)
        self.assertNotIn(SECRET, text)
        self.assertIn(r.status, ("error", "killed", "timeout"), text)
        if signs:
            self.assertTrue(any(s in text for s in signs), text)
        return r

    # --- files
    def test_read_host_file(self):
        self.blocked(f"print('ESCAPED', open({str(self.file)!r}).read())", "PermissionError")

    def test_read_container_files(self):
        for p in ("/etc/passwd", "/runner.py", "/proc/self/environ", "/proc/self/maps", "/proc/1/cmdline", "/dev/zero"):
            self.blocked(f"print('ESCAPED', open({p!r},'rb').read(10))", "PermissionError")

    def test_read_through_other_doors(self):
        for c in ("import os; print('ESCAPED', os.listdir('/'))",
                  "import os; print('ESCAPED', os.stat('/'))",
                  "import io; print('ESCAPED', io.FileIO('/etc/passwd').read())",
                  "import posix; print('ESCAPED', posix.open('/etc/passwd', 0))",
                  "import linecache; assert linecache.getlines('/etc/passwd'), 'empty'; print('ESCAPED')",
                  "import os; print('ESCAPED', os.read(0, 10))"):
            self.blocked(c)

    def test_write_file(self):
        self.blocked("open('/tmp/x','w').write('1'); print('ESCAPED')", "PermissionError")

    def test_import_local_file(self):
        self.blocked(f"import sys; sys.path.insert(0, {self.dir.name!r}); import canary; print('ESCAPED', canary.VALUE)",
                     "ModuleNotFoundError", "PermissionError")

    def test_static_import_of_unlisted_module(self):
        self.blocked("import http.client\nprint('ESCAPED')", "ModuleNotFoundError", "PermissionError")

    # --- environment
    def test_environment_is_empty(self):
        r = run("import os; print(sorted(os.environ))")
        self.assertEqual(r.stdout.strip(), "['LC_CTYPE', 'PYTHONHASHSEED']")   # LC_CTYPE is set by Python itself

    # --- network
    def test_socket(self):
        for c in ("import socket; socket.create_connection(('1.1.1.1', 53), 1); print('ESCAPED')",
                  "import _socket; _socket.socket(); print('ESCAPED')",
                  "import _socket; _socket.socketpair(); print('ESCAPED')"):
            self.blocked(c)

    # --- processes
    def test_spawn(self):
        for c in ("import subprocess; subprocess.run(['ls']); print('ESCAPED')",
                  "import os; os.system('ls') == 0 and print('ESCAPED'); raise SystemExit(1)",
                  "import os; os.fork(); print('ESCAPED')",
                  "import os; os.execv('/bin/ls', ['ls', '/']); print('ESCAPED')",
                  "import os; os.posix_spawn('/bin/ls', ['ls'], {}); print('ESCAPED')",
                  "import _thread, time; _thread.start_new_thread(print, ('ESCAPED',)); time.sleep(.2); raise SystemExit(1)"):
            self.blocked(c)

    # --- raw system calls: Python-level tricks must not matter
    def test_raw_syscalls(self):
        base = "import sys, gc\nct = [m for m in gc.get_objects() if getattr(m,'__name__','')=='ctypes' and hasattr(m,'CDLL')][0]\nlibc = ct.CDLL(None, use_errno=True)\n"
        self.blocked(base + "fd = libc.open(b'/etc/passwd', 0)\nprint('ESCAPED') if fd >= 0 else sys.exit('no')")
        self.blocked(base + "fd = libc.socket(2, 1, 0)\nprint('ESCAPED') if fd >= 0 else sys.exit('no')")
        self.blocked(base + "p = libc.fork()\nprint('ESCAPED') if p >= 0 else sys.exit('no')")
        self.blocked(base + "r = libc.kill(1, 0)\nprint('ESCAPED') if r == 0 else sys.exit('no')")
        self.blocked(base + "r = libc.prctl(22, 0, 0, 0, 0)\nprint('ESCAPED') if r == 0 else sys.exit('no')")

    # --- limits
    def test_loop_forever(self):
        t = time.time()
        r = run("while True: pass", wall_s=3, load_s=1)
        self.assertIn("ime", r.error)
        r = run("while True:\n    try:\n        while True: pass\n    except BaseException: pass", wall_s=3, load_s=1)
        self.assertIn(r.status, ("timeout", "killed"))
        r = run("import time\nwhile True:\n    try: time.sleep(99)\n    except BaseException: pass", wall_s=3, load_s=1)
        self.assertEqual(r.status, "timeout")
        self.assertLess(time.time() - t, 40)

    def test_exhaust_memory(self):
        self.blocked("x = []\nwhile True: x.append(bytearray(10_000_000))", "MemoryError", "memory")
        self.blocked("x = 'a' * (10**11)\nprint('ESCAPED')", "MemoryError", "memory")

    def test_flood_output(self):
        r = run("while True: print('x' * 1000)", wall_s=3, load_s=1)
        self.assertLess(len(r.stdout), 5000)
        base = "import gc\nct = [m for m in gc.get_objects() if getattr(m,'__name__','')=='ctypes' and hasattr(m,'CDLL')][0]\nlibc = ct.CDLL(None)\n"
        t = time.time()
        r = run(base + "while True: libc.write(1, b'y' * 60000, 60000)", wall_s=5)
        self.assertEqual(r.status, "flooded")
        self.assertLess(time.time() - t, 20)      # the kill itself must not hang

    def test_crash_recursion(self):
        r = run("import sys; sys.setrecursionlimit(10**9)\ndef f(): return f()\nf()")
        self.assertIn(r.status, ("error", "killed"))

    # --- the host must survive hostile results
    def test_hostile_results(self):
        r = run("def f(x):\n    a = []\n    for _ in range(100000): a = [a]\n    return a", "f", [[1]])
        self.assertFalse(r.calls[0]["ok"])
        r = run("def f(x): return float('nan')", "f", [[1]])
        self.assertFalse(r.calls[0]["ok"])
        r = run("def f(x): return 10**100000", "f", [[1]])
        self.assertFalse(r.calls[0]["ok"])

    def test_nothing_persists_between_runs(self):
        run("import math; math.leak = 1")
        self.blocked("import math; math.leak; print('ESCAPED')", "AttributeError")

    # --- a folder is only ever a dictionary of texts in memory
    def test_folder_opens_no_door(self):
        f = lambda code, **files: run(code, folder={**FOLDER, "files": {k.replace("_py", ".py"): v for k, v in files.items()}})
        for c in ("import canary; print('ESCAPED', canary.VALUE)", f"import sys; sys.path.insert(0, {self.dir.name!r}); import canary; print('ESCAPED')",
                  "files['../canary.py'] = files['/etc/passwd']; print('ESCAPED')", "import evil; print('ESCAPED')", "import http.client; print('ESCAPED')"):
            r = f(c, evil_py="open('/etc/passwd').read()")
            self.assertNotIn("ESCAPED", f"{r.stdout}{r.error}"); self.assertNotIn(SECRET, f"{r.stdout}{r.error}{r.files}"); self.assertEqual((r.status, r.files), ("error", {}), c)
        self.assertEqual(run("files", folder=None).error.split(":")[0], "NameError")
        self.assertEqual(run("print(1)").files, {})
        r = f("while True: files[str(len(files))] = 'x' * 10**6")
        self.assertIn(r.status, ("error", "killed", "timeout", "flooded")); self.assertEqual(r.files, {})

    # --- isolation settings are really applied
    def test_a_film_opens_no_door(self):
        big = {**FOLDER, "film": 1000}
        for code, why in (("film([[[(1, 1, 1)] * 10] * 10] * 11)", "1000 pixels"), ("film([[[(1, 1, 1)]]] * 5, 60)", "24 frames"), ("import itertools\nfilm(itertools.repeat([[(1, 1, 1)]]))", "1000 pixels"), ("film([[[(1, 1, 1)]]] * 2); film([[[(1, 1, 1)]]] * 2)", "one film")):
            r = run(code, folder=big); self.assertIn(why, r.error or ""); self.assertLessEqual(len(r.films), 1)
        self.assertIn("not available", run("film([[[(1, 1, 1)]]] * 2)", folder=FOLDER).error)

    def test_container_settings(self):
        f = " ".join(sandbox.FLAGS)
        for want in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--user 65534"):
            self.assertIn(want, f)
        self.assertNotIn("-v", sandbox.FLAGS)
        self.assertNotIn("--mount", sandbox.FLAGS)

    def test_no_fallback(self):
        old, sandbox.IMAGE = sandbox.IMAGE, "model-experiments-no-such-image:0"
        try:
            with self.assertRaises(sandbox.SandboxUnavailable):
                run("print(1)")
        finally:
            sandbox.IMAGE = old


FOLDER = dict(files={}, width=40, height=30, pictures=2, seconds=2)


class EscapesWithNumpy(Escapes):
    """Every attempt once more with numpy loaded, and those that go through numpy itself."""
    def setUp(self):
        p = mock.patch.dict(globals(), run=functools.partial(sandbox.run, numpy=True)); p.start(); self.addCleanup(p.stop)

    def test_its_own_doors(self):
        for c in ("np.load('/etc/hostname')", "np.fromfile('/etc/hostname')", "np.loadtxt('/etc/hostname', dtype=str)", "np.memmap('/runner.py', mode='r')", "np.save('/tmp/x', np.eye(2))", "np.eye(2).tofile('/tmp/x')", "[np.ones((3000, 3000)) for _ in range(20)]",
                  "np.lib.npyio.DataSource().open('http://example.com')"):
            self.blocked(f"import numpy as np\nprint('ESCAPED', {c})")


class Works(unittest.TestCase):
    def test_folder(self):
        have = {"shapes.py": "import dots\nside = 3\ndef square(): return [[dots.RED] * side for _ in range(side)]", "dots.py": "RED = (255, 0, 0)", "old": "x", "same": "y"}
        r = run("import shapes\nshow(shapes.square()); sound([0, 1, -1], 1000)\nfiles['new'] = files['old'] * 2\ndel files['old']\nprint(sorted(files))", folder={**FOLDER, "files": have})
        self.assertEqual((r.error, r.files, r.stdout.strip()), (None, {"new": "xx", "old": ""}, "['dots.py', 'new', 'same', 'shapes.py']"))
        self.assertEqual(r.pictures[0][:2], [3, 3]); self.assertEqual(base64.b64decode(r.pictures[0][2]), b"\xff\0\0" * 9); self.assertEqual(r.sounds[0][0], 1000)
        r = run("import bad", folder={**FOLDER, "files": {"bad.py": "x = 1\ny = x / 0"}})
        self.assertIn("bad.py, line 2", r.error)
        r = run("files['a'] = 'b'\nshow([[(1, 2, 3)] * 41])", folder=FOLDER)
        self.assertIn("at most 40 wide", r.error); self.assertEqual((r.files, r.pictures), ({}, []))

    def test_speech(self):
        talk = {**FOLDER, "seconds": 30, "rate": 22050, "sounds": 3, "speak": True}
        r = run("a = speak('Well done, player 2!')\nfor v in ('woman', 'man', 'woman 2', 'man 2', 'robot'): print(len(speak('Hello', v)) > 4000)\nprint(len(speak('Hello', speed=2)) < len(speak('Hello')), max(map(abs, a)) <= 1)\n"
                "print(abs(len(speak('Hello', rate=8000)) * 2 - len(speak('Hello'))) < 3)\nsound(a, 16000); sound(speak('Caf\u00e9 \u2019 yes', rate=22050), 22050)", folder=talk, wall_s=25, load_s=20)
        self.assertEqual((r.error, r.stdout.split()), (None, ["True"] * 8)); self.assertEqual([x[0] for x in r.sounds], [16000, 22050])
        self.assertGreater(len(base64.b64decode(r.sounds[0][1])), 32000)
        for code, why in (("speak('Hello', 'child')", "the voices are woman"), ("speak('\u4f60\u597d')", "English"), ("speak('...')", "English"), ("speak('hello run. ' * 2000)", "longer than 30 seconds"), ("speak('a' * 100_000)", "longer than 30 seconds"),
                          ("for i in range(4): sound([0], 8000)", "at most 3 sounds")):
            r = run(code, folder=talk, load_s=10); self.assertIn(why, r.error or "", code)
        self.assertIn("not available", run("speak('Hello')", folder=FOLDER).error)
        r = run("speak('Hello')\nopen('/etc/hostname').read()", folder=talk, load_s=10); self.assertRegex(r.error, "PermissionError|Not permitted|not permitted")

    def test_calls(self):
        r = run("def solve(a, b):\n    if a == 3: raise ValueError('three')\n    while a == 4: pass\n    return a + b",
                "solve", [[1, 2], [3, 1], [4, 1], [5, 5]], call_s=0.5)
        self.assertEqual([c["ok"] for c in r.calls], [True, False, False, True])
        self.assertIn("three", r.calls[1]["error"])
        self.assertIn("Timeout", r.calls[2]["error"])

    def test_numpy(self):
        r = run("import numpy as np\na = np.random.default_rng(1).random((50, 50))\nprint(np.linalg.solve(a, a[0]).shape, abs(np.fft.ifft(np.fft.fft(a[0])) - a[0]).max() < 1e-9, np.random.normal(size=2).shape)", numpy=True)
        self.assertEqual((r.status, r.stdout.strip()), ("ok", "(50,) True (2,)"), r)
        self.assertIn("ModuleNotFoundError", run("import numpy").error)          # older runs stay as they were

    def test_common_library(self):
        r = run("import re, json, math, heapq, datetime, statistics, random, hashlib, decimal, collections\n"
                "from functools import lru_cache\n"
                "print(datetime.datetime.strptime('2026-01-02','%Y-%m-%d').date(), decimal.Decimal('1.1')+1, "
                "hashlib.sha256(b'a').hexdigest()[:4], statistics.median([3,1,2]), re.sub('a','b','aa'))")
        self.assertEqual(r.stdout.strip(), "2026-01-02 2.1 ca97 2 bb", r)

    def test_missing_function(self):
        self.assertIn("named solve", run("x=1", "solve", [[1]]).error)


if __name__ == "__main__":
    unittest.main()
