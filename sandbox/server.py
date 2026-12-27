"""Runs the server.py that agents wrote for a page of theirs: beside their browser while they play, and in a container of its own while people play.
It is the same program in both. One JSON line comes in for each moment and one goes out. The lock is that of runner.py; the only thing more that this
program may do is read what it is told. Everything printed here is untrusted by the host.

The agents' program defines join(player), leave(player), message(player, data) and tick(), each only if it wants to, and has send(to, data) and store."""
import json, random, signal, sys, time

own = {}
_src = open("/runner.py").read()
exec(compile(_src[:_src.rindex("\nmain()")], "/runner.py", "exec"), own)      # its tools and its lock, without its main()
own["ALLOW"]["read"] = (63, 0)                          # nothing but the standard input is open, and nothing can be opened
MOST_OUT, MOST_STORE, MOST_SAID = 200_000, 200_000, 2000


def main():
    q = json.loads(sys.stdin.buffer.readline())
    r = own["resource"]; mem = q.get("memory_mb", 192) * 1024 * 1024
    r.setrlimit(r.RLIMIT_AS, (mem, mem)); r.setrlimit(r.RLIMIT_CORE, (0, 0)); r.setrlimit(r.RLIMIT_NPROC, (0, 0))
    signal.signal(signal.SIGALRM, own["on_alarm"])
    if q.get("seed") is not None:
        random.seed(q["seed"])
    inp, out, clock = sys.stdin.buffer, sys.stdout, [0]
    if not own["lock"]():
        sys.exit(97)
    print(json.dumps({"locked": True}), flush=True)
    time.time = time.monotonic = time.perf_counter = lambda: clock[0] / 1000      # the clock of the game: it stands still while agents think
    cap = own["Capped"](MOST_SAID); sys.stdout = sys.stderr = cap
    sent, store = [], q.get("store") if isinstance(q.get("store"), dict) else {}

    def send(to, data):
        """to: a player, the id of one, a list of them, or None for all."""
        many = to if isinstance(to, (list, tuple, set)) else [to]
        sent.append([None if to is None else [str(x["id"]) if isinstance(x, dict) else str(x) for x in many], json.dumps(data, allow_nan=False)])
        if sum(len(d) for _, d in sent) > MOST_OUT:
            sent.clear(); raise ValueError(f"more than {MOST_OUT} characters sent at one moment")

    space = {"__name__": "server", "send": send, "store": store}
    folder = own["Folder"](dict(q["files"])); no = lambda *_, **__: None
    folder.space = {"files": folder.files, "show": no, "sound": no, "speak": no, "film": no, "use": no}; sys.meta_path.insert(0, folder); space["files"] = folder.files

    def call(f, *a):
        signal.setitimer(signal.ITIMER_REAL, 1)
        try:
            f(*a); return None
        except BaseException as e:
            return own["describe"](e)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)

    fault, kept, players = call(lambda: exec(compile(q["files"]["server.py"], "<file server.py>", "exec"), space)), json.dumps(store), {}
    print(json.dumps({"loaded": fault is None, "error": fault, "ticks": callable(space.get("tick"))}), file=out, flush=True)
    while line := inp.readline():
        m = json.loads(line); clock[0] = m["t"]; sent.clear(); faults = []
        for what, who, *more in m["in"]:
            if what == "join":
                players[who["id"]] = who
            p = players.get(who["id"] if what == "join" else who)
            if what != "tick" and p is None:
                continue
            f = space.get(what)
            if callable(f) and (e := call(f, *([] if what == "tick" else [p, *more]))):
                faults.append(f"{what}: {e}")
            if what == "leave":
                players.pop(who, None)
        o = {"out": sent}
        try:
            s = json.dumps(space["store"] if isinstance(space.get("store"), dict) else store, allow_nan=False)
            if s != kept:
                if len(s) > MOST_STORE:
                    faults.append(f"store was not kept: it is longer than {MOST_STORE} characters")
                else:
                    o["store"] = kept = s
        except (ValueError, TypeError, RecursionError, MemoryError) as e:
            faults.append(f"store was not kept: {own['describe'](e)}")
        if faults:
            o["faults"] = faults[:5]
        if cap.parts:
            o["said"] = cap.text(); cap.parts, cap.left, cap.cut = [], MOST_SAID, False
        print(json.dumps(o), file=out, flush=True)


main()
