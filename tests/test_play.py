"""Agents open, see and play the pages they make (model_experiments/pages.py). The browser has a container of its own: what it must never manage is tested here too."""
import base64, io, json, os, pathlib, tempfile, time, unittest, wave
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
from model_experiments import engine, pages, sandbox
from model_experiments.mock import MockExecutor

GAME = """<!doctype html><html><head><title>Box</title><style>body{margin:0;overflow:hidden}</style></head><body><script type="module">
import * as THREE from 'three'; import { OrbitControls } from 'three/addons/controls/OrbitControls.js'; import { speed } from './speed.js';
const r = new THREE.WebGLRenderer(); r.setSize(innerWidth, innerHeight); document.body.append(r.domElement); const s = new THREE.Scene(), c = new THREE.PerspectiveCamera(60, innerWidth / innerHeight, .1, 100); s.background = new THREE.Color(0x0000ff); c.position.set(0, 4, 8); c.lookAt(0, 0, 0);
const g = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), new THREE.MeshBasicMaterial({ color: 0x00ff00 })); g.rotation.x = -Math.PI / 2; const b = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2), new THREE.MeshBasicMaterial({ color: 0xff0000 })); b.position.y = 1; s.add(g, b);
const k = {}; let last = 0; window.box = b; addEventListener('keydown', e => { k[e.code] = 1; }); addEventListener('keyup', e => { k[e.code] = 0; }); console.log('level', files['level.json']);
(function f(t = 0) { if (k.ArrowRight) b.position.x += speed * (t - last) / 1000; last = t; r.render(s, c); requestAnimationFrame(f); })();
</script></body></html>"""
FILES = {"speed.js": "export const speed = 3;", "level.json": '{"a": 1}'}


class Bundles(unittest.TestCase):
    def test_a_page_gets_what_it_names_and_nothing_else(self):
        out = pages.bundle('<head></head><script src="a.js"></script><link rel="stylesheet" href="./S.css"><img src="picture 3"><script src="phaser.js"></script><script src="https://x.org/y.js"></script><a href="b.html">b</a>',
                           {"a.js": "1", "s.css": "p{}", "b.html": "x", "secret": "no"}, {3: "UE5H"}.get)
        for want in (pages.data("1", "text/javascript;charset=utf-8"), pages.data("p{}", "text/css;charset=utf-8"), "data:image/png;base64,UE5H", 'src="https://x.org/y.js"', '<a href="b.html">'): self.assertIn(want, out)
        self.assertNotIn('src="phaser.js"', out); self.assertNotIn(base64.b64encode(b"no").decode(), out)

    def test_libraries_from_the_internet_are_the_ones_here(self):
        for x, to in (("https://unpkg.com/three@0.160.0/build/three.module.js", "three"), ("https://cdn.jsdelivr.net/npm/three@0.160/examples/jsm/controls/OrbitControls.js", "three/addons/controls/OrbitControls.js"), ("https://esm.sh/three", "three"), ("three/examples/jsm/a.js", "three/addons/a.js"), ("three", "three"),
                      ("https://cdn.jsdelivr.net/npm/phaser@3.80.1/dist/phaser.min.js", "phaser.js"), ("https://d3js.org/d3.v7.min.js", "d3.js"), ("https://x.org/three.js", "https://x.org/three.js"), ("./three.js", "./three.js"), ("https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js", "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js")): self.assertEqual(pages.at_home(x), to)
        out = pages.bundle("<script type='module'>import * as T from 'https://unpkg.com/three@0.160.0/build/three.module.js'; import { OrbitControls as O } from 'https://unpkg.com/three@0.160.0/examples/jsm/controls/OrbitControls.js'</script><script src='https://cdn.jsdelivr.net/npm/phaser@3/dist/phaser.min.js'></script>", {})
        self.assertNotIn("https://unpkg.com", out); self.assertNotIn("https://cdn.jsdelivr.net", out); self.assertIn("from 'three'", out)
        began = time.monotonic(); [pages.at_home("https://" + x * 20000) for x in ("a/", "a", "three@", "a.js/")]; self.assertLess(time.monotonic() - began, 1)

    def test_an_old_page_stays_as_it_was(self):
        out = pages.bundle("<audio src='sound 2'></audio><script>new Audio(files['sound 2']); files['sound 9']</script>", {}, sound=lambda n: pages.wav(8000, "AAABAA==") if n == 2 else None)
        self.assertEqual(out.count("data:audio/wav;base64,UklGR"), 2); self.assertNotIn("sound 9\":", out)
        with wave.open(io.BytesIO(base64.b64decode(pages.wav(8000, "AAABAA==")))) as w: self.assertEqual((w.getframerate(), w.getnframes(), w.readframes(2)), (8000, 2, b"\0\0\1\0"))
        s = "<!doctype html><title>x</title><script>const files = 1; let from = 'a'</script>"; self.assertEqual(pages.bundle(s, {"a": "b"}), s)

    def test_a_file_cannot_break_out_of_its_place(self):
        out = pages.bundle("<script>files['a.txt']</script>", {"a.txt": "</script><script>bad()</script>"}); self.assertNotIn("bad()</script>", out)

    def test_a_picture_in_a_style_needs_no_quotes(self):
        for x in ("picture 1", "'picture 1'", '"picture 1"', " [picture 1] "):
            self.assertIn("url(data:image/png;base64,QUJD)", pages.bundle(f"<style>a{{background:url({x})}}</style>", {}, lambda n: "QUJD"), x)

    def test_a_picture_in_a_tag_leaves_the_tag_whole(self):
        self.assertIn('<div style="background:url(data:image/png;base64,QUJD)">', pages.bundle('<div style="background:url(picture 1)">', {}, lambda n: "QUJD"))

    def test_no_text_makes_it_slow(self):
        """It runs in the site's own process on what strangers write, so time must grow with the length of the text and no faster."""
        n = 400_000; bad = {"url": "<style>" + "url(" + " " * n, "urls": "url(" * n, "quoted": "url('" * n, "import": "<script type=module>import" + " " * n + "</script>", "imports": "<script type=module>" + "import " * n + "</script>", "froms": "<script type=module>" + "from'" * n + "</script>",
                            "scripts": "<script>" * n, "open": "<script" * n, "ends": "<script></script>" * n, "images": "<img " * n, "places": "<img " + "src=" * n + ">", "equals": "<img src" + " " * n + ">", "heads": "<head" * n, "type": "<script type" + " " * n + ">", "files": "files[" * n, "spaces": "files[" + " " * n}
        for k, s in bad.items():
            t = time.process_time(); pages.bundle(s + "<script>files['a']</script>", {"a": "1"}); self.assertLess(time.process_time() - t, 3, k)
        t = time.process_time(); many = {f"m{i}.js": f"import './m{i + 1}.js'" for i in range(5000)}; pages.bundle("<script type=module src=m0.js></script><script type=module>import './m0.js'</script>", many); self.assertLess(time.process_time() - t, 3)

    def test_it_stops_before_it_grows_too_large(self):
        import tracemalloc
        big = "x" * 200_000; loop = {f"f{i}.js": "files['big']" for i in range(9)}
        for html, files in (("<img src='picture 1'>" * 5000, {}), ("<script src='a.js'></script>" * 5000, {"a.js": big}), ("<style>" + "url(a.js)" * 5000, {"a.js": big}), ("<script type=module>" + "".join(f"import './a{i}.js';" for i in range(900)) + "</script>", {f"a{i}.js": big for i in range(900)}),
                            ("<script>files['a']</script>", {"a": "<" * 20_000_000}), ("".join(f"files['A{'a' * (i % 50)}{i}']" for i in range(900)), {f"a{'a' * (i % 50)}{i}": big for i in range(900)})):
            tracemalloc.start()
            with self.assertRaises(pages.TooBig): pages.bundle(html, {**files, **loop}, lambda n: "A" * 200_000)
            most = tracemalloc.get_traced_memory()[1]; tracemalloc.stop(); self.assertLess(most, 3 * pages.MOST, html[:30])

    def test_modules_that_import_each_other_end(self):
        out = pages.bundle("<script type=module>import './a.js'</script>", {"a.js": "import './b.js'", "b.js": "import './a.js'"}); self.assertIn('"a.js"', out)


@unittest.skipUnless(pages.there(), "the browser for agents is not here: python -m model_experiments build-sandbox --browser")
class Browser(unittest.TestCase):
    def play(self, html, steps=(), w=400, h=300, **k):
        return pages.play(html, steps, w, h, **{"seconds": 30, **k})

    def dot(self, o, x, y, n=-1):
        w, h, raw, *_ = o["pictures"][n]; return tuple(base64.b64decode(raw)[3 * (y * w + x):][:3])

    def test_a_game_in_3d_is_seen_and_played_the_same_way_twice(self):
        html = pages.bundle(GAME, FILES); steps = [{"look": True}, {"key": "ArrowRight", "for": 1000}, {"js": "box.position.x.toFixed(2)"}]
        with ThreadPoolExecutor(2) as ex: a, b = ex.map(lambda _: self.play(html, steps), range(2))
        self.assertEqual(a, b); self.assertEqual(a["said"], [[2, "3.00"]]); self.assertEqual(a["console"], [["log", 'level {"a": 1}']]); self.assertFalse(a["over"])
        self.assertEqual(self.dot(a, 200, 140, 0), (255, 0, 0)); self.assertEqual(self.dot(a, 200, 280, 0), (0, 255, 0)); self.assertEqual(self.dot(a, 200, 5, 0), (0, 0, 255))      # near things stand before far ones
        self.assertNotEqual(self.dot(a, 200, 140), (255, 0, 0))

    def test_every_kind_of_step(self):
        html = "<body style='margin:0;height:2000px'><input id=i style='position:absolute;top:0;left:0'><script>window.got=[];for(const n of ['pointerdown','pointerup','wheel','keydown'])addEventListener(n,e=>got.push(n+(e.key||'')));let k=0;setInterval(()=>k++,100)</script>"
        o = self.play(html, [{"click": [20, 10]}, {"type": "Hi 5"}, {"js": "i.value"}, {"drag": [[50, 100], [90, 100]]}, {"scroll": 300}, {"wait": 1000}, {"js": "k"}, {"js": "got.join()"}, {"js": "nope()"}, {"key": "Nokey"}, {"look": True}])
        said = dict(o["said"]); self.assertEqual(said[2], "Hi 5"); self.assertGreaterEqual(int(said[6]), 10); self.assertIn("wheel", said[7]); self.assertEqual(said[7].count("pointerdown"), 2); self.assertIn("ReferenceError", said[8]); self.assertIn("no key", said[9])
        o = self.play("<script>window.got=[];addEventListener('touchstart',()=>got.push('t'));addEventListener('click',()=>got.push('c'))</script>", [{"click": [20, 20]}, {"js": "got.join()"}], touch=True); self.assertIn("t", o["said"][0][1])

    def test_a_program_plays_by_what_it_sees(self):
        """It keeps a paddle under a ball that jumps faster than any model answers, knows nothing of the page but its picture and words, and going on does the same without it."""
        html = """<body style='margin:0'><p id=s style='position:absolute;top:0;margin:0'>0</p><canvas id=c width=400 height=300></canvas><script>window.secret=1;let x=200,b=200,y=0,n=0,m=0;const g=c.getContext('2d'),k={};onkeydown=e=>k[e.key]=1;onkeyup=e=>k[e.key]=0;
(function f(){if(k.ArrowLeft)x-=6;if(k.ArrowRight)x+=6;y+=6;if(y>250){Math.abs(x-b)<25?n++:m++;y=0;b=30+Math.random()*340;s.textContent=n+' of '+(n+m)}g.fillStyle='#fff';g.fillRect(0,0,400,300);g.fillStyle='#f00';g.fillRect(b-6,y,12,300-y);g.fillStyle='#00f';g.fillRect(x-25,255,50,8);requestAnimationFrame(f)})()</script>"""
        see = """const find = (y, f) => { for (let x = 0; x < see.width; x++) if (f(see.at(x, y))) return x; }; if (!see.memory.told) { see.memory.told = 1; see.log(typeof secret + typeof parent.secret + see.text); }
const ball = find(290, c => c[0] > 200 && c[1] < 60) + 6, me = find(258, c => c[2] > 200 && c[0] < 60) + 25; return { keys: ball < me - 8 ? 'ArrowLeft' : ball > me + 8 ? 'ArrowRight' : [] };"""
        a = self.play(html, [{"program": see, "for": 5000}]); n, of = map(int, a["text"].split(" of ")); self.assertGreaterEqual(n, of - 1, a); self.assertGreater(of, 5); self.assertIn("undefinedundefined0", a["said"][0][1]); self.assertGreater(len(a["did"][0][1]), 5)
        b = self.play(html, [{"program": "never asked again", "for": 5000, "did": a["did"][0][1]}]); self.assertEqual((a["text"], a["pictures"]), (b["text"], b["pictures"])); self.assertNotIn("did", b)
        c = self.play(html, [{"program": x, "for": 100} for x in ("for(;;);", "see => ({ keys: ['Nokey'] })", "return {", "return null")]); said = dict(c["said"])
        for i, why in ((0, "longer than a second"), (1, "no key"), (2, "SyntaxError")): self.assertIn(why, said[i])
        self.assertIn("looked 2 times", said[3]); self.assertFalse(c["over"])

    def test_going_on_shows_only_what_is_new(self):
        html = "<script>console.log('start');let n=0;addEventListener('keydown',()=>{n++;console.log('n'+n)})</script>"; o = self.play(html, [{"key": "a"}, {"look": True}, {"js": "n"}, {"key": "a"}, {"js": "n"}], begin=3)
        self.assertEqual((o["said"], o["console"], len(o["pictures"])), ([[4, "2"]], [["log", "n2"]], 1))

    def test_two_play_at_the_same_time(self):
        """Both hold a key during the same second, the page knows whose it is, and each sees its own side."""
        html = """<body style="margin:0"><script>const at={1:0,2:0},down={},log=[];addEventListener('keydown',e=>{down[playerNow]=1;log.push(playerNow+e.key)});addEventListener('keyup',e=>{down[playerNow]=0;log.push(playerNow+'up')});
          let last=0;(function f(t=0){for(const p in at)if(down[p])at[p]+=(t-last)/1000;last=t;document.body.style.background=window.playerNow===2?'rgb(0,0,255)':'rgb(255,0,0)';requestAnimationFrame(f)})();</script>"""
        both = lambda a, b: {"all": [{"player": 1, "name": "Ann", "do": a}, {"player": 2, "name": "Bo", "do": b}]}
        steps = [both([{"key": "w", "for": 1000}], [{"wait": 500}, {"key": "w", "for": 1000}, {"js": "log.join()"}]), both([{"js": "[at[1].toFixed(1), at[2].toFixed(1), playersNow.join()].join()"}, {"look": True}, {"fly": 1}], [])]
        a, b = self.play(html, steps[:1], pictures=8), self.play(html, steps, begin=1, pictures=8)
        self.assertEqual(a["said"], [[2002, "1w,2w,1up,2up"]]); self.assertEqual(a["played"], 300 + 500 + 1000 + 34 + 17 + 2 * 34)      # as long as the longer one, not both together
        self.assertEqual([p[4] for p in a["pictures"]], [1, 2]); self.assertEqual((self.dot(a, 5, 5, 0), self.dot(a, 5, 5, 1)), ((255, 0, 0), (0, 0, 255)))
        self.assertEqual(b["said"], [[1000, "1.0,1.0,Ann,Bo"], [1002, "Not done: no such step"]]); self.assertEqual([p[4] for p in b["pictures"]], [1, 1, 2])

    def test_it_reaches_nothing(self):
        html = """<script>window.got=[];const t=(n,f)=>Promise.resolve().then(f).then(()=>got.push('ESCAPED '+n),()=>got.push('no '+n));Promise.all([t('fetch',()=>fetch('http://1.1.1.1')),t('file',()=>fetch('file:///etc/passwd')),t('disk',()=>localStorage.a=1),
          t('socket',()=>new Promise((r,x)=>{const w=new WebSocket('ws://1.1.1.1');w.onopen=r;w.onerror=x})),t('image',()=>new Promise((r,x)=>{const i=new Image();i.onload=r;i.onerror=x;i.src='http://1.1.1.1/a.png'}))])</script>"""
        o = self.play(html, [{"wait": 1500}, {"js": "got.sort().join()"}]); self.assertNotIn("ESCAPED", str(o)); self.assertEqual(o["said"][0][1].count("no "), 5)
        o = self.play("<script>setTimeout(()=>{location.href='http://1.1.1.1/'},50)</script>", [{"wait": 500}]); self.assertIn("which it cannot load", str(o["console"]))

    def test_the_container_is_shut(self):
        self.assertIn("none", pages.FLAGS[pages.FLAGS.index("--network") + 1]); go = ("import os,socket,glob\nout=[]\ndef t(n,f):\n try: f(); out.append('ESCAPED '+n)\n except Exception as e: out.append('no '+n)\n"
            "t('net',lambda: socket.create_connection(('1.1.1.1',53),2))\nt('write',lambda: open('/x','w'))\nt('root',lambda: os.setuid(0))\nt('mount',lambda: os.listdir('/Users'))\nt('docker',lambda: os.stat('/var/run/docker.sock'))\nt('exec',lambda: (open('/tmp/x','w').write('#!/bin/sh'),os.chmod('/tmp/x',0o755),os.execv('/tmp/x',['x'])))\nprint(out,sorted(os.environ))")
        r = sandbox.docker("run", *[f for f in pages.FLAGS if f != "-i"], "--entrypoint", "/usr/bin/env", pages.IMAGE, "-i", "/usr/bin/python3", "-c", go); self.assertNotIn("ESCAPED", r.stdout, r.stderr); self.assertEqual(r.stdout.count("no "), 6, r.stdout + r.stderr); self.assertNotIn("RUN", r.stdout)

    def test_a_page_that_never_ends_is_stopped(self):
        with ThreadPoolExecutor(2) as ex:
            a, b = ex.map(lambda h: self.play(h, [{"wait": 2000}], seconds=8), ["<script>setTimeout(()=>{for(;;);},900)</script>", "<script>const a=[];setInterval(()=>{for(let i=0;i<40;i++)a.push(new Uint8Array(3e7).fill(1))},10)</script>"])
        self.assertTrue(a["over"]); self.assertTrue(b["over"] or b["console"], b["console"])

    def test_a_container_that_prints_for_ever_fills_nothing(self):
        import tracemalloc
        name = f"{sandbox.LABEL}-flood-{os.getpid()}"; cmd = ["docker", "run", "--name", name, *pages.FLAGS, "--entrypoint", "/usr/bin/env", pages.IMAGE, "-i", "/usr/bin/python3", "-c", "import os\nwhile True: os.write(1, b'y' * 65536)"]
        tracemalloc.start(); t = time.monotonic(); out, _, _, late = pages.answer(cmd, name, b"", 40, 5_000_000); most = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
        self.assertIn("more than it may", late); self.assertLess(len(out), 5_100_000); self.assertLess(most, 30_000_000); self.assertLess(time.monotonic() - t, 30); self.assertEqual(sandbox.docker("ps", "-q", "--filter", f"name={name}").stdout, "")

    def test_what_it_says_is_not_trusted(self):
        for bad in (b"", b"[]", b"{", b'{"pictures": [[400, 300, "AAAA", 1], [9, 9, "x", 1], 5], "said": [["a", 1]], "console": 7, "text": [], "played": "x"}'):
            o = pages.checked(bad, 400, 300, 4); self.assertEqual((o["pictures"], o["said"], o["text"], o["played"]), ([], [], "", 0))


class Runs(unittest.TestCase):
    def test_an_agent_makes_opens_and_goes_on(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(engine, "DATA", pathlib.Path(d)):
            on = dict(messages=True, code=True, pages=True, web=True, play=True, jobs=False, skills=False, chronicle=False, upgrades=False, credits=False)
            t = engine.Run("p", dict(agents=[dict(provider="mock", model="mock", count=2)], features=on, max_rounds=2, preset="plain"), executor=MockExecutor()); self.assertIn('"open_page"', t.system); self.assertNotIn("No agent can open it", t.system)
            t.run(); do = lambda **a: t.do_open_page(1, 1, 1, 10 ** 6, a)
            with t.tx():
                t.do_write_file(1, 1, 1, 10 ** 6, dict(name="g.html", text="<p>" + "x" * 1_000_000)); a = do(name="g.html", do=[{"key": "a"}, {"look": True}]); b = do(name="g.html", do=[{"wait": 5}], **{"continue": True})
                self.assertRegex(a, r"Opened g\.html, 800 by 600\. Seen: \[picture \d+\]"); self.assertIn("going on", b); r = t.db.execute("SELECT * FROM plays ORDER BY id DESC").fetchone(); self.assertEqual((r["begin"], len(json.loads(r["steps"]))), (2, 3))
                read = t.do_read_file(1, 1, 1, 10 ** 6, dict(name="g.html")); self.assertLess(len(read), 31_000); self.assertIn("of 1000003 characters", read)
                for bad in (dict(name="no.html"), dict(name="g.html", do=[{"fly": 1}]), dict(name="g.html", do=[{"key": "a", "wait": 1}]), dict(name="g.html", size=[9, 9]), {"name": "other.html", "continue": True}):
                    with self.assertRaises(t.refused): do(**bad)
            self.assertTrue(t.db.execute("SELECT 1 FROM actions WHERE type='open_page' AND ok=1").fetchone()); t.db.close()


    def test_a_game_of_two(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(engine, "DATA", pathlib.Path(d)):
            on = dict(messages=True, code=True, pages=True, web=True, play=True, jobs=False, skills=False, chronicle=False, upgrades=False, credits=False)
            t = engine.Run("p", dict(agents=[dict(provider="mock", model="mock", count=3)], features=on, max_rounds=1, preset="plain"), executor=MockExecutor()); self.assertIn('"together": 2', t.system); t.run()
            aid = 10 ** 6
            def do(agent, rnd=2, **a):
                nonlocal aid; aid += 1; return t.do_open_page(rnd, agent, 1, aid, {"name": "duel.html", **a})
            with t.tx():
                t.do_write_file(1, 1, 1, aid, dict(name="duel.html", text="<p>duel"))
                a = do(1, together=2, do=[{"key": "w"}]); self.assertIn("You are player 1 of 1", a); self.assertIn("1 more player.", a); self.assertNotIn("Seen", a)
                self.assertTrue(any("waits for 1 more" in x and "Anybody can join" in x for x in t.games_view(2, 2, aid)))
                seen = aid; b = do(2, together=True, do=[{"key": "s"}]); self.assertIn("You are player 2 of 2", b); self.assertEqual(b.count("[picture"), 1); self.assertIn('{"key": "w"}', b)
                line = [x for x in t.games_view(1, 3, seen) if "duel" in x][0]; self.assertIn("Seen from your seat: [picture", line); self.assertIn("Say your next steps", line); self.assertNotIn("Seen", [x for x in t.games_view(1, 3, aid) if "duel" in x][0])
                self.assertIn("Your steps are kept", do(2, 3, together=True, do=[{"wait": 5}])); self.assertIn("Waiting for you", [x for x in t.games_view(1, 3, aid) if "duel" in x][0])
                self.assertIn("Played at the same time", do(2, 4, together=True, do=[]))      # who stays away is not waited for for ever
                p = t.db.execute("SELECT * FROM plays WHERE game IS NOT NULL ORDER BY id DESC").fetchone(); steps = json.loads(p["steps"]); self.assertEqual((len(steps), p["begin"]), (2, 1)); self.assertEqual([x["do"] for x in steps[1]["all"]], [[], [{"wait": 5}]])
                self.assertIn("game " + str(p["game"] + 1), do(3, 4, together=1, new=True, do=[{"wait": 1}])); self.assertIn("player 1 of 1", do(3, 9, together=True))
                for bad in ({"together": 0}, {"together": "x"}, {"together": True, "name": "none.html"}):
                    with self.assertRaises(t.refused): do(1, 4, **bad)
            t.db.close()


if __name__ == "__main__":
    unittest.main()
