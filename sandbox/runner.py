"""Runs inside the container. Reads one JSON request on stdin, locks itself down,
then runs untrusted code. Every line it prints is untrusted by the host.

Order matters: read the request and import the allowed modules first, lock the
kernel filter second, run agent code last. After the lock there is no way to open
a file, make a socket, or start a process, so nothing depends on Python-level checks.
"""
import ctypes, importlib, importlib.abc, importlib.machinery, io, json, platform, resource, signal, struct, sys, traceback

# Modules agent code may import. They are loaded before the lock; anything else
# fails afterwards because the import system cannot open files.
import abc, array, base64, binascii, bisect, calendar, cmath, collections, collections.abc  # noqa
import contextlib, copy, csv, dataclasses, datetime, decimal, difflib, enum, fractions  # noqa
import functools, graphlib, hashlib, heapq, hmac, itertools, math, numbers, operator, pprint  # noqa
import random, re, statistics, string, textwrap, time, types, typing, unicodedata, uuid, zlib  # noqa
import _strptime, encodings.ascii, encodings.latin_1, encodings.idna, encodings.utf_16  # noqa
import linecache, tokenize, ast  # noqa

ALLOW = {  # name: (aarch64, x86_64)
    "close": (57, 3), "fstat": (80, 5), "lseek": (62, 8), "mmap": (222, 9),
    "mprotect": (226, 10), "munmap": (215, 11), "brk": (214, 12), "mremap": (216, 25),
    "madvise": (233, 28), "rt_sigaction": (134, 13), "rt_sigprocmask": (135, 14),
    "rt_sigreturn": (139, 15), "sigaltstack": (132, 131), "futex": (98, 202),
    "sched_yield": (124, 24), "nanosleep": (101, 35), "clock_nanosleep": (115, 230),
    "clock_gettime": (113, 228), "gettimeofday": (169, 96), "setitimer": (103, 38),
    "getpid": (172, 39), "getrandom": (278, 318), "restart_syscall": (128, 219),
    "exit": (93, 60), "exit_group": (94, 231),
}
WRITE = (64, 1)
ARCH = {"aarch64": (0, 0xC00000B7), "x86_64": (1, 0xC000003E)}


def lock():
    col, arch = ARCH[platform.machine()]
    RET_ALLOW, RET_EPERM, RET_KILL = 0x7FFF0000, 0x00050001, 0x80000000
    LD, JEQ, RET = 0x20, 0x15, 0x06
    ins = [(LD, 0, 0, 4), (JEQ, 1, 0, arch), (RET, 0, 0, RET_KILL), (LD, 0, 0, 0)]
    for nums in ALLOW.values():
        ins += [(JEQ, 0, 1, nums[col]), (RET, 0, 0, RET_ALLOW)]
    # write() is allowed to fd 1 only.
    ins += [(JEQ, 0, 3, WRITE[col]), (LD, 0, 0, 16), (JEQ, 0, 1, 1), (RET, 0, 0, RET_ALLOW)]
    ins += [(RET, 0, 0, RET_EPERM)]
    raw = ctypes.create_string_buffer(b"".join(struct.pack("<HBBI", *i) for i in ins))

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    libc = ctypes.CDLL(None, use_errno=True)
    prctl = libc.prctl
    prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4
    prog = Prog(len(ins), ctypes.cast(raw, ctypes.c_void_p))
    if prctl(38, 1, 0, 0, 0) != 0:                                    # NO_NEW_PRIVS
        return False
    if prctl(22, 2, ctypes.addressof(prog), 0, 0) != 0:               # SECCOMP_MODE_FILTER
        return False
    try:                                                              # prove it took
        open("/etc/hostname").close()
        return False
    except PermissionError:
        return True


class Timeout(BaseException):
    pass


def on_alarm(*_):
    raise Timeout()


class Capped(io.TextIOBase):
    def __init__(self, cap):
        self.parts, self.left, self.cut = [], cap, False

    def writable(self):
        return True

    def write(self, s):
        s = str(s)
        if len(s) > self.left:
            self.cut = True
        if self.left > 0:
            self.parts.append(s[: self.left])
            self.left -= min(len(s), self.left)
        return len(s)

    def text(self):
        return "".join(self.parts) + ("\n[output cut]" if self.cut else "")


def describe(e):
    if isinstance(e, Timeout):
        return "Timeout: exceeded the time limit"
    line = ""
    for f in traceback.extract_tb(e.__traceback__):
        if f.filename == "<agent>":
            line = f" (line {f.lineno})"
        elif f.filename.startswith("<file "):
            line = f" ({f.filename[6:-1]}, line {f.lineno})"
    return f"{type(e).__name__}: {str(e)[:300]}{line}"


def make_use(bundle, info):
    """use(name, input): run a published skill from inside a program. It works on a copy of
    the skill's saved state, so nothing it changes is kept."""
    loaded = {}

    def use(name, input=None):
        key = str(name).lower()
        if key not in bundle:
            raise KeyError(f"the skill {name!r} was not listed for this program")
        if key not in loaded:
            ns = {"__name__": "skill", "use": use}
            exec(compile(bundle[key]["code"], f"<skill {key}>", "exec"), ns)
            loaded[key] = ns
        return loaded[key]["run"](input, copy.deepcopy(bundle[key]["state"]), {**info, "credits": 0})[0]
    return use


class Folder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The world's shared files, only ever as texts in memory: a dictionary, and imports of the .py ones."""
    def __init__(self, files):
        self.files, self.before = files, dict(files)

    def find_spec(self, name, path=None, target=None):
        return importlib.machinery.ModuleSpec(name, self) if isinstance(self.files.get(f"{name}.py".lower()), str) else None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = module.__name__.lower() + ".py"
        module.__dict__.update({k: self.space[k] for k in ("files", "show", "sound", "speak", "film", "use")})
        exec(compile(self.files[name], f"<file {name}>", "exec"), module.__dict__)

    def changed(self):
        now = {k: v for k, v in self.files.items() if self.before.get(k) != v}
        return {**now, **{k: "" for k in self.before if k not in self.files}}


def makers(most):
    """show and sound: they only collect numbers. The host checks them again and makes the picture itself."""
    made = {"pictures": [], "sounds": [], "films": []}

    def flat(rows):
        rows = [list(r) for r in rows]
        h, w = len(rows), len(rows[0]) if rows else 0
        if not (0 < w <= most["width"] and 0 < h <= most["height"]) or any(len(r) != w for r in rows):
            raise ValueError(f"a picture is a list of equally long rows of pixels, at most {most['width']} wide and {most['height']} high")
        raw = bytearray()
        for r in rows:
            for p in r:
                a, b, c = p
                raw += bytes((min(255, max(0, int(a))), min(255, max(0, int(b))), min(255, max(0, int(c)))))
        return w, h, raw

    def show(rows):
        if len(made["pictures"]) >= most["pictures"]:
            raise ValueError(f"one run can make at most {most['pictures']} pictures")
        w, h, raw = flat(rows)
        made["pictures"].append([w, h, base64.b64encode(raw).decode()])

    def film(frames, fps=12):
        """Frames are taken one by one, so a generator needs little memory."""
        fps = int(fps)
        if not most.get("film"):
            raise ValueError("films are not available here")
        if made["films"]:
            raise ValueError("one run can make one film")
        if not 1 <= fps <= 24:
            raise ValueError("a film has 1 to 24 frames a second")
        pack, out, size, n = zlib.compressobj(6), [], None, 0
        for rows in frames:
            w, h, raw = flat(rows)
            if size and (w, h) != size:
                raise ValueError("all frames of a film have the same size")
            size, n = (w, h), n + 1
            if n * w * h > most["film"]:
                raise ValueError(f"a film has at most {most['film']} pixels in all its frames together")
            out.append(pack.compress(bytes(raw)))
        if n < 2:
            raise ValueError("a film has at least 2 frames")
        out.append(pack.flush())
        made["films"].append([*size, fps, n, base64.b64encode(b"".join(out)).decode()])

    def sound(samples, rate=8000):
        samples, rate = list(samples), int(rate)
        top = most.get("rate", 8000)
        if not 1000 <= rate <= top or not 0 < len(samples) <= rate * most["seconds"]:
            raise ValueError(f"a sound has 1000 to {top} samples a second and lasts at most {most['seconds']} seconds")
        if len(made["sounds"]) >= most.get("sounds", 1):
            raise ValueError(f"one run can make at most {most.get('sounds', 1)} sounds")
        made["sounds"].append([rate, base64.b64encode(struct.pack(f"<{len(samples)}h", *(int(32767 * min(1.0, max(-1.0, float(x)))) for x in samples))).decode()])
    return made, show, sound, film


VOICES = {"woman": "af_heart", "man": "am_michael", "woman 2": "af_bella", "man 2": "am_fenrir"}
OLD = {"scot": "man 2", "robot": "man 2"}               # names that programs of older runs use
# How espeak-ng writes sounds, and how the voices were taught to read them.
SOUNDS = [("a^ɪ", "I"), ("a^ʊ", "W"), ("d^ʒ", "ʤ"), ("e^ɪ", "A"), ("t^ʃ", "ʧ"), ("ɔ^ɪ", "Y"), ("ə^l", "ᵊl"), ("o^ʊ", "O"), ("ə^ʊ", "Q"), ("ɚ", "əɹ"), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"), ("ː", ""), ("ʲ", ""), ("r", "ɹ"), ("ɐ", "ə"), ("^", "")]


def load_voices(seconds):
    """speak(). Everything is loaded and used once now, because nothing can open a file or start a thread after the lock."""
    try:
        import numpy, onnxruntime as ort
        o = ort.SessionOptions(); o.intra_op_num_threads = o.inter_op_num_threads = 1; o.log_severity_level = 4
        model = ort.InferenceSession("/voices/model.onnx", o, providers=["CPUExecutionProvider"])
        signs = json.load(open("/voices/tokenizer.json"))["model"]["vocab"]
        styles = {name: numpy.fromfile(f"/voices/{x}.bin", numpy.float32).reshape(-1, 1, 256) for name, x in VOICES.items()}
        lib = ctypes.CDLL("libespeak-ng.so.1"); lib.espeak_TextToPhonemes.restype = ctypes.c_char_p
        if lib.espeak_Initialize(1, 0, None, 0) < 0 or lib.espeak_SetVoiceByName(b"en-us"):
            return no_voices
    except (OSError, ImportError):                      # an image of somebody's own, made before there were voices
        return no_voices

    def sounds(text):
        """The words as signs for sounds, each part with the mark that ends it."""
        out = []
        for words, mark in re.findall(r"([^.,!?;:]+)([.,!?;:]*)", text):
            at, said = ctypes.c_char_p(words.encode("ascii")), []
            while at.value:
                said.append((lib.espeak_TextToPhonemes(ctypes.byref(at), 1, ord("^") << 8 | 0x82) or b"").decode("utf-8", "ignore"))
            said = " ".join(" ".join(said).split())
            for a, b in SOUNDS:
                said = said.replace(a, b)
            out.append(said + mark[:1])
        return [signs[c] for c in " ".join(out) if c in signs][:508]

    def say(text, voice, speed):
        ids = sounds(text)
        return model.run(None, {"input_ids": numpy.array([[0, *ids, 0]], numpy.int64), "style": styles[voice][len(ids)], "speed": numpy.full(1, speed, numpy.float32)})[0].ravel()
    say("Hello.", "woman", 1)

    def speak(text, voice="woman", speed=1, rate=16000):
        text, voice, speed, rate = str(text), OLD.get(voice, voice), float(speed), int(rate)
        if voice not in styles:
            raise ValueError("the voices are " + ", ".join(styles))
        if not .5 <= speed <= 2 or not 1000 <= rate <= 48000:
            raise ValueError("speed is from 0.5 to 2, and rate from 1000 to 48000")
        for a, b in zip("\u2018\u2019\u201c\u201d\u2013\u2014\u2026", ("'", "'", '"', '"', ", ", ", ", "...")):
            text = text.replace(a, b)
        text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
        if any(c.isalpha() and not c.isascii() for c in text) or not any(c.isalnum() and c.isascii() for c in text):
            raise ValueError("speak reads English words and numbers, and there are none in this text, or other letters too")
        if len(text) > 40 * seconds * speed:            # nobody speaks that fast, so it is not even begun
            raise ValueError(f"this text takes longer than {seconds} seconds to say")
        # A piece at a time: the time limit can only stop a program between two of them, and the voices take about 500 sounds at once.
        words = [w[i:i + 40] for w in re.sub(r"[^ -~]+", " ", text).split() for i in range(0, len(w), 40)]
        pieces, size = [[]], 0
        for w in words:
            if pieces[-1] and (size > 200 or size > 60 and pieces[-1][-1][-1] in ".!?"):
                pieces.append([]); size = 0
            pieces[-1].append(w); size += len(w) + 1
        own, out, long = 24000, [], 0
        for p in pieces:
            if any(c.isalnum() for w in p for c in w):
                out.append(say(" ".join(p), voice, speed)); long += len(out[-1])
            if long > own * seconds:
                raise ValueError(f"this text takes longer than {seconds} seconds to say")
        raw = numpy.concatenate(out).clip(-1, 1)
        return (raw if rate == own else numpy.interp(numpy.arange(len(raw) * rate // own) * own / rate, numpy.arange(len(raw)), raw)).tolist()
    return speak


def no_voices(*_, **__):
    raise ValueError("speech is not available here")


def load_packages(names):
    """numpy, and what somebody put into an image of their own. All of it is loaded now, because nothing can open a file after the lock."""
    import os, site
    os.environ["OPENBLAS_NUM_THREADS"] = "1"            # no threads can be started here
    sys.path += site.getsitepackages()
    if "numpy" in names:
        import numpy, numpy.fft, numpy.linalg, numpy.ma, numpy.polynomial, numpy.random  # noqa
        numpy.random.default_rng(0).random(1)
        repr(numpy.eye(2) @ numpy.eye(2))
    for n in names:
        importlib.import_module(n)
    del os.environ["OPENBLAS_NUM_THREADS"]


def main():
    req = json.loads(sys.stdin.buffer.read())
    out = sys.stdout
    mem, speak = req["memory_mb"] * 1024 * 1024, no_voices
    wants = req.get("folder") or {}; talks = wants.get("speak") and ("speak" in req["code"] or any("speak" in t for t in wants["files"].values() if isinstance(t, str)))
    if req.get("load") or talks:
        load_packages([*(req.get("load") or []), *["numpy"] * bool(talks)])      # before the limit, which then counts from here; the container's own limit on real memory holds all along
        speak = load_voices(wants["seconds"]) if talks else no_voices
        mem += int(open("/proc/self/statm").read().split()[0]) * resource.getpagesize()
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_CPU, (req["cpu_s"], req["cpu_s"] + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    signal.signal(signal.SIGALRM, on_alarm)
    if not lock():
        sys.exit(97)

    def emit(obj):
        try:
            s = json.dumps(obj, allow_nan=False)
        except BaseException as e:
            s = json.dumps({"i": obj.get("i"), "ok": False, "error": "Result is not plain JSON data: " + type(e).__name__})
        out.write(s + "\n")
        out.flush()

    emit({"locked": True})
    cap = Capped(req["stdout_cap"])
    sys.stdout = sys.stderr = cap
    space = {"__name__": "__main__", "use": make_use(req.get("skills") or {}, req.get("info") or {})}
    folder = None
    if req.get("folder"):
        folder = Folder(req["folder"]["files"])
        made, space["show"], space["sound"], space["film"] = makers(req["folder"])
        space["files"], space["speak"], folder.space = folder.files, speak, space
        sys.meta_path.insert(0, folder)
    signal.setitimer(signal.ITIMER_REAL, req["load_s"])
    try:
        exec(compile(req["code"], "<agent>", "exec"), space)
        signal.setitimer(signal.ITIMER_REAL, 0)
        error = None
    except BaseException as e:
        signal.setitimer(signal.ITIMER_REAL, 0)
        error = describe(e)
    if req["entry"] and not error and not callable(space.get(req["entry"])):
        error = f"The code does not define a function named {req['entry']}"
    if folder and not error:
        try:
            emit({"files": folder.changed()})
        except BaseException as e:
            error = "The files were not saved. " + describe(e)
    if folder:
        emit(made)
    emit({"loaded": error is None, "error": error})
    if req["entry"] and not error:
        for i, args in enumerate(req["calls"]):
            try:
                signal.setitimer(signal.ITIMER_REAL, req["call_s"])
                v = space[req["entry"]](*args)
                signal.setitimer(signal.ITIMER_REAL, 0)
                emit({"i": i, "ok": True, "value": v})
            except BaseException as e:
                signal.setitimer(signal.ITIMER_REAL, 0)
                emit({"i": i, "ok": False, "error": describe(e)})
    emit({"stdout": cap.text()})


main()
