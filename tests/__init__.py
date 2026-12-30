"""Tests write in a throwaway folder. Without this, those that start a run by themselves would leave it among the owner's own runs in data/, and clean up there too."""
import atexit, functools, hashlib, json, os, shutil, sys, tempfile

TESTING = "unittest" in sys.argv[0] or bool(os.environ.pop("MODEL_EXPERIMENTS_TESTS", None))      # not the tools beside them: dev_site reads real runs. run.py sets the second
if TESTING and "MODEL_EXPERIMENTS_DATA" not in os.environ:
    os.environ["MODEL_EXPERIMENTS_DATA"] = tempfile.mkdtemp(prefix="run-test-"); atexit.register(shutil.rmtree, os.environ["MODEL_EXPERIMENTS_DATA"], True)
if TESTING:      # no test asks the real website
    os.environ["MODEL_EXPERIMENTS_SITE"] = "http://127.0.0.1:1"

from model_experiments import jobs, sandbox      # after MODEL_EXPERIMENTS_DATA is set

CONTENTS = "model-experiments-contents"                         # the label that says what an image was made from
SLOW, SETS = ("paint_shop", "hill_route", "rota", "banquet"), {k: [*s] for k, s in jobs.SETS.items()}
if TESTING:      # these four search for seconds to make one job, which was most of the suite's time. test_jobs tests them, from SETS
    for s in jobs.SETS.values():
        s[:] = [t for t in s if t.__name__ not in SLOW]


@functools.cache
def sealed():
    """The sandbox image that the tests use. Live runs share the image named in model_experiments/sandbox.py, so that name never moves here: it is made only when there is none.
    If sandbox/ is not what it was made from, the tests get an image under a name of their own."""
    made, there = {f: (sandbox.ROOT / "sandbox" / f).read_bytes() for f in ("Dockerfile", "runner.py")}, sandbox.docker("image", "inspect", sandbox.IMAGE, "--format", "{{json .Config.Labels}}")
    now = hashlib.sha256(b"\0".join(made.values())).hexdigest()[:16]
    if not there.returncode:
        was = (json.loads(there.stdout) or {}).get(CONTENTS)
        # one from before there were labels: what it runs is compared instead
        if was == now or not was and sandbox.docker("run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "cat", sandbox.IMAGE, "/runner.py").stdout.encode() == made["runner.py"]:
            return sandbox.IMAGE
        print(f"sandbox/ is not what {sandbox.IMAGE} was made from, so the tests use an image of their own. Before live runs can have it, IMAGE in model_experiments/sandbox.py needs a new number.", file=sys.stderr)
        sandbox.IMAGE = f"{sandbox.LABEL}-tests:{now}"
        if not sandbox.docker("image", "inspect", sandbox.IMAGE).returncode:
            return sandbox.IMAGE
    elif "No such image" not in there.stderr:            # Docker is off, or not here
        raise sandbox.SandboxUnavailable(there.stderr[-500:])
    r = sandbox.docker("build", "-q", "--label", f"{CONTENTS}={now}", "-t", sandbox.IMAGE, str(sandbox.ROOT / "sandbox"), timeout=600)
    if r.returncode:
        raise sandbox.SandboxUnavailable(r.stderr[-500:])
    return sandbox.IMAGE
