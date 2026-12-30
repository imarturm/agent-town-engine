"""Run tests in parallel, one process per test: python3 -m tests.run [module ...]. "quick" stands for the ones that check the rules of the code and the words, in seconds: for after every change; "pages" leaves out the slow ones that no page can break, for when nothing but pages changed. All of them are loaded once, and each test gets a copy of that process,
with a data folder of its own: loading the site anew for every test took most of the time."""
import os, pathlib, subprocess, sys, tempfile, time, traceback, unittest

import tests
from model_experiments import engine

AT_ONCE = max(2, (os.cpu_count() or 4) - 2)
LONG = ("tests.test_pages.", "tests.test_ownjobs.", "tests.test_site_access.")      # these begin first, so that none of them is still going when all others are done
QUICK = ["test_scripts", "test_queries.Pages", "test_plain", "test_variants", "test_doors"]
APART = ("jobs", "engine", "open", "sandbox", "site_money")      # the slow ones that open no file of the pages, as a record of every test showed
FEW = 5                                                 # so many failed tests are repeated, one after the other


def ids(suite):
    for t in suite:
        yield from ids(t) if isinstance(t, unittest.TestSuite) else [t]


def play(t, d, out):
    """In the copy. It never comes back from here, also when something breaks."""
    code = 1
    try:
        os.dup2(out.fileno(), 1); os.dup2(out.fileno(), 2)
        os.environ["MODEL_EXPERIMENTS_DATA"], engine.DATA = d, pathlib.Path(d)      # never the real data
        code = int(not unittest.TextTestRunner(sys.stderr).run(unittest.TestSuite([t])).wasSuccessful())
    except BaseException:
        traceback.print_exc()
    finally:
        sys.stdout.flush(); sys.stderr.flush(); os._exit(code)


def every(todo, at_once=AT_ONCE):
    """(name, whether it failed, what it said, seconds) for each test."""
    todo, going, done = todo[::-1], {}, []
    while todo or going:
        while todo and len(going) < at_once:
            t, d, out = todo.pop(), tempfile.TemporaryDirectory(prefix="run-test-", ignore_cleanup_errors=True), tempfile.TemporaryFile()
            sys.stdout.flush(); sys.stderr.flush()
            if not (pid := os.fork()):
                play(t, d.name, out)
            going[pid] = t.id(), d, out, time.monotonic()
        pid, code = os.wait()
        if pid in going:
            name, d, out, t0 = going.pop(pid); out.seek(0); done.append((name, code != 0, out.read().decode(errors="replace"), time.monotonic() - t0)); out.close(); d.cleanup()
    return done


def on_pages():
    return sorted({f.stem for f in pathlib.Path(__file__).parent.glob("test_*.py")} - {f"test_{m}" for m in APART})


def main(mods):
    load, t0 = unittest.defaultTestLoader, time.monotonic(); mods = [x for m in mods for x in (QUICK if m == "quick" else on_pages() if m == "pages" else [m])]
    todo = list(ids(load.loadTestsFromNames(["tests." + m for m in mods]) if mods else load.discover("tests", top_level_dir=".")))
    tests.sealed()
    done = every(sorted(todo, key=lambda t: not t.id().startswith(LONG))); bad = [d for d in done if d[1]]; again = []
    if 0 < len(bad) <= FEW < len(done):                 # on a busy computer a test that waits for something can be too late. Alone it has to pass
        was = {d[0] for d in bad}; new = {d[0]: d for d in every([t for t in todo if t.id() in was], 1)}; done = [new.get(d[0], d) for d in done]; bad = [d for d in done if d[1]]; again = sorted(was - {d[0] for d in bad})
    for n, _, err, _ in bad:
        print(f"--- {n}\n{err[-2500:]}")
    skipped = [n for n, code, err, _ in done if not code and "OK (skipped=" in err]
    print(f"{len(done) - len(bad) - len(skipped)} of {len(done)} tests passed in {time.monotonic() - t0:.0f} s" + f", {len(skipped)} left out: {', '.join(skipped)}" * bool(skipped))
    if again:
        print("Passed only when repeated alone: " + ", ".join(again))
    if slow := [f"{n.removeprefix('tests.')} {s:.0f} s" for n, _, _, s in sorted(done, key=lambda d: -d[3])[:5] if s > 10]:
        print("Slowest: " + ", ".join(slow))
    if len(done) > 200:                                 # seconds of all tests of a module together: what to look at when the whole takes too long
        by = {}; [by.__setitem__(m, by.get(m, 0) + s) for n, _, _, s in done for m in [n.split(".")[1]]]
        print("Seconds by module: " + ", ".join(f"{m.removeprefix('test_')} {s:.0f}" for m, s in sorted(by.items(), key=lambda x: -x[1])[:12]) + f", all {sum(by.values()):.0f}")
    return bool(bad)


if __name__ == "__main__":
    if tests.TESTING:
        sys.exit(main(sys.argv[1:]))
    with tempfile.TemporaryDirectory(prefix="run-test-", ignore_cleanup_errors=True) as d:      # before anything is loaded: the real data is never even named. The last one is for macOS, which stops copies of a process otherwise
        sys.exit(subprocess.run([sys.executable, "-m", "tests.run", *sys.argv[1:]], env={**os.environ, "MODEL_EXPERIMENTS_DATA": d, "MODEL_EXPERIMENTS_TESTS": "1", "OBJC_DISABLE_INITIALIZE_FORK_SAFETY": "YES"}).returncode)
