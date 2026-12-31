"""A computer that the agents of one run share. They are root on it, what they start goes on running between their turns, and it lasts as long as
the run. Around it stands the same wall as around every program of an agent: a sealed container without a network, without any right
outside itself, and with a limit on memory, processors and disk. It is never given a key, a file of this computer or the log of the run.
Files in /shared are the shared files of the run and go into its records; the rest of the disk is gone when the run ends."""
import json, os, re, subprocess, threading, time

from . import ME, sandbox

IMAGE = os.environ.get("MODEL_EXPERIMENTS_COMPUTER") or "model-experiments-computer:2"
DISK = 20                                               # gigabytes
MOST = 400_000_000                                      # bytes of one answer
IDLE = 6 * 3600                                         # it stops by itself so long after its last command
CAPS = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID", "KILL")      # what root needs among its own files and programs
FLAGS = ["--rm", "-d", "--init", "--pull", "never", "--network", "none", "--cap-drop", "ALL", *(x for c in CAPS for x in ("--cap-add", c)), "--security-opt", "no-new-privileges", "--user", "0:0",
         "--pids-limit", "4000", "--ulimit", "core=0", "--ulimit", "nofile=65536", "--ulimit", f"fsize={DISK * 10 ** 9 // 2}", "--shm-size", "512m", "--log-driver", "none", "--label", sandbox.LABEL, "--label", sandbox.LABEL + "-computer"]
ALIVE = f"while [ $(($(date +%s) - $(stat -c %Y /var/lib/shared/used 2>/dev/null || stat -c %Y /computer.py))) -lt {IDLE} ]; do sleep 60; done"
locks, known, held, lock = {}, [0, False], [0, False], threading.Lock()


def called(run):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", run):
        raise ValueError("no such run")
    return f"{sandbox.LABEL}-computer-{run}"


def quota():
    """Can Docker itself hold a container to its size on this disk? What it says about that is remembered; any other failure, such as a Docker that did not answer, only for a minute."""
    if time.monotonic() > held[0]:
        r = sandbox.docker("run", "--rm", "--pull", "never", "--network", "none", "--storage-opt", f"size={DISK}G", "--entrypoint", "/bin/true", IMAGE)
        held[:] = float("inf") if r.returncode == 0 or re.search("storage|quota", r.stderr or "", re.I) else time.monotonic() + 60, r.returncode == 0
    return held[1]


def there():
    """Whether agents can have a computer here. On a server, which strangers use, only where the disk itself keeps each one to its size."""
    if time.monotonic() > known[0]:
        try:
            known[1] = bool(sandbox.ask("image", computer=True) if os.environ.get("MODEL_EXPERIMENTS_DOCK") else sandbox.image_id(IMAGE) and (not os.environ.get("MODEL_EXPERIMENTS_RUNTIME") or quota()))
        except sandbox.SandboxUnavailable:
            known[1] = False
        known[0] = time.monotonic() + 60
    return known[1]


def ready():
    if not there():
        raise sandbox.SandboxUnavailable(f"this computer cannot give agents one of their own yet: {ME} build-sandbox --computer (once, several GB)")


def build():
    r = sandbox.docker("build", "-q", "-t", IMAGE, "-f", str(sandbox.ROOT / "sandbox/computer.Dockerfile"), str(sandbox.ROOT / "sandbox"), timeout=7200)
    if r.returncode:
        raise sandbox.SandboxUnavailable(r.stderr[-500:])
    return sandbox.image_id(IMAGE)


def runs(name):
    return sandbox.docker("inspect", "--format", "{{.State.Running}}", name).stdout.strip() == "true"


def start(name, memory_mb, cpus):
    most = int(os.environ.get("MODEL_EXPERIMENTS_COMPUTERS") or 20)
    if len(sandbox.docker("ps", "-q", "--filter", f"label={sandbox.LABEL}-computer").stdout.split()) >= most:
        raise sandbox.SandboxUnavailable(f"all {most} computers for agents on this machine are in use")
    r = sandbox.docker("run", "--name", name, *FLAGS, "--memory", f"{memory_mb}m", "--memory-swap", f"{memory_mb}m", "--cpus", str(min(cpus, os.cpu_count() or 1)), *(["--storage-opt", f"size={DISK}G"] if quota() else []),
                       *(["--runtime", os.environ["MODEL_EXPERIMENTS_RUNTIME"]] if os.environ.get("MODEL_EXPERIMENTS_RUNTIME") else []), "--entrypoint", "/bin/sh", IMAGE, "-c", f"touch /tmp/began; {ALIVE.replace('/computer.py', '/tmp/began')}")
    if r.returncode:
        raise sandbox.SandboxUnavailable(f"the computer did not start: {r.stderr[-300:]}")


def do(run, command, put, gone, going, wait=60, output=20_000, each=30_000_000, all=200_000_000, memory_mb=4096, cpus=4, look=None):
    """One command. put: {name: text} new in the shared files since the last one; going: whether it had the others already.
    Gives {fresh: True} if it did not, because the computer was started anew: ask again with every file."""
    if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
        return checked(sandbox.ask("computer", run=run, command=command, put=put, gone=gone, going=going, wait=wait, output=output, each=each, all=all, memory_mb=memory_mb, cpus=cpus, look=look), output)
    name = called(run)
    with lock:
        mine = locks.setdefault(name, threading.Lock())
    with mine:
        if not runs(name):
            start(name, memory_mb, cpus)
    q = json.dumps(dict(command=command, put=put, gone=gone, going=going, wait=wait, output=output, each=each, all=all, look=look)).encode()
    try:
        p = subprocess.Popen(["docker", "exec", "-i", name, "/usr/bin/env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "python3", "-I", "-B", "-c", (sandbox.ROOT / "sandbox/computer.py").read_text()],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=sandbox._env())
    except OSError as e:
        raise sandbox.SandboxUnavailable(type(e).__name__) from None
    late = threading.Timer(wait + 180, p.kill); late.daemon = True; late.start()
    def give():
        try:
            p.stdin.write(q); p.stdin.close()
        except (OSError, ValueError):
            pass
    threading.Thread(target=give, daemon=True).start()
    try:
        raw = p.stdout.read(MOST + 1)
    finally:
        late.cancel(); p.kill(); p.wait(); p.stdout.close()
    if not quota() and (size := grown(name)) > DISK * 10 ** 9:
        close(run)
        return dict(said=f"The disk was full: it holds {DISK} GB. The computer was started anew, and only the shared files are still there", code=None, stopped=True, new={}, gone=[], large=[])
    try:
        o = json.loads(raw) if len(raw) <= MOST else None
    except (ValueError, RecursionError):
        o = None
    if not isinstance(o, dict):
        if not runs(name):
            return dict(said="The computer stopped, perhaps because its memory was full. It starts anew with the next command, and only the shared files are still there", code=None, stopped=True, new={}, gone=[], large=[])
        return dict(said="The command gave no readable answer", code=None, new={}, gone=[], large=[])
    return checked(o, output)


def checked(o, output):
    """Everything on that computer belongs to the agents, so an answer from it is worth what any text of theirs is."""
    if o.get("fresh") is True:
        return dict(fresh=True)
    whole = lambda v: v if type(v) is int and 0 <= v < 10 ** 12 else None
    seen = o.get("seen")
    if isinstance(seen, list):
        seen = seen if len(seen) == 3 and all(type(x) is int and 0 < x <= 1280 for x in seen[:2]) and isinstance(seen[2], str) else None
    return dict(job=whole(o.get("job")), code=o.get("code") if type(o.get("code")) is int else None, said=str(o.get("said") or "")[-output:], size=whole(o.get("size")) or 0, seconds=o["seconds"] if type(o.get("seconds")) in (int, float) else 0,
                stopped=o.get("stopped") is True, anew=o.get("fresh_start") is True, new={k: v for k, v in o["new"].items() if isinstance(v, str)} if isinstance(o.get("new"), dict) else {}, gone=[x for x in o["gone"] if isinstance(x, str)] if isinstance(o.get("gone"), list) else [],
                large=[str(x)[:200] for x in o["large"][:20]] if isinstance(o.get("large"), list) else [], seen=seen if isinstance(seen, list) else str(seen)[:200] if seen else None)


def grown(name):
    r = sandbox.docker("inspect", "--size", "--format", "{{.SizeRw}}", name)
    return int(r.stdout) if r.stdout.strip().isdigit() else 0


def close(run):
    if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
        return sandbox.ask("computer", run=run, close=True)
    sandbox.docker("rm", "-f", called(run))
