"""Host side of the sandbox. Agent code is only ever passed as data to a sealed
container. If the container cannot be used, SandboxUnavailable is raised: there is
no fallback that runs code directly."""
import contextlib, fcntl, json, os, pathlib, re, selectors, socket, subprocess, tempfile, threading, time, uuid
from dataclasses import dataclass, field

from . import INSTALLED, ME
from .db import whole

ROOT = pathlib.Path(__file__).resolve().parent.parent if not INSTALLED else pathlib.Path(__file__).resolve().parent / "files"      # where sandbox/, docs/ and examples/ are. Nothing is written there
IMAGE = "model-experiments-sandbox:10"     # new tag for every change: running runs keep theirs
LABEL = "model-experiments-sandbox"
MAX_CODE = 2_000_000


class SandboxUnavailable(Exception):
    pass


@dataclass
class Result:
    status: str                       # ok | error | timeout | killed | flooded
    error: str | None = None
    stdout: str = ""
    calls: list = field(default_factory=list)   # [{"ok":bool,"value"|"error"}], one per call
    seconds: float = 0.0
    files: dict = field(default_factory=dict)   # with a folder: the files a program changed; unchecked, like all it gives back
    pictures: list = field(default_factory=list)
    sounds: list = field(default_factory=list)
    films: list = field(default_factory=list)


def _env():
    return {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}


def ask(what, **x):
    """On a server the site may not speak to Docker itself: it asks model_experiments/dock.py, which decides what a container may do."""
    q = json.dumps({what: x}).encode() + b"\n"          # first: what cannot be written down is the caller's mistake
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(LONGEST_WAIT + 300); s.connect(os.environ["MODEL_EXPERIMENTS_DOCK"]); s.sendall(q)
            with s.makefile("rb") as f:
                out = json.loads(f.readline() or b"{}")
    except (OSError, ValueError) as e:
        raise SandboxUnavailable(f"the program that starts sandboxes does not answer: {type(e).__name__}") from None
    if "ok" not in out:
        raise SandboxUnavailable(str(out.get("unavailable") or out.get("no") or "the program that starts sandboxes stopped"))
    return out["ok"]


def docker(*args, timeout=60):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, env=_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SandboxUnavailable(f"docker: {type(e).__name__}")


def build():
    r = docker("build", "-q", "-t", IMAGE, str(ROOT / "sandbox"), timeout=600)
    if r.returncode:
        raise SandboxUnavailable(r.stderr[-500:])
    return image_id()


def _drain(pipe):
    try:
        while os.read(pipe.fileno(), 1 << 20):
            pass
    except (OSError, ValueError):
        pass


def image_id(image=None):
    if os.environ.get("MODEL_EXPERIMENTS_DOCK") and not image:
        return ask("image")
    for wait in (.2, .8, 2, 0):                         # while the image is built anew its name points to nothing for a moment
        r = docker("image", "inspect", image or IMAGE, "--format", "{{.Id}}")
        if not r.returncode or image:
            break
        time.sleep(wait)
    if r.returncode and image:
        raise SandboxUnavailable(f"there is no Docker image named {image} on this computer")
    if r.returncode:
        raise SandboxUnavailable(f"sandbox image is missing; run: {ME} build-sandbox")
    return r.stdout.strip()


AT_ONCE = int(os.environ.get("MODEL_EXPERIMENTS_SANDBOXES") or 2 * (os.cpu_count() or 4))      # on the whole machine, whichever runs ask
LONGEST_WAIT = 600


@contextlib.contextmanager
def place(kind="sandboxes", most=None, wait=LONGEST_WAIT):
    """One of the places for sandboxes that all runs on this machine share, or for another kind of program that weighs on it. A lock on a file, so a worker that dies gives its place back."""
    folder, most = pathlib.Path(os.environ.get("MODEL_EXPERIMENTS_DATA") or tempfile.gettempdir()) / f".{kind}-{os.getuid()}", most or AT_ONCE
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    end, first = time.monotonic() + wait, uuid.uuid4().int
    while True:
        for i in range(most):
            f = open(folder / str((first + i) % most), "w")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close(); continue
            try:
                yield
            finally:
                f.close()
            return
        if time.monotonic() > end:
            raise SandboxUnavailable("every place for a sandbox on this machine is taken")
        time.sleep(.05)


class Busy(ValueError):
    """Another process is at it."""


@contextlib.contextmanager
def alone(file, why, wait=0):
    """One process at a time. A lock on a file: it goes with the process that has it, however that ends."""
    pathlib.Path(file).parent.mkdir(parents=True, exist_ok=True); end = time.monotonic() + wait
    with open(file, "w") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except OSError:
                if time.monotonic() >= end:
                    raise Busy(why) from None
                time.sleep(.2)
        yield


FLAGS = [
    "--rm", "-i", "--pull", "never", "--network", "none", "--read-only", "--ipc", "none",
    "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
    "--cpus", "1", "--pids-limit", "16", "--ulimit", "core=0", "--ulimit", "nofile=64",
    "--log-driver", "none", "--label", LABEL,
]


START = ["/usr/bin/env", "-i", "PYTHONHASHSEED=0", "/usr/local/bin/python3", "-s", "-S", "-P", "-B", "/runner.py"]      # as in the image, which gives a program no more than 60 seconds


def run(*a, **k):
    """See run_: this one waits for a place first. No time limit of a program begins before it has one."""
    if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
        k = dict(zip(("code", "entry", "calls"), a)) | k
        if k.pop("image", None) or k.pop("load", None):
            raise SandboxUnavailable("own images work only on one's own computer")
        k["calls"] = [list(c) for c in k.get("calls") or ()]
        try:
            return Result(**ask("run", **k))
        except (ValueError, TypeError) as e:
            return Result("error", f"Bad input: {type(e).__name__}", calls=[{"ok": False, "error": "Not reached"} for _ in k["calls"]])
    with place():
        return run_(*a, **k)


def run_(code, entry=None, calls=(), *, wall_s=10, call_s=2.0, load_s=3.0, memory_mb=256,
        stdout_cap=4000, output_cap=200_000, skills=None, info=None, folder=None, numpy=False, image=None, load=()):
    """Run code; if entry is given, call it once per argument list in calls."""
    calls = [list(c) for c in calls]
    blank = [{"ok": False, "error": "Not reached"} for _ in calls]
    if len(code) > MAX_CODE:
        return Result("error", f"Code is longer than {MAX_CODE} characters", calls=blank)
    try:
        req = json.dumps(dict(code=code, entry=entry, calls=calls, memory_mb=memory_mb,
                              cpu_s=int(wall_s), call_s=call_s, load_s=load_s, stdout_cap=stdout_cap,
                              skills=skills or {}, info=info or {}, folder=folder, load=[*(["numpy"] if numpy else []), *load])).encode()
    except (ValueError, TypeError) as e:
        return Result("error", f"Bad input: {type(e).__name__}", calls=blank)
    name = f"{LABEL}-{uuid.uuid4().hex[:12]}"
    cmd = ["docker", "run", "--name", name, "--memory", f"{memory_mb}m", "--memory-swap", f"{memory_mb}m", *FLAGS, *(["--runtime", os.environ["MODEL_EXPERIMENTS_RUNTIME"]] if os.environ.get("MODEL_EXPERIMENTS_RUNTIME") else []), "--entrypoint", "/usr/bin/timeout", image or IMAGE, "-s", "KILL", str(int(wall_s) + 50), *START]      # the container ends itself even if the engine has crashed
    t0 = time.monotonic()
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env())
    except OSError as e:
        raise SandboxUnavailable(type(e).__name__)
    buf, err, status = b"", b"", "ok"
    try:
        try:
            p.stdin.write(req)
            p.stdin.close()
        except BrokenPipeError:
            pass
        sel = selectors.DefaultSelector()
        sel.register(p.stdout, selectors.EVENT_READ)
        sel.register(p.stderr, selectors.EVENT_READ)
        started = None                # the clock starts when the container is locked
        while sel.get_map():
            limit = (started + wall_s) if started else (t0 + 60)
            left = limit - time.monotonic()
            if left <= 0:
                status = "timeout" if started else "stalled"
                break
            for key, _ in sel.select(min(left, 0.5)):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    sel.unregister(key.fileobj)
                elif key.fileobj is p.stdout:
                    buf += chunk
                    started = started or time.monotonic()
                else:
                    err = (err + chunk)[-2000:]
            if len(buf) > output_cap:
                status = "flooded"
                break
    finally:
        if p.poll() is None and status != "ok":
            # Keep draining: Docker cannot kill a container whose output is blocked.
            for pipe in (p.stdout, p.stderr):
                threading.Thread(target=_drain, args=(pipe,), daemon=True).start()
            docker("kill", name)
        try:
            code_ = p.wait(20)
        except subprocess.TimeoutExpired:
            docker("rm", "-f", name)
            p.kill()
            code_ = p.wait()
        p.stdout.close(); p.stderr.close()
    lines = []
    for raw in buf[:output_cap].split(b"\n"):
        try:
            o = json.loads(raw)
            if isinstance(o, dict):
                lines.append(whole(o))
        except (ValueError, RecursionError):
            pass
    if not lines or lines[0].get("locked") is not True:
        # The lock never took hold, so agent code never ran: an engine fault, not an agent's.
        raise SandboxUnavailable(f"sandbox did not start ({status}, exit {code_}): {err.decode(errors='replace')[-300:]}")
    res = Result(status, calls=blank, seconds=round(time.monotonic() - t0, 3))
    loaded = False
    for o in lines[1:]:
        if "loaded" in o:
            loaded = o["loaded"] is True
            if not loaded:
                res.status, res.error = "error", str(o.get("error"))[:500]
        elif folder and isinstance(o.get("files"), dict):
            res.files = o["files"]
        elif folder and isinstance(o.get("pictures"), list) and isinstance(o.get("sounds"), list):
            res.pictures, res.sounds, res.films = o["pictures"], o["sounds"], o["films"] if isinstance(o.get("films"), list) else []
        elif "stdout" in o:
            res.stdout = str(o["stdout"])[:stdout_cap + 50]
        elif type(o.get("i")) is int and 0 <= o["i"] < len(calls):
            ok = o.get("ok") is True
            res.calls[o["i"]] = {"ok": True, "value": o.get("value")} if ok else {"ok": False, "error": str(o.get("error"))[:400]}
    if status == "ok" and code_ != 0:
        res.status = "killed"
        res.error = "The program was stopped: memory or CPU limit"
    elif status in ("timeout", "flooded"):
        res.error = {"timeout": "The program exceeded the time limit", "flooded": "The program printed too much"}[status]
    return res


class Numpy:
    """The same sandbox with numpy loaded, for runs that have it. In the others `import numpy` fails as it always did."""
    def __init__(self, inner):
        self.inner = inner

    def run(self, *a, **k):
        return self.inner.run(*a, numpy=True, **k)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class Own:
    """The same sandbox around somebody's own image, on their own computer: ours with more packages in it. {image, load: names to import}.
    The lock, the missing network and all limits stay, because they are set from outside and by our runner in that image."""
    def __init__(self, own):
        self.own = dict(image=own["image"], load=own.get("load") or [])

    def run(self, *a, **k):
        return run(*a, **{"wall_s": 20, **k, **self.own})

    def image_id(self):
        return image_id(self.own["image"])

    def healthcheck(self):
        self.image_id(); healthcheck(self.own)


def own(x):
    """The setting, checked. Raises ValueError."""
    if x is None:
        return None
    if not isinstance(x, dict) or set(x) - {"image", "load"} or not re.fullmatch(r"[a-z0-9][\w./-]{0,120}(:[\w.-]{1,60})?", str(x.get("image"))):
        raise ValueError('sandbox is {"image": "my-sandbox:1", "load": ["scipy"]}')
    if not isinstance(x.get("load") or [], list) or len(x.get("load") or []) > 20 or not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z_]\w{0,60}(\.\w{1,60}){0,4}", n) for n in x.get("load") or []):
        raise ValueError("load names up to 20 packages, as in an import")
    return x


def healthcheck(more={}):
    r = run("def f(x):\n    return x + 1", "f", [[1]], **({"wall_s": 30, **more} if more else {}))
    if r.calls != [{"ok": True, "value": 2}]:
        raise SandboxUnavailable(f"healthcheck failed: {r}")
