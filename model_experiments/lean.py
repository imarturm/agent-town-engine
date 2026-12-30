"""Proofs in Lean 4. A statement is proved when Lean's kernel accepts the proof of exactly this statement, resting on nothing but the three
usual axioms. Nobody's word counts for that, and no AI judges it.

A proof is a program too: while Lean reads it, it can run anything and print anything. So it is read in a container without a network, and what
comes out is believed only after a second container, in which no text of anybody's runs, has replayed it through the kernel (sandbox/lean.py)."""
import functools, json, os, re, subprocess, threading, time, uuid

from . import ME, sandbox

IMAGE = "model-experiments-lean:1"                             # Lean 4.37.1. A new tag for every change
AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
GOAL, PROOF, SAID, FILE = 4000, 20_000, 3000, 30_000_000      # characters, bytes
MEMORY, SECONDS = 2048, 60
places = threading.BoundedSemaphore(2)                  # each takes up to 2 GB
FLAGS = ["--rm", "-i", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp:size=96m,mode=1777,noexec,nosuid,nodev", "--ipc", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
         "--user", "65534:65534", "--cpus", "1", "--pids-limit", "64", "--ulimit", "core=0", "--ulimit", "nofile=16384", "--memory", f"{MEMORY}m", "--memory-swap", f"{MEMORY}m", "--log-driver", "none", "--label", sandbox.LABEL]


def build():
    r = sandbox.docker("build", "-q", "-t", IMAGE, "-f", str(sandbox.ROOT / "sandbox/lean.Dockerfile"), str(sandbox.ROOT / "sandbox"), timeout=3600)
    if r.returncode:
        raise sandbox.SandboxUnavailable(r.stderr[-500:])
    return r.stdout.strip()


known = [0, False]                                      # until when the answer below holds, and the answer


def there():
    """Whether this computer has the image, which it has not where Docker does not answer. Asked once a minute at most."""
    if time.monotonic() > known[0]:
        try:
            known[1] = sandbox.ask("image", lean=True) is True if os.environ.get("MODEL_EXPERIMENTS_DOCK") else sandbox.docker("image", "inspect", IMAGE, "--format", "{{.Id}}").returncode == 0
        except sandbox.SandboxUnavailable:
            known[1] = False
        known[0] = time.monotonic() + 60
    return known[1]


def ready():
    if not there():
        raise sandbox.SandboxUnavailable(f"this computer cannot check proofs yet: {ME} build-sandbox --lean (once, about 3.5 GB)")


def step(**req):
    """One container, one step."""
    if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
        return sandbox.ask("lean", **req)
    name = f"{sandbox.LABEL}-lean-{uuid.uuid4().hex[:12]}"
    cmd = ["docker", "run", "--name", name, *FLAGS, *(["--runtime", os.environ["MODEL_EXPERIMENTS_RUNTIME"]] if os.environ.get("MODEL_EXPERIMENTS_RUNTIME") else []), IMAGE]
    with places:
        try:
            r = subprocess.run(cmd, input=json.dumps({**req, "seconds": SECONDS}).encode(), capture_output=True, timeout=SECONDS * 2 + 60, env=sandbox._env())
        except OSError as e:
            raise sandbox.SandboxUnavailable(type(e).__name__)
        except subprocess.TimeoutExpired:
            sandbox.docker("kill", name)
            return dict(ok=False, said="Lean did not finish in time")
    first, _, rest = r.stdout.partition(b"\n")
    if first.strip() != b'{"locked": true}':
        raise sandbox.SandboxUnavailable(f"Lean did not start: {r.stderr.decode(errors='replace')[-300:]}")
    try:
        out = json.loads(rest.strip().rpartition(b"\n")[2]) if len(rest) < 2 * FILE else None
    except (ValueError, RecursionError):
        out = None
    return out if isinstance(out, dict) else dict(ok=False, said="Lean was stopped: memory or time limit")


class Unread(Exception):
    """Lean did not take the statement."""


def text(v, most, what):
    if not isinstance(v, str) or not 0 < len(v.strip()) <= most:
        raise ValueError(f"{what} needs 1 to {most:,} characters")
    return v.strip()


@functools.lru_cache(64)
def compiled(goal):
    """Only what worked is remembered: a step that ran out of time on a busy computer says nothing about the statement."""
    x = step(step="goal", goal=goal)
    if x.get("ok") is not True or not isinstance(x.get("goal"), str):
        raise Unread(said(x))
    return x["goal"]


def said(x):
    return str(x.get("said") or "Lean gave no reason").replace("Solution.lean:", "line ").replace("Goal.lean:", "statement, line ").strip()[:SAID]


def whole(proof):
    """The file that Lean reads. `by ...` and other terms prove the statement; whoever needs more writes a file with `theorem solution : Goal`."""
    if not re.search(r"^\s*(?:@\[[^\]]*\]\s*)?theorem\s+solution\b", proof, re.M):
        return f"import Goal\n\ntheorem solution : Goal :=\n{proof}\n"
    lines = proof.split("\n"); n = sum(1 for _ in __import__("itertools").takewhile(lambda l: not l.strip() or l.startswith(("import ", "--")), lines))
    return "\n".join(["import Goal", *lines[:n], *lines[n:]]) + "\n"


def prove(goal, proof):
    """{ok, said, goal}: ok only if the kernel accepts it. goal: the statement as Lean itself writes it out, from what was checked and not from anybody's text."""
    goal, proof = text(goal, GOAL, "The statement"), text(proof, PROOF, "The proof")
    try:
        a = compiled(goal)
    except Unread as e:
        return dict(ok=False, said=f"The statement is not valid Lean. {e}", goal="")
    b = step(step="prove", goal=a, proof=whole(proof))
    if b.get("ok") is not True or not isinstance(b.get("solution"), str):
        return dict(ok=False, said=said(b), goal=goal)
    c = step(step="check", goal=a, solution=b["solution"])
    if c.get("ok") is not True:
        return dict(ok=False, said="Lean's kernel does not accept it. " + said(c), goal=goal)
    if c.get("right") is not True:
        return dict(ok=False, said="It does not prove this statement: there must be a theorem named solution whose type is Goal", goal=goal)
    if more := sorted(set(c.get("axioms") or []) - AXIOMS):
        return dict(ok=False, said="It rests on " + ", ".join(more)[:300], goal=str(c.get("goal"))[:GOAL])
    return dict(ok=True, said="Lean accepts the proof", goal=str(c.get("goal"))[:GOAL])
