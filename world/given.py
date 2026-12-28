"""A page that a run is given to play: agents get one finished page, the same for all of them, and can open it but neither read nor change it.
The setting: {"name": "game.html", "title": ..., "score": the words beside the number that counts, or None}. Its source comes with it as "text" when a run is made and goes
into the shared files, not into the settings. The number is read from what the page shows, words painted on a canvas too, after every step."""
import re

from .db import insert

KEYS = {"name", "title", "score", "text", "world", "file"}      # the last two: the run and the file it was taken from
OFF = ("project", "folder", "computer")                 # with these, agents could read the page's source
LETTER = r"[^\W\d_]"
WORD = rf"{LETTER}(?:{LETTER}|['’-](?={LETTER}))*"
NUMBER = r"[-−+]?\d[\d,]*(?:\.\d+)?(?![\d:])"
BEFORE = re.compile(rf"(?<!{LETTER})(?<!{LETTER} )({WORD}(?: {WORD}){{0,2}})\s{{0,4}}[:=#×]?\s{{0,4}}({NUMBER})")      # Score: 12, also on two lines
AFTER = re.compile(rf"^\W*({NUMBER})\s{{0,4}}({WORD}(?: {WORD})?)\W*$", re.M)                                          # 12 points, alone on its line

# In the page, before its own scripts: what it paints as text, the newest last. After a step the browser asks for that and for the text that stands on the page.
SEEN = """<script>(() => { const at = new Map(); for (const C of [window.CanvasRenderingContext2D, window.OffscreenCanvasRenderingContext2D]) if (C) for (const k of ["fillText", "strokeText"]) { const paint = C.prototype[k];
C.prototype[k] = function (t, x, y, ...more) { const p = Math.round(x) + " " + Math.round(y); at.delete(p); at.set(p, String(t).slice(0, 200)); if (at.size > 200) at.delete(at.keys().next().value); return paint.call(this, t, x, y, ...more); }; }
Object.defineProperty(window, "__seen", { value: () => (document.body ? document.body.innerText : "").slice(0, 4000) + "\\n" + [...at.values()].join("\\n").slice(0, 4000) }); })();</script>"""
READ = "window.__seen ? __seen() : ''"


def check(c, asked=()):
    """What is wrong with the setting is said here, and what it needs is turned on. asked: the switches as somebody set them."""
    g = c.get("given")
    if g is None:
        return
    if not isinstance(g, dict) or set(g) - KEYS or not isinstance(g.get("name"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9 ._-]{0,35}\.html", g["name"]):
        raise ValueError('given is a page to play: {"name": "game.html", "text": its source, "score": the words beside the number that counts}')
    if not all(isinstance(g.get(k), (str, type(None))) for k in ("title", "score", "text")) or len(g.get("title") or "") > 200:
        raise ValueError("given: title, score and text are texts")
    if g.get("score") and not re.fullmatch(rf"{WORD}(?: {WORD}){{0,2}}", g["score"]):
        raise ValueError("given: score is one to three words that stand beside a number on the page, such as Score")
    if on := [k for k in OFF if c["features"].get(k)]:
        raise ValueError(f"given does not go with {', '.join(on)}, where agents could read the page's source")
    if any(k in asked and asked[k] is False for k in ("pages", "web", "play")):
        raise ValueError("given needs pages, web and play: agents who cannot open the page have nothing to do")
    c["features"].update(pages=True, web=True, play=True); c["play"]["server"] = False


def put(db, cfg):
    """The page goes into the files of a new run, and out of its settings."""
    g = cfg.get("given")
    if g and not g.get("text"):
        raise ValueError('given needs "text", the source of the page')
    if g:
        insert(db, "files", agent=None, round=0, name=g["name"], text=g["text"])
    return bare(cfg)


def bare(cfg):
    return {**cfg, "given": {k: v for k, v in cfg["given"].items() if k != "text"}} if cfg and cfg.get("given") else cfg


def numbers(text):
    """{words: number} for every number on a page that has words beside it."""
    out = {}
    for w, n in [*BEFORE.findall(text), *((w, n) for n, w in AFTER.findall(text))]:
        out.setdefault(" ".join(w.split()), float(n.replace(",", "").replace("−", "-")))
    return out


def best(texts, score):
    """The highest number that stood beside these words in what was seen, or None."""
    want = (score or "").casefold()
    return max((v for t in texts for w, v in numbers(t).items() if w.casefold() == want), default=None) if want else None


def told(g, alone):
    """For the agents: what they were given and what counts."""
    who = "You were" if alone else "The agents here were"
    return ["", "THE PAGE", f'{who} given a finished web page, {g["name"]}{", called " + chr(34) + g["title"] + chr(34) if g.get("title") else ""}. open_page opens it in a browser. Its source cannot be read or changed.'
            + (f' The number beside "{g["score"]}" on the page is recorded after each of your steps. What counts is the highest it reaches at any moment of this run.' if g.get("score") else "")]
