"""Runs inside the browser's container: opens one page, does what it was told (keys, clicks, waiting) and says what there was to see and read.
The container has no network and nothing of the computer in it. Everything printed here is untrusted by the host, pictures too: they go out as plain pixels."""
import base64, io, json, os, subprocess, sys, time, zlib

from PIL import Image

AT = "http://page.invalid/"
FLAGS = ["--headless", "--no-sandbox", "--remote-debugging-pipe", "--user-data-dir=/tmp/u", "--no-first-run", "--no-default-browser-check", "--disable-dev-shm-usage", "--disable-extensions",
         "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-breakpad", "--mute-audio", "--hide-scrollbars", "--force-color-profile=srgb",
         "--autoplay-policy=no-user-gesture-required", "--use-gl=angle", "--use-angle=gl-egl", "--ignore-gpu-blocklist"]
KEYS = {"arrowleft": ("ArrowLeft", 37), "arrowup": ("ArrowUp", 38), "arrowright": ("ArrowRight", 39), "arrowdown": ("ArrowDown", 40), "enter": ("Enter", 13), "escape": ("Escape", 27), "tab": ("Tab", 9),
        "backspace": ("Backspace", 8), "delete": ("Delete", 46), "shift": ("Shift", 16), "control": ("Control", 17), "alt": ("Alt", 18), "home": ("Home", 36), "end": ("End", 35), "pageup": ("PageUp", 33), "pagedown": ("PageDown", 34)}
TICK = 50                                               # milliseconds of the page's time between two looks of an agent's program: 20 times a second
# What an agent's program sees. It runs in an empty page of its own, so it knows no more of the game than somebody who watches: the picture and the words.
EYES = """(() => { let f = null; const memory = {}, notes = [];
window.__take = code => { try { const g = (0, eval)('(' + code + '\\n)'); if (typeof g === 'function') f = g; } catch {} if (!f) f = new Function('see', code); };
window.__eye = async (png, width, height, time, text) => { const b = await createImageBitmap(await (await fetch('data:image/png;base64,' + png)).blob()), g = new OffscreenCanvas(width, height).getContext('2d', { willReadFrequently: true }); g.drawImage(b, 0, 0);
  const pixels = g.getImageData(0, 0, width, height).data; window.__now = { width, height, time, text, pixels, memory, at: (x, y) => { const i = 4 * (Math.floor(y) * width + Math.floor(x)); return [pixels[i], pixels[i + 1], pixels[i + 2]]; }, log: t => { if (notes.length < 40) notes.push(String(t).slice(0, 200)); } }; };
window.__act = () => { const o = f(window.__now) || {}, k = o.keys ?? [], m = o.mouse; return JSON.stringify([[...new Set((Array.isArray(k) ? k : [k]).map(x => String(x).slice(0, 20)))].slice(0, 8), Array.isArray(m) && m.length === 2 && m.every(Number.isFinite) ? m : null, Boolean(o.down)]); };
window.__notes = () => JSON.stringify(notes); })()"""
NEAR = {"left": "arrowleft", "right": "arrowright", "up": "arrowup", "down": "arrowdown", "esc": "escape", "return": "enter", "ctrl": "control", "space": " ", "spacebar": " "}


class Over(Exception):
    pass


class Browser:
    def __init__(self, until):
        self.until, self.n, self.buf, self.said, self.page = until, 0, b"", [], None
        self.served, self.loaded, self.links, self.server, self.tabs, self.did, self.eyes = set(), set(), [], None, {}, {}, None
        r, self.out = os.pipe(); self.inp, w = os.pipe()
        def place():
            a, b = os.dup(r), os.dup(w); os.dup2(a, 3); os.dup2(b, 4)
        # The pipes must not be numbers 3 and 4 themselves when they are moved there.
        self.p = subprocess.Popen(["/usr/bin/chromium", *FLAGS, "about:blank"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=place, close_fds=False)
        os.close(r); os.close(w); os.set_blocking(self.inp, False)

    def send(self, method, session=True, **params):
        self.n += 1
        m = {"id": self.n, "method": method, "params": params}
        if session and self.page:
            m["sessionId"] = self.page
        data = json.dumps(m).encode() + b"\0"
        while data:
            data = data[os.write(self.out, data):]
        return self.n

    def read(self, most=None):
        """The next message, or None when `most` seconds are over."""
        end = min(self.until, time.monotonic() + most) if most is not None else self.until
        while b"\0" not in self.buf:
            if time.monotonic() > self.until:
                raise Over
            if time.monotonic() > end:
                return None
            try:
                got = os.read(self.inp, 1 << 20)
                if not got:
                    raise Over
                self.buf += got
            except BlockingIOError:
                if self.p.poll() is not None:
                    raise Over
                time.sleep(.002)
        raw, self.buf = self.buf.split(b"\0", 1)
        m = json.loads(raw)
        if "method" in m:
            was, self.page = self.page, m.get("sessionId") or self.page
            try:
                self.happened(m["method"], m["params"])
            finally:
                self.page = was
        return m

    def ask(self, method, session=True, **params):
        n = self.send(method, session, **params)
        while True:
            m = self.read()
            if m.get("id") == n:
                if "error" in m:
                    raise ValueError(str(m["error"].get("message"))[:300])
                return m["result"]

    def note(self, kind, text):
        self.said.append([kind, " ".join(str(text).split())[:400]])

    def happened(self, what, p):
        if what == "Fetch.requestPaused":
            u = p["request"]["url"]
            if u == AT and self.page not in self.served:
                self.served.add(self.page)
                self.send("Fetch.fulfillRequest", requestId=p["requestId"], responseCode=200, responseHeaders=[{"name": "Content-Type", "value": "text/html; charset=utf-8"}, {"name": "Content-Security-Policy", "value": self.rules}], body=base64.b64encode(self.html.encode()).decode())
            else:
                self.send("Fetch.failRequest", requestId=p["requestId"], errorReason="Aborted")
                if not u.endswith("/favicon.ico"):
                    self.note("error", f"The page asked for {u[:200]}, which it cannot load")
        elif what == "Page.loadEventFired":
            self.loaded.add(self.page)
        elif what == "Runtime.bindingCalled":
            if len(self.links) < 2000 and len(p["payload"]) <= 20_000:
                self.links.append((self.page, p["payload"]))
        elif what == "Page.javascriptDialogOpening":
            self.note("dialog", p.get("message")); self.send("Page.handleJavaScriptDialog", accept=True)
        elif what == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]; text = (d.get("exception") or {}).get("description") or d.get("text")
            self.note("error", f"{str(text).splitlines()[0] if text else 'error'} (line {d.get('lineNumber', 0) + 1})")
        elif what == "Runtime.consoleAPICalled":
            self.note(p["type"], " ".join(str(a.get("value", a.get("description", a.get("type")))) for a in p["args"]))
        elif what == "Log.entryAdded" and p["entry"]["level"] in ("error", "warning") and not (p["entry"].get("url") or "").endswith("/favicon.ico") and "directive 'webrtc'" not in p["entry"]["text"] and "GL Driver Message" not in p["entry"]["text"]:
            self.note(p["entry"]["level"], p["entry"]["text"])
        elif what in ("Inspector.targetCrashed", "Target.targetCrashed"):
            self.note("error", "The page crashed"); raise Over

    def js(self, code):
        r = self.ask("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True, userGesture=True)
        if d := r.get("exceptionDetails"):
            return "Error: " + str((d.get("exception") or {}).get("description") or d.get("text")).splitlines()[0][:300]
        v = r["result"]
        return v["value"] if "value" in v else v.get("description", v.get("type"))

    def go(self, ms):
        if not self.server:
            return self.pass_(ms)
        while ms > .001:                                # all pages and the server go on together, a twentieth of a second at a time
            step, now, seat = min(50, ms), self.time, self.page; ms -= step
            for tab in self.tabs.values():
                self.page, self.time = tab["page"], now; self.pass_(step)
            self.page = seat; self.server.moment(self)

    def pass_(self, ms):
        left = (self.until - time.monotonic() - 4) * 1000
        if left <= 0:
            raise Over
        try:
            did = self.js(f"__go({ms}, {left:.0f})")
        except ValueError:
            self.note("error", "The page went away from itself"); raise Over
        self.time += did if isinstance(did, (int, float)) else 0
        if not isinstance(did, (int, float)) or did < ms - 1:
            raise Over

    def shoot(self):
        raw = base64.b64decode(self.ask("Page.captureScreenshot", format="png")["data"])
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        return [im.width, im.height, base64.b64encode(zlib.compress(im.tobytes(), 6)).decode(), round(self.time)]

    def named(self, name):
        """(key, code, number, the letter it writes) of a key."""
        low = str(name).lower() if len(str(name)) > 1 else str(name)
        low = NEAR.get(low, low)
        if low in KEYS:
            k, n = KEYS[low]; code, text = k + ("Left" if k in ("Shift", "Control", "Alt") else ""), "\r" if k == "Enter" else ""
        elif len(low) == 1:
            k, up = low, low.upper(); n = 32 if k == " " else ord(up) if up.isascii() and up.isalnum() else 0
            code, text = "Space" if k == " " else f"Key{up}" if up.isascii() and up.isalpha() else f"Digit{k}" if k.isdigit() else "", k
        else:
            raise ValueError(f"there is no key called {str(name)[:30]}")
        return k, code, n, text

    def key(self, name, down):
        k, code, n, text = self.named(name)
        self.ask("Input.dispatchKeyEvent", type=("keyDown" if text else "rawKeyDown") if down else "keyUp", key=k, code=code, windowsVirtualKeyCode=n, nativeVirtualKeyCode=n, **({"text": text} if text and down else {}))

    def point(self, what, x, y, pressed=False):
        if self.touch:
            if what != "mouseMoved" or pressed:
                self.ask("Input.dispatchTouchEvent", type={"mousePressed": "touchStart", "mouseReleased": "touchEnd", "mouseMoved": "touchMove"}[what], touchPoints=[] if what == "mouseReleased" else [{"x": x, "y": y}])
        else:
            self.ask("Input.dispatchMouseEvent", type=what, x=x, y=y, button="left" if pressed or what != "mouseMoved" else "none", buttons=int(pressed and what != "mouseReleased"), clickCount=int(what != "mouseMoved"))
        if what == "mouseMoved":
            self.js("__go(0, 1000)")                    # the browser hands a move to the page with its next picture: wait for it, so that it comes at its own moment of the page's clock

    def hold(self, was, now):
        """From what is held down to what should be: keys, the pointer and whether it presses."""
        (ks, at, down), (ks2, at2, down2) = was, now
        for k in ks:
            if k not in ks2: self.key(k, False)
        if at2 and at2 != at:
            self.point("mouseMoved", *at2, down)
        if (spot := at2 or at) and down != down2:
            self.point("mousePressed" if down2 else "mouseReleased", *spot, True)
        for k in ks2:
            if k not in ks: self.key(k, True)
        return [ks2, spot, down2 and bool(spot)]

    def program(self, s, i):
        """An agent's program at the keys. What it did is written down, and later only that is done again: it is not asked twice."""
        most, held, t = min(60_000, max(TICK, float(s.get("for", 10_000)))), [[], None, False], 0
        if isinstance(s.get("did"), list):
            for at, *now in s["did"]:
                if at > t:
                    yield at - t; t = at
                held = self.hold(held, now)
            yield max(0, most - t); self.hold(held, [[], None, False]); yield 34
            return None
        did = self.did[i] = []; game = self.page; fault = None
        if not self.eyes:
            self.eyes = self.ask("Target.attachToTarget", False, targetId=self.ask("Target.createTarget", False, url="about:blank", background=True)["targetId"], flatten=True)["sessionId"]
            self.ask("Emulation.setFocusEmulationEnabled", enabled=True)      # the game is still the page in front
        def there(code):
            self.page = self.eyes
            try:
                r = self.ask("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True, timeout=1000)
            finally:
                self.page = game
            if d := r.get("exceptionDetails"):
                raise RuntimeError(str((d.get("exception") or {}).get("description") or d.get("text")).splitlines()[0][:300])
            return r["result"].get("value")
        n = 0
        try:
            there(EYES); there(f"__take({json.dumps(str(s['program']))})")
            while t < most:
                text = str(self.js("document.body ? document.body.innerText.slice(0, 2000) : ''"))
                there(f"__eye({json.dumps(self.ask('Page.captureScreenshot', format='png')['data'])}, {self.w}, {self.h}, {round(self.time)}, {json.dumps(text)})")
                ks, at, down = now = json.loads(there("__act()")); n += 1
                for k in ks: self.named(k)
                if now != [held[0], held[1], held[2]] and (ks != held[0] or at and at != held[1] or down != held[2]):
                    did.append([t, *now]); held = self.hold(held, now)
                step = min(TICK, most - t); yield step; t += step
        except (RuntimeError, ValueError) as e:
            fault = "it took longer than a second to answer" if "nternal error" in str(e) else str(e)[:300]
            did.append([t, [], None, False]); held = self.hold(held, [[], None, False]); yield max(0, most - t)
        self.hold(held, [[], None, False]); yield 34
        try:
            notes = json.loads(there("__notes()"))
        except (RuntimeError, ValueError):
            notes = []
        return f"The program looked {n} times and changed what it holds {len(did)} times" + (f". It stopped after {t / 1000:.1f} s, and nothing was pressed from then on: {fault}" if fault else "") + (f". It noted: {' | '.join(notes)}" if notes else "")

    def acts(self, s, pictures, most, new=True, seat=None, i=0):
        """One step, as a generator: it says how many milliseconds of the page's time should pass before it goes on. It ends with what the step says, if anything."""
        ms = lambda k, usual: min(120_000, max(0, float(s.get(k, usual))))
        if "wait" in s:
            yield ms("wait", 0)
        elif "key" in s:
            ks = s["key"] if isinstance(s["key"], list) else [s["key"]]
            for k in ks: self.key(k, True)
            yield ms("for", 80)
            for k in ks: self.key(k, False)
            yield 34
        elif "type" in s:
            for c in str(s["type"])[:2000]:
                self.key("enter" if c == "\n" else c, True); self.key("enter" if c == "\n" else c, False)
            yield 50
        elif "click" in s:
            x, y = map(float, s["click"])
            self.point("mouseMoved", x, y); self.point("mousePressed", x, y, True); yield ms("for", 50); self.point("mouseReleased", x, y, True); yield 34
        elif "drag" in s:
            at = [list(map(float, p)) for p in s["drag"]]; steps = [(a[0] + (b[0] - a[0]) * i / 10, a[1] + (b[1] - a[1]) * i / 10) for a, b in zip(at, at[1:]) for i in range(1, 11)]
            self.point("mouseMoved", *at[0]); self.point("mousePressed", *at[0], True)
            for p in steps:
                self.point("mouseMoved", *p, True); yield ms("for", 300) / len(steps)
            self.point("mouseReleased", *at[-1], True); yield 34
        elif "move" in s:
            self.point("mouseMoved", *map(float, s["move"])); yield 34
        elif "scroll" in s:
            self.ask("Input.dispatchMouseEvent", type="mouseWheel", x=self.w / 2, y=self.h / 2, deltaX=0, deltaY=float(s["scroll"])); yield 200
        elif "js" in s:
            v = self.js(str(s["js"])); yield 17
            return v if isinstance(v, str) else json.dumps(v)
        elif "program" in s:
            if seat:
                raise ValueError("a program can only play alone")
            return (yield from self.program(s, i))
        elif s.get("look"):
            if new and len(pictures) < most:
                pictures.append(self.shoot() + ([seat] if seat else []))
        else:
            raise ValueError("no such step")

    def do(self, s, *a):
        g = self.acts(s, *a)
        try:
            while True:
                self.go(next(g))
        except StopIteration as e:
            return e.value

    def sit(self, seat):
        """Whoever acts or looks now: a page can read it."""
        if self.server:
            self.page = self.tabs[seat]["page"]
        elif seat != self.seat:
            self.seat = seat; self.js(f"window.playerNow = {int(seat)}")

    def together(self, xs, pictures, most, new):
        """The steps of several players at the same time: one clock, and each player's next step as soon as its last one is over. Gives [[seat * 1000 + step, what it says]]."""
        if self.server:
            for x in xs:
                self.seat_of(x["player"], x["name"])
            self.starts[-1] = round(self.time, 2)       # their pages had to open first
        else:
            self.js("window.playersNow = " + json.dumps([str(x["name"])[:60] for x in xs])); self.seat = None
        said, lanes, each = [], [], max(1, most // len(xs))
        def lane(x, mine):
            for i, s in enumerate(x["do"]):
                try:
                    v = yield from self.acts(s, mine, each - 1, new, x["player"])
                except (ValueError, TypeError, KeyError, IndexError) as e:
                    v = f"Not done: {str(e)[:200]}"
                if v is not None and new:
                    said.append([x["player"] * 1000 + i, str(v)[:4000]])
        for x in xs:
            mine = []; lanes.append([self.time, x["player"], lane(x, mine), mine])
        going = list(lanes)
        while going:
            n = min(going, key=lambda l: (l[0], l[1]))
            if n[0] > self.time + .001:
                self.go(n[0] - self.time)
            self.sit(n[1])
            try:
                n[0] = self.time + next(n[2])
            except StopIteration:
                going.remove(n)
        for _, seat, _, mine in lanes:                    # what each sees at the end, from its own seat
            self.sit(seat); self.go(34)
            if new:
                mine.append(self.shoot() + [seat]); pictures.extend(mine)
        return said


    # ---------- pages with a server: each player has a page of their own ----------
    def tab(self):
        """Opens the page once more and waits until it is there."""
        t = self.ask("Target.createTarget", False, url="about:blank", newWindow=True)["targetId"]
        self.page = self.ask("Target.attachToTarget", False, targetId=t, flatten=True)["sessionId"]
        for m in ("Page.enable", "Runtime.enable", "Log.enable"):
            self.ask(m)
        if self.server:
            self.ask("Runtime.addBinding", name="__link")
        self.ask("Emulation.setDeviceMetricsOverride", width=self.w, height=self.h, deviceScaleFactor=1, mobile=False)     # a phone would shrink a page that names no width; the frame in which people see it does not
        if self.touch:
            self.ask("Emulation.setTouchEmulationEnabled", enabled=True)
        self.ask("Page.addScriptToEvaluateOnNewDocument", source="if (window.name !== 'replay') {" + open("/clock.js").read() + "}")     # a replay that the site checks here (model_experiments/site/faithful.py) brings its own
        if self.touch:                                   # else the browser takes a finger for scrolling and tells the page about it by the real clock, so the same steps would not give the same game
            self.ask("Page.addScriptToEvaluateOnNewDocument", source="{ const s = new CSSStyleSheet(); s.replaceSync('* { touch-action: none !important }'); document.adoptedStyleSheets = [s]; }")
        self.ask("Fetch.enable", patterns=[{"urlPattern": "*"}])
        self.ask("Page.navigate", url=AT)
        end = time.monotonic() + 20
        while self.page not in self.loaded and time.monotonic() < end:
            self.read(.1)
        try:
            self.js("__still(6000)")
        except ValueError:                               # the page went away from itself: the first moment of time says so
            pass

    def seat_of(self, n, name):
        if n not in self.tabs:
            self.tab(); self.tabs[n] = dict(page=self.page, name=str(name)[:60], opened=round(self.time), mail=[]); self.go(300)


class Server:
    """The agents' server.py, beside the browser (server.py). It hears what the pages said in each moment, and what it answers reaches them at the start of the next."""
    def __init__(self, q, b):
        self.b, self.store, self.players = b, None, {str(k): v for k, v in (q.get("players") or {}).items()}
        self.p = subprocess.Popen(["/usr/bin/python3", "-s", "-S", "-P", "-B", "/server.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.say(dict(files=q["files"], store=q.get("store"), seed=1)); self.hear(); o = self.hear() or {}; self.ticks, self.on, self.faults = o.get("ticks") is True, set(), []
        if o.get("error"):
            b.note("error", "server.py: " + str(o["error"]))

    def say(self, m):
        try:
            self.p.stdin.write(json.dumps(m).encode() + b"\n"); self.p.stdin.flush()
        except OSError:
            pass

    def hear(self):
        try:
            return json.loads(self.p.stdout.readline(2_000_000))
        except ValueError:
            return None

    def moment(self, b):
        got, b.links = b.links, []; n = {t["page"]: k for k, t in b.tabs.items()}; come = []; to = {}
        ids = {str(k): str((self.players.get(str(k)) or {}).get("id", k)) for k in b.tabs}
        for page, text in got:
            k = n.get(page)
            try:
                m = json.loads(text)
            except ValueError:
                continue
            if k is None or not isinstance(m, dict):
                continue
            who = dict(id=ids[str(k)], name=(self.players.get(str(k)) or {}).get("name", b.tabs[k]["name"]))
            if "join" in m and k not in self.on:
                self.on.add(k); come.append(["join", who]); to.setdefault(k, []).append(dict(player=who))
            elif "data" in m and k in self.on:
                come.append(["message", who["id"], m["data"]])
        if self.ticks and self.on:
            come.append(["tick", None])
        if come:
            self.say({"t": round(b.time), "in": come}); o = self.hear()
            if o is None:
                b.note("error", "server.py stopped"); self.ticks, self.on = False, set(); o = {}
            if isinstance(o.get("store"), str):
                self.store = o["store"]
            for f in o.get("faults") or ():
                if f not in self.faults:                # the same fault at every tick is told once
                    self.faults.append(f); b.note("error", "server.py, " + str(f))
            if o.get("said"):
                b.note("server.py", o["said"])
            for ids_, data in o.get("out") or ():
                for k in sorted(self.on):
                    if ids_ is None or ids[str(k)] in ids_:
                        to.setdefault(k, []).append(dict(data=json.loads(data)))
        seat = b.page
        for k, ms in sorted(to.items()):
            tab = b.tabs[k]; b.page = tab["page"]; text = [json.dumps(m) for m in ms]; tab["mail"] += [[round(b.time - tab["opened"], 2), t] for t in text]
            b.js(f"{json.dumps(text)}.forEach(__come)")
        b.page = seat


def main():
    q = json.loads(sys.stdin.buffer.read())
    print(json.dumps({"locked": True}), flush=True)
    out = dict(pictures=[], said=[], console=[], text="", played=0, over=False, read=[])
    def read(i):
        """What the page shows after a new step, for the run that asked for it."""
        if q.get("read") and i >= q["from"] and not b.server:
            try:
                t = str(b.js(q["read"]))[:8000]
            except ValueError:
                return
            if t not in out["read"][-1:] and len(out["read"]) < 2000:
                out["read"].append(t)
    b = Browser(time.monotonic() + q["seconds"])
    b.html, b.rules, b.time, b.w, b.h, b.touch, b.seat = q["html"], q["rules"], 0, q["width"], q["height"], q["touch"], None; starts = b.starts = []
    try:
        if q.get("server"):
            b.server = Server(q["server"], b)
            if not (q["steps"] and "all" in q["steps"][0]):
                b.seat_of(1, "")
        else:
            b.tab(); b.go(300)
        for i, s in enumerate(q["steps"]):
            if i == q["from"] > 0:                        # what came before was played earlier, and is played again only to get here
                b.said = []
            starts.append(round(b.time, 2))
            if "all" in s:
                out["said"] += b.together(s["all"], out["pictures"], q["pictures"], i >= q["from"]); read(i); continue
            try:
                v = b.do(s, out["pictures"], q["pictures"] - 1, i >= q["from"], None, i)
            except (ValueError, TypeError, KeyError, IndexError) as e:
                v = f"Not done: {str(e)[:200]}"
            if v is not None and i >= q["from"]:
                out["said"].append([i, str(v)[:4000]])
            read(i)
    except Over:
        out["over"] = True
    b.until = time.monotonic() + 5                      # the last picture, also when time was over
    try:
        if not (q["steps"] and "all" in q["steps"][-1] and out["pictures"]):
            out["pictures"].append(b.shoot())
        out["text"] = str(b.js("document.body ? document.body.innerText : ''"))[:6000]
    except (Over, ValueError):
        b.note("error", "The page does not answer any more. It may be in a loop that never ends")
    b.p.kill()
    if b.server:
        b.server.p.kill(); out["net"] = dict(store=b.server.store, starts=starts, opened={k: t["opened"] for k, t in b.tabs.items()}, mail={k: t["mail"] for k, t in b.tabs.items()})
    out["did"] = [[i, d] for i, d in b.did.items()]
    out["console"], out["played"] = b.said[:60], round(b.time)
    print(json.dumps(out), flush=True)


main()
