"""Web pages that agents make. One place says what such a page may do, and puts it together with the other files it uses, so that an agent who
opens its page and a person who opens it on the site get the same one. Agents open pages in a browser in a sealed container of its own."""
import base64, functools, json, os, posixpath, re, selectors, struct, subprocess, sys, threading, time, uuid, zlib

from . import ME, sandbox

IMAGE = "model-experiments-browser:7"                          # new tag for every change: running runs keep theirs
KIT = sandbox.ROOT / "sandbox" / "kit"
# A page loads nothing and reaches nobody. What it uses is put into it as data: addresses.
RULES = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' data: blob:; style-src 'unsafe-inline' data:; img-src data: blob:; media-src data: blob:; font-src data:; "
         "worker-src data: blob:; connect-src data: blob:; form-action 'none'; base-uri 'none'; webrtc 'block'")
# Browsers do not know the last of these rules yet, and a direct connection (WebRTC) asks no other. So the page does not get what opens one, and no frame of its own, which would come with a new one.
SHUT = """<script>(() => { for (const k of ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection", "RTCDataChannel", "RTCIceTransport", "WebTransport"]) try { Object.defineProperty(window, k, { value: undefined, writable: false, configurable: false }); } catch { delete window[k]; }
const FRAMES = "iframe, frame, object, embed, fencedframe", away = n => { if (n.nodeType !== 1 && n.nodeType !== 11) return; if (n.matches && n.matches(FRAMES)) return n.remove(); n.querySelectorAll(FRAMES).forEach(e => e.remove()); for (const e of n.querySelectorAll("*")) if (e.shadowRoot) watch(e.shadowRoot); if (n.shadowRoot) watch(n.shadowRoot); };
const Watch = MutationObserver, seen = new WeakSet(), see = Watch.prototype.observe, watch = root => { if (seen.has(root)) return; seen.add(root); see.call(new Watch(xs => { for (const x of xs) x.addedNodes.forEach(away); }), root, { childList: true, subtree: true }); away(root); };
const made = Element.prototype.attachShadow; Element.prototype.attachShadow = function (o) { const root = made.call(this, o); watch(root); return root; }; watch(document); })();</script>"""
KINDS = dict(js="text/javascript", mjs="text/javascript", css="text/css", json="application/json", svg="image/svg+xml", html="text/html")
# The libraries, by the name a page uses. The first two are modules (import), the others make a global name.
MODULES = {"three": "three/three.module.js", "three/core": "three/three.core.js", "cannon-es": "cannon-es.js"}
SCRIPTS = {"phaser.js": "phaser.js", "d3.js": "d3.js"}
FLAGS = ["--rm", "-i", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp:size=512m,mode=1777,noexec,nosuid,nodev", "--ipc", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
         "--user", "65534:65534", "--cpus", "2", "--memory", "2g", "--memory-swap", "2g", "--pids-limit", "400", "--ulimit", "core=0", "--ulimit", "nofile=4096", "--log-driver", "none", "--label", sandbox.LABEL]
MOST = 100_000_000                                      # bytes of one page with all it uses, and of one answer
STEPS = ("wait", "key", "type", "click", "drag", "move", "scroll", "js", "program", "look")


def data(text, kind):
    return f"data:{kind};base64," + base64.b64encode(text if isinstance(text, bytes) else text.encode()).decode()


@functools.lru_cache(64)
def kit(path):
    return (KIT / path).read_text()


@functools.lru_cache(1)
def addons():
    return sorted(str(p.relative_to(KIT / "three/addons")) for p in (KIT / "three/addons").rglob("*.js"))


class TooBig(ValueError):
    pass


# What follows runs in the site's own process on text that an agent or a stranger wrote. So every pattern has bounded parts that do not overlap, tags
# are found by going through the text once, and what is put together is counted before it is made. tests/test_play.py measures all three.
TAG = re.compile(r"<(script|link|img|audio|video|source|image)\b", re.I)
PLACE = re.compile(r"""\b(src|href|poster)(\s{0,8}=\s{0,8})(["'])([^"'<>]{1,300})\3""", re.I)
MODULE = re.compile(r"""\btype\s{0,8}=\s{0,8}["']?module\b""", re.I)
IMPORT = re.compile(r"""\b(from\s{0,8}|import\s{0,8}\(?\s{0,8})(["'])([^"'\n]{1,200})\2""")
URL = re.compile(r"""\burl\(\s{0,8}(?:"([^"\n]{1,300})"|'([^'\n]{1,300})'|(\[?picture \d{1,9}\]?|[^\s"'()]{1,300}))\s{0,8}\)""", re.I)
TEXT = re.compile(r"""\bfiles\[\s{0,8}(["'`])([^"'`\n]{1,60})\1\s{0,8}\]""")
THREE = re.compile(r"(?:https?://[\w.-]{1,80}/(?:npm/|ajax/libs/)?three(?:@[\w.^~-]{1,20})?|three)(?:/build/three\.module(?:\.min)?\.js|/(?:examples/jsm|addons)/([\w./-]{1,120}\.js)|/)?")
PLAIN = re.compile(r"https?://[\w.-]{1,80}/(?:[\w@.^~-]{1,60}/){0,6}(phaser|d3)(?:\.v\d+)?(?:\.min)?\.js", re.I)
CLOSED, HEAD, HTML, DOCTYPE = (re.compile(x, re.I) for x in (r"</script", r"<head\b", r"<html\b", r"<!doctype"))


@functools.lru_cache(64)
def at_home(address):
    """The name under which a library stands here, for the address of the same one on the internet, which a sealed page cannot reach. Otherwise the address as it was."""
    m = THREE.fullmatch(address)
    if m:
        return "three/addons/" + m[1] if m[1] else "three"
    m = PLAIN.fullmatch(address)
    return m[1].lower() + ".js" if m else address


@functools.lru_cache(64)
def kit_imports(path):
    """A library's text, cut where it names another module: [text, name, text, ...]."""
    return parts(kit(path))


def parts(text):
    out, at = [], 0
    for m in IMPORT.finditer(text):
        out += [text[at:m.start(3)], m[3]]; at = m.end(3)
    return [*out, text[at:]]


def first(html, script):
    """The page with this before any script of its own."""
    at = next((html.find(">", m.end()) + 1 for x in (HEAD, HTML, DOCTYPE) if (m := x.search(html))), 0)
    return html[:at] + script + html[at:]


BEGINS = re.compile(r"(?:\s|<!--(?!-?>).*?--!?>)*<!doctype[^>]*>", re.I | re.S)


def shut(html):
    """The page with SHUT before everything in it, so that no script of its own can stand ahead of it."""
    m = BEGINS.match(html); at = m.end() if m else 0
    return html[:at] + SHUT + html[at:]


def wav(rate, samples):
    """A WAV file in base64, from 16-bit samples in base64."""
    raw = base64.b64decode(samples)
    return base64.b64encode(struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(raw), b"WAVE", b"fmt ", 16, 1, 1, rate, 2 * rate, 2, 16, b"data", len(raw)) + raw).decode()


def kept(db):
    """What a log has for pages: a picture's number to its PNG, and a sound's number to its WAV, both in base64."""
    get = lambda q, n: db.execute(q, (n,)).fetchone()
    return (lambda n: (x := get("SELECT png FROM pictures WHERE id=?", n)) and x[0]), (lambda n: (x := get("SELECT rate, samples FROM sounds WHERE id=?", n)) and wav(*x))


def bundle(html, files, picture=lambda n: None, sound=lambda n: None, most=MOST, at=None):
    """The page as one document. files: {name: text} of the workspace; picture, sound: a number to its PNG or WAV in base64, or None. Raises TooBig.
    at: the name of the page, where files stand in folders. It can then ask for any of them while it runs, by its path, as from a web server."""
    here, found = posixpath.dirname(at or ""), lambda n: next((x for x in (posixpath.normpath(posixpath.join(here, n.split("?")[0].lstrip("/"))), n.split("?")[0].lstrip("/")) if x in files), n.lower()) if at else n.lower()
    spent, made, modules, todo, read = [len(html)], {}, {}, [], []

    def count(n):
        spent[0] += n
        if spent[0] > most:
            raise TooBig(f"The page and all it uses are larger than {most // 10 ** 6} million characters")

    def named(name):
        """The address of what a page calls `name`, or None. Each use counts, since each is written out."""
        name = at_home(name.strip())
        name = found(name.strip().removeprefix("./"))
        if name not in made:
            m = re.fullmatch(r"\[?(picture|sound) (\d{1,9})\]?", name.replace("%20", " "))
            if m:
                made[name] = (p := (picture if m[1] == "picture" else sound)(int(m[2]))) and f"data:{'image/png' if m[1] == 'picture' else 'audio/wav'};base64," + p
            elif name in files:
                if files[name].startswith("data:"):     # not text: it is kept as its address
                    made[name] = files[name]; count(len(made[name])); return made[name]
                count(len(files[name]) * 4 // 3); read.append(files[name])
                made[name] = data(files[name], KINDS.get(name.rpartition(".")[2], "text/plain") + ";charset=utf-8")
            else:
                made[name] = data(kit(SCRIPTS[name]), "text/javascript") if name in SCRIPTS else None
        count(len(made[name] or ""))
        return made[name]

    def module(spec, base=""):
        """The name a module has on this page, or None if there is no such module. Its own imports are looked at later, in `todo`."""
        spec = at_home(spec)
        where = posixpath.normpath(posixpath.join(posixpath.dirname(base), spec)) if spec.startswith(".") else spec
        if not (where in MODULES or where == "three/three.core.js" or where.startswith("three/addons/") and where[13:] in addons()):
            where = found(where)
            if where not in files:
                return None
        if where not in modules:
            modules[where] = None; todo.append(where)
        return where

    def joined(cut, base=""):
        """Text from parts(), with every module under the name it has here."""
        return "".join(x if i % 2 == 0 else module(x, base) or x for i, x in enumerate(cut))

    def script_or_tag(whole, module_):
        def one(m):
            to = named(m[4]) if not module_ else (n := module(m[4].strip().removeprefix("./"))) and (starts.append(n) or mark(n))
            return f'{m[1]}{m[2]}"{to}"' if to else m[0]
        return PLACE.sub(one, whole)

    # A module that a tag starts is written as an import of its name, so its text stands on the page once.
    starts, mark = [], lambda n: data(f"import {json.dumps(n)};", "text/javascript")
    out, spot = [], 0
    while m := TAG.search(html, spot):
        end = html.find(">", m.end()) + 1
        if not end:
            break
        tag = html[m.start():end]; is_module = m[1].lower() == "script" and bool(MODULE.search(tag))
        out += [html[spot:m.start()], script_or_tag(tag, is_module)]; spot = end
        if m[1].lower() == "script":
            shut = CLOSED.search(html, end)
            if not shut:                                # no script after this one ends either
                break
            body = html[end:shut.start()]; out.append(joined(parts(body)) if is_module else body); spot = shut.start()
    html = "".join([*out, html[spot:]])
    # Without quotes, since a style can stand inside a tag's own quotes. A data: address has none of the signs that would need them.
    html = URL.sub(lambda m: f"url({to})" if (to := named(m[1] or m[2] or m[3])) else m[0], html)
    while todo:
        n = todo.pop(); path = MODULES.get(n, n)
        if n in files and path == n and n not in MODULES:
            cut = parts(files[n]); read.append(files[n])
        else:
            cut = kit_imports(path)
        text = joined(cut, path); count(len(text) * 4 // 3); modules[n] = data(text, "text/javascript")
    # Scripts read other files as programs in the workspace do: files["level.json"] is its text, files["picture 3"] and files["sound 3"] addresses for an image and a sound.
    texts = {}
    for t in (html, *read):
        for m in TEXT.finditer(t):
            if m[2] not in texts and (v := files.get(m[2].lower()) or (named(m[2]) if m[2].lower().startswith(("picture ", "sound ")) else None)):
                count(len(v) + 5 * v.count("<")); texts[m[2]] = v      # each < is written with six letters
    if at:
        every = {n: files[n] for n in files if n != at and not n.endswith((".py", ".blend", ".rs", ".go", ".c", ".cpp", ".ts", ".md"))}
        for v in every.values():
            count(len(v))
        texts = {**every, **texts}
    script = "<script>window.files = " + json.dumps(texts).replace("<", "\\u003c") + ";</script>" if texts else ""
    if at:
        script += "<script>" + (sandbox.ROOT / "sandbox/files.js").read_text().replace("/*AT*/", here) + "</script>"
    if modules:
        script += '<script type="importmap">' + json.dumps({"imports": modules}).replace("<", "\\u003c") + "</script>"
    return first(html, script) if script else html


def build():
    r = sandbox.docker("build", "-q", "-t", IMAGE, "-f", str(sandbox.ROOT / "sandbox/browser.Dockerfile"), str(sandbox.ROOT / "sandbox"), timeout=3600)
    if r.returncode:
        raise sandbox.SandboxUnavailable(r.stderr[-500:])
    return sandbox.image_id(IMAGE)


known = [0, False]                                      # until when the answer below holds, and the answer


def there():
    """Whether this computer can open pages for agents. Asked for every page that shows the settings, so Docker is asked once a minute at most."""
    if time.monotonic() > known[0]:
        try:
            known[1] = bool(sandbox.ask("image", browser=True) if os.environ.get("MODEL_EXPERIMENTS_DOCK") else sandbox.image_id(IMAGE))
        except sandbox.SandboxUnavailable:
            known[1] = False
        known[0] = time.monotonic() + 60
    return known[1]


def ready():
    if not there():
        raise sandbox.SandboxUnavailable(f"this computer cannot open pages for agents yet: {ME} build-sandbox --browser (once, about 1.3 GB)")


CALLS = re.compile(r"\bconnect\s{0,8}\(")
SERVER = "server.py"


def served(html, files):
    """The files a page's server runs with, or None if the page has none. An agent writes server.py for it, and the page calls connect()."""
    if not files.get(SERVER) or not (CALLS.search(html) or any(CALLS.search(files[n]) for n in files if n.endswith(".js"))):
        return None
    return {n: files[n] for n in files if n.endswith((".py", ".json", ".txt", ".csv"))}


# A page in a sealed frame has no storage of its own. This gives it one that lasts: what it had comes from the site in the frame's name, and what it writes goes back (model_experiments/web/link.js).
KEEP = """<script>(() => { let had = {}; try { had = JSON.parse(window.name).kept || {}; } catch { /* nothing yet */ } window.name = ""; let late = null; const tell = () => { clearTimeout(late); if (parent !== window) late = setTimeout(() => parent.postMessage({ kept: Object.fromEntries(m) }, "*"), 250); };
const own = () => { const m = new Map(); return [m, f => new Proxy({ getItem: k => m.has(String(k)) ? m.get(String(k)) : null, setItem: (k, v) => { m.set(String(k), String(v)); f(); }, removeItem: k => { m.delete(String(k)); f(); }, clear: () => { m.clear(); f(); }, key: i => [...m.keys()][i] ?? null }, {
get: (t, k) => k === "length" ? m.size : k in t ? t[k] : m.get(k), set: (t, k, v) => { t.setItem(k, v); return true; }, has: (t, k) => k in t || m.has(k), deleteProperty: (t, k) => { t.removeItem(k); return true; }, ownKeys: () => [...m.keys()], getOwnPropertyDescriptor: (t, k) => m.has(k) ? { value: m.get(k), enumerable: true, configurable: true, writable: true } : undefined })]; };
const [m, lasts] = own(), [, short] = own(); for (const [k, v] of Object.entries(had)) m.set(k, String(v)); for (const [k, v] of [["localStorage", lasts(tell)], ["sessionStorage", short(() => {})]]) try { Object.defineProperty(window, k, { value: v, configurable: true }); } catch { /* the browser keeps its own */ } })();</script>"""


def linked(html):
    """The page with connect() in it."""
    return first(html, "<script>" + (sandbox.ROOT / "sandbox/client.js").read_text() + "</script>")


def play(html, steps=(), width=800, height=600, *, touch=False, begin=0, pictures=4, seconds=60, server=None, read=None):
    """Opens the page and takes the steps. {pictures: [[w, h, pixels, at ms]], said: [[step, text]], console: [[kind, text]], text, played (ms), over}. All of it is checked here.
    read: an expression whose value is asked for at the start and after each new step; what it gave is in "read", without repeats."""
    if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
        return sandbox.ask("play", html=html, steps=list(steps), width=width, height=height, touch=touch, begin=begin, pictures=pictures, seconds=seconds, server=server or {}, **({"read": read} if read else {}))
    req = json.dumps(dict(server=server or None, html=html, rules=RULES, steps=list(steps), width=width, height=height, touch=touch, pictures=pictures, seconds=seconds, read=read, **{"from": begin})).encode()
    if len(req) > 2 * MOST:
        raise ValueError(f"the page and all it uses are over {MOST} bytes")
    name = f"{sandbox.LABEL}-page-{uuid.uuid4().hex[:12]}"
    cmd = ["docker", "run", "--name", name, *FLAGS, *(["--runtime", os.environ["MODEL_EXPERIMENTS_RUNTIME"]] if os.environ.get("MODEL_EXPERIMENTS_RUNTIME") else []), IMAGE]
    with sandbox.place():
        out, err, code, late = answer(cmd, name, req, seconds + 60, 3 * width * height * pictures * 3 // 2 + 12_000_000)
    if late:
        return dict(pictures=[], said=[], console=[["error", late]], text="", played=0, over=True)
    lines = out.split(b"\n")
    if lines[0].strip() != b'{"locked": true}':
        raise sandbox.SandboxUnavailable(f"the browser did not start (exit {code}): {err.decode(errors='replace')[-300:]}")
    return checked(lines[1] if len(lines) > 1 else b"", width, height, pictures)


class Serving:
    """The agents' server.py in a sealed container of its own, for as long as people play. It has no network: its words come and go through this program.
    say() gives it one moment and returns what it answers."""
    FLAGS = [*FLAGS[:FLAGS.index("--cpus")], "--cpus", os.environ.get("MODEL_EXPERIMENTS_GAME_CPUS", "1"), "--memory", "256m", "--memory-swap", "256m", "--pids-limit", "16", "--ulimit", "core=0", "--ulimit", "nofile=64", "--log-driver", "none", "--label", sandbox.LABEL]

    def __init__(self, files, store):
        self.name = f"{sandbox.LABEL}-game-{uuid.uuid4().hex[:12]}"; first_ = dict(files=files, store=store)
        try:
            if os.environ.get("MODEL_EXPERIMENTS_DOCK"):
                import socket
                self.p, self.s = None, socket.socket(socket.AF_UNIX); self.s.settimeout(60); self.s.connect(os.environ["MODEL_EXPERIMENTS_DOCK"]); self.inp = self.out = self.s.makefile("rwb"); first_ = dict(serve=first_)
            else:
                self.s, self.p = None, subprocess.Popen(["docker", "run", "--name", self.name, *self.FLAGS, *(["--runtime", os.environ["MODEL_EXPERIMENTS_RUNTIME"]] if os.environ.get("MODEL_EXPERIMENTS_RUNTIME") else []), "--entrypoint", "/usr/bin/env", IMAGE, "-i", "PYTHONHASHSEED=0", "/usr/bin/python3", "-s", "-S", "-P", "-B", "/server.py"],
                                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=sandbox._env()); self.inp, self.out = self.p.stdin, self.p.stdout
        except OSError as e:
            raise sandbox.SandboxUnavailable(type(e).__name__) from None
        if self.say(first_) != {"locked": True}:
            self.close(); raise sandbox.SandboxUnavailable("the server of this page did not start")
        o = self.hear(); self.ticks, self.error = o.get("ticks") is True, str(o["error"])[:300] if o.get("error") else None

    def say(self, m):
        self.line(json.dumps(m).encode() + b"\n"); return self.hear()

    def line(self, raw):
        try:
            self.inp.write(raw); self.inp.flush()
        except (OSError, ValueError):
            raise sandbox.SandboxUnavailable("the server of this page stopped") from None

    def hear(self):
        """Checked for its shape alone: what the words mean is for the page."""
        late = threading.Timer(20, self.close); late.daemon = True; late.start()
        try:
            raw = self.out.readline(1_000_000); o = json.loads(raw)
            assert isinstance(o, dict)
            return o
        except (OSError, ValueError, AssertionError, RecursionError):
            raise sandbox.SandboxUnavailable("the server of this page stopped") from None
        finally:
            late.cancel()

    def close(self):
        if self.s:
            try:
                self.s.shutdown(2)
            except OSError:
                pass
            return self.s.close()
        if self.p.poll() is None:
            threading.Thread(target=lambda: (sandbox.docker("kill", self.name), self.p.wait()), daemon=True).start()


def answer(cmd, name, req, wait, most):
    """Runs a container and reads what it prints, never more than `most` bytes of it: (output, last of the errors, exit code, why it was stopped or None)."""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=sandbox._env())
    except OSError as e:
        raise sandbox.SandboxUnavailable(type(e).__name__) from None
    def give():
        try:
            p.stdin.write(req); p.stdin.close()
        except OSError:                                 # it ended before it had read all
            pass
    threading.Thread(target=give, daemon=True).start()
    out, err, late, end, sel = bytearray(), b"", None, time.monotonic() + wait, selectors.DefaultSelector()
    sel.register(p.stdout, selectors.EVENT_READ); sel.register(p.stderr, selectors.EVENT_READ)
    try:
        while sel.get_map() and not late:
            if time.monotonic() > end:
                late = "The page did not answer in time"
            for key, _ in sel.select(.5):
                chunk = os.read(key.fd, 1 << 16)
                if not chunk:
                    sel.unregister(key.fileobj)
                elif key.fileobj is p.stdout:
                    out += chunk
                else:
                    err = (err + chunk)[-2000:]
            if len(out) > most:
                late = "The browser said more than it may"
    finally:
        sel.close()
        if p.poll() is None and (late or sys.exc_info()[0]):
            for pipe in (p.stdout, p.stderr):           # Docker cannot kill a container whose output is blocked
                threading.Thread(target=sandbox._drain, args=(pipe,), daemon=True).start()
            sandbox.docker("kill", name)
        try:
            code = p.wait(20)
        except subprocess.TimeoutExpired:
            sandbox.docker("rm", "-f", name); p.kill(); code = p.wait()
        if not late:
            p.stdout.close(); p.stderr.close()
    return bytes(out), err, code, late


def checked(line, width, height, most):
    """What the container said, taken apart with nothing trusted: pictures only as plain pixels of the size that was asked for."""
    try:
        o = json.loads(line)
        assert isinstance(o, dict)
    except (ValueError, AssertionError, RecursionError):
        return dict(pictures=[], said=[], console=[["error", "The browser stopped: the page may have used too much memory"]], text="", played=0, over=True)
    text = lambda v, n: v[:n] if isinstance(v, str) else ""
    pairs = lambda v, first, n: [[a[0], text(a[1], n)] for a in v if isinstance(a, list) and len(a) == 2 and type(a[0]) is first] if isinstance(v, list) else []
    out = dict(pictures=[], said=pairs(o.get("said"), int, 4000)[:200], console=[[k[:20], t] for k, t in pairs(o.get("console"), str, 400)[:60]], text=text(o.get("text"), 6000), played=o["played"] if type(o.get("played")) is int else 0, over=o.get("over") is True)
    if isinstance(o.get("read"), list):
        out["read"] = [text(t, 8000) for t in o["read"][:2000]]
    if isinstance(o.get("did"), list) and o["did"]:     # what an agent's program held down, and from when on
        number = lambda v: type(v) in (int, float) and abs(v) < 1e6
        fit = lambda x: isinstance(x, list) and len(x) == 4 and number(x[0]) and isinstance(x[1], list) and len(x[1]) <= 8 and all(isinstance(k, str) and len(k) <= 20 for k in x[1]) and (x[2] is None or isinstance(x[2], list) and len(x[2]) == 2 and all(map(number, x[2]))) and type(x[3]) is bool
        out["did"] = [[a[0], [x for x in a[1][:1300] if fit(x)]] for a in o["did"] if isinstance(a, list) and len(a) == 2 and type(a[0]) is int and isinstance(a[1], list)]
    net = o.get("net")
    if isinstance(net, dict) and isinstance(net.get("mail"), dict) and isinstance(net.get("opened"), dict) and isinstance(net.get("starts"), list):
        number = lambda v: type(v) in (int, float)
        mail = {k: [[at, m] for at, m in v if number(at) and isinstance(m, str)] for k, v in net["mail"].items() if k.isdigit() and isinstance(v, list) and all(isinstance(x, list) and len(x) == 2 for x in v)}
        out["net"] = dict(mail=mail, opened={k: v for k, v in net["opened"].items() if k.isdigit() and number(v)}, starts=[x for x in net["starts"] if number(x)], store=net["store"] if isinstance(net.get("store"), str) and len(net["store"]) <= 200_000 else None)
    for p in (o.get("pictures") if isinstance(o.get("pictures"), list) else [])[:most]:
        try:
            w, h, z, at, *seat = p
            d = zlib.decompressobj(); raw = d.decompress(base64.b64decode(z, validate=True), 3 * width * height + 1)
            if (w, h) == (width, height) and len(raw) == 3 * w * h and type(at) is int:
                out["pictures"].append([w, h, base64.b64encode(raw).decode(), at, *(x for x in seat[:1] if type(x) is int)])
        except (ValueError, TypeError, zlib.error):
            pass
    return out
