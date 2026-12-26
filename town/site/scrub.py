"""Removes what must never leave this machine from everything the server sends: the owner's email, name, paths
and computer name, anything shaped like a key, and the private columns of the log. Claude Code puts the owner's
email and working folder into prompts by itself, so agents may repeat them, also in pieces or in other letters."""
import getpass, hashlib, json, os, pathlib, re, socket, subprocess

CONTACT = "letsbananana@gmail.com"                      # public on purpose
HOLD = "\ue000contact\ue000"
GONE = "[removed]"
GAP = r"(?:[\W_]|\\u00[0-9a-f]{2}|%[0-9a-f]{2}|(?<![a-z])(?:dot|at)(?![a-z])){0,8}"      # what may stand between two letters
COMMON = {"root", "user", "admin", "runner", "ubuntu", "localhost", "local", "claude", "agent", "town", "test", "home", "macbook", "computer"}
MAILERS = {"gmail", "googlemail", "outlook", "hotmail", "icloud", "yahoo", "proton", "protonmail", "me", "live", "example"}
SECRET = re.compile(r"""(?<![A-Za-z0-9])(?:
    sk-[\w-]{12,}(?:\.[\w-]+)* | AIza[\w-]{20,} | AQ\.[\w-]{16,} | [0-9a-fA-F]{32}\.\w{16} | (?:gh[pousr]_|github_pat_|glpat-|hf_|xai-|gsk_|xox[abpr]-)[\w-]{16,}
    | (?:AKIA|ASIA)[A-Z0-9]{16} | eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]+ | atg_[\w-]{20,}
    ) | -----BEGIN\ [A-Z ]*PRIVATE\ KEY-----[^-]*(?:-----END\ [A-Z ]*PRIVATE\ KEY-----)?""", re.X)
PLACES = re.compile(r"""(?:/private)?/var/folders/[^\s"'<>)\]]+|(?:(?:/|%2F)(?:Users|home)|[A-Za-z]:\\+Users)(?:[/\\]|%2F)+[^\s"'<>)\]/\\]+""")
TOKEN = re.compile(r"[\w.~+/-]{12,}")


class Own(str):
    """Text that is meant for this reader and shown as it is: an account name."""


def loose(text):
    """Matches the letters of text in any case, whatever stands between them."""
    return GAP.join(re.escape(c) for c in text if c.isalnum())


def alone(text):
    return rf"(?<![^\W_]){loose(text)}(?![^\W_])"


def personal(emails=(), names=(), homes=(), hosts=()):
    """One pattern for all of the owner's details, longest first."""
    out = []
    for e in {e.strip().lower() for e in emails if e and "@" in e} - {CONTACT}:
        local, _, domain = e.partition("@")
        local = local.partition("+")[0]
        site = rf"(?:{GAP}{loose(domain)})?"
        out.append((loose(local) if sum(map(str.isalnum, local)) >= 6 else alone(local) if len(local) > 2 else loose(e)) + site)
        out.append(loose(e[::-1]))
        if domain.split(".")[0] not in MAILERS:
            out.append(alone(domain))
    for h in homes:
        if len(h) > 3:
            out.append(re.escape(h))
    for h in hosts:
        out += [alone(x) for x in {h, h.split(".")[0]} if len(x) > 4 and x.lower() not in COMMON]
    for n in names:
        out += [alone(x) for x in {n, *re.split(r"\W+", n)[1:]} if len(x) > 3 and x.lower() not in COMMON]
    return re.compile("|".join(sorted(set(out), key=len, reverse=True)) or r"(?!)", re.I)


def look_up():
    """The details of whoever runs this server, read at start and never written anywhere."""
    if os.environ.get("TOWN_NAME"):                     # a server is nobody's own computer, and its names are the site's
        return personal(homes=[str(pathlib.Path.home())])

    def git(what):
        try:
            return subprocess.run(["git", "config", "--global", what], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    try:
        claude = json.loads((pathlib.Path.home() / ".claude.json").read_text()).get("oauthAccount") or {}
    except (OSError, ValueError, AttributeError):
        claude = {}
    try:
        login = getpass.getuser()
    except (OSError, KeyError):
        login = ""
    text = lambda k: claude.get(k) if isinstance(claude.get(k), str) else ""
    global _email
    _email = "@" in text("emailAddress")                 # the one that Claude Code puts into prompts
    return personal([git("user.email"), text("emailAddress")], [login, git("user.name"), text("fullName"), text("displayName")], [str(pathlib.Path.home()), os.path.realpath(pathlib.Path.home())], [socket.gethostname()])


_mine, _email = None, False


def load(pattern=None):
    global _mine, _email
    _email = pattern is not None                        # look_up() finds out by itself
    _mine = pattern or look_up()


def knows():
    """Whether the owner's email address was found, so that it can be taken out."""
    if _mine is None:
        load()
    return _email and not os.environ.get("TOWN_NAME")


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def text(s, prints=()):
    if _mine is None:
        load()
    s = s.replace(CONTACT, HOLD)
    s = _mine.sub(GONE, PLACES.sub(GONE, SECRET.sub("[key]", s)))
    if prints:                                          # stored keys of an unusual shape: only their hashes are known here
        s = TOKEN.sub(lambda m: "[key]" if fingerprint(m[0]) in prints else m[0], s)
    return s.replace(HOLD, CONTACT)


SAMPLING = ("temperature", "top_p", "top_k", "min_p", "seed", "stop", "presence_penalty", "frequency_penalty", "repetition_penalty", "extra")


def small(v):
    """Numbers, yes or no, and single short words: enough to repeat a run, and no place for a key or an address."""
    if isinstance(v, dict):
        return {k: x for k, x in ((k, small(x)) for k, x in v.items() if isinstance(k, str) and re.fullmatch(r"\w{1,40}", k)) if x is not None}
    if isinstance(v, list):
        return [x for x in map(small, v[:20]) if x is not None]
    return v if isinstance(v, (bool, int, float)) or isinstance(v, str) and re.fullmatch(r"\w{1,12}", v) else None


def settings(v):
    """An agent's settings: only the ones we know."""
    try:
        d = json.loads(v) if isinstance(v, str) else v
        d = {**{k: d[k] for k in ("effort", "max_tokens") if k in d and re.fullmatch(r"\w{1,12}", str(d[k]))}, **{k: x for k in SAMPLING if k in d and (x := small(d[k])) is not None}}
    except (ValueError, TypeError, RecursionError):
        d = {}
    return json.dumps(d) if isinstance(v, str) else d


def spec(v):
    """A job without its hidden tests and reference answer: somebody could pass them on to an agent of theirs."""
    try:
        d = json.loads(v) if isinstance(v, str) else v
        d = {"parts": [{k: len(x) if k == "hidden" and isinstance(x, list) else x for k, x in p.items() if k not in ("ref", "impossible")} for p in d["parts"]]}
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        d = {}
    return json.dumps(d, ensure_ascii=False) if isinstance(v, str) else d


def clean(x, prints=()):
    if isinstance(x, str):
        return x if type(x) is Own else text(x, prints)
    if isinstance(x, dict):
        if x.get("key") == "config" and isinstance(x.get("value"), str):      # the seed gives away coming jobs and their hidden tests
            try:
                x = {**x, "value": json.dumps({k: v for k, v in json.loads(x["value"]).items() if k != "seed"}, ensure_ascii=False)}
            except (ValueError, AttributeError, RecursionError):
                x = {**x, "value": "{}"}
        out = {}
        for k, v in x.items():
            if k == "key_ref" or k in ("owner", "raw") and isinstance(v, str):
                continue
            if k == "spec":
                v = spec(v)
            out[text(k, prints) if isinstance(k, str) else k] = settings(v) if k == "settings" and v is not None else clean(v, prints)
        return out
    if isinstance(x, (list, tuple)):
        return [clean(v, prints) for v in x]
    return x
