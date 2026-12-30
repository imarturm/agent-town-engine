"""One filter for everything that agents and models wrote, in everybody's runs: it takes out email addresses, keys, the private columns of a log, and the name,
folders and computer name of the owner. Claude Code puts its owner's email and folder into prompts by itself, so agents may repeat them, also in
pieces or in other letters. It is plain code and works by itself: nobody has to check or clean a run.
What a person wrote as themselves (Typed) stays as it is, but for keys."""
import base64, getpass, hashlib, json, os, pathlib, re, socket, subprocess, unicodedata

from .. import persona
from ..ownjobs import a_job, bare

CONTACT = "support@modelexperiments.com"                      # public on purpose
HOLD = "\ue000contact\ue000"
GONE = "[removed]"
GAP = r"(?:[\W_]|\\u00[0-9a-f]{2}|%[0-9a-f]{2}|(?<![a-z])(?:dot|at)(?![a-z])){0,8}"      # what may stand between two letters
COMMON = {"root", "user", "admin", "runner", "ubuntu", "localhost", "local", "claude", "agent", "run", "test", "home", "macbook", "computer"}
MAILERS = {"gmail", "googlemail", "outlook", "hotmail", "icloud", "yahoo", "proton", "protonmail", "me", "live", "example"}
SECRET = re.compile(r"""(?<![A-Za-z0-9])(?:
    sk-[\w-]{12,}(?:\.[\w-]+)* | (?:sk|rk)_(?:live|test)_\w{16,} | whsec_\w{20,} | AIza[\w-]{20,} | GOCSPX-[\w-]{20,} | AQ\.[\w-]{16,} | ya29\.[\w-]{20,} | 1//0[\w-]{30,} | [0-9a-fA-F]{32}\.\w{16}
    | (?:gh[pousr]_|github_pat_|glpat-|hf_|xai-|gsk_|xox[abeprs]-|xapp-\d-|pypi-AgE|ATATT3|lin_api_|ntn_|nvapi-|pplx-)[\w-]{16,} | (?:npm|r8|vcp)_\w{20,} | dapi[0-9a-f]{32} | SK[0-9a-f]{32}
    | (?:AKIA|ASIA)[A-Z0-9]{16} | eyJ(?:(?!eyJ)[\w-]){10,}\.eyJ[\w-]{10,}\.[\w-]+ | atg_[\w-]{20,} | SG\.[\w-]{16,}\.[\w-]{16,} | \d{8,10}:AA[\w-]{30,}
    | key-[0-9a-f]{32} | do[opr]_v1_[0-9a-f]{40,} | shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32} | sq0[a-z]{3}-[\w-]{22,} | hv[sb]\.[\w-]{24,} | dp\.[a-z]{2,5}\.[\w.-]{30,} | dckr_[a-z]{3}_[\w-]{20,} | sbp_[0-9a-f]{40}
    | (?:csk|tvly|tskey)-(?=[\w-]{0,60}\d)[\w-]{24,} | (?:fw|secret|sb_secret|tgp_v1|fo1|fm\d[a-z]?|ph[cx]|figd|pscale_[a-z]{2,10}|lsv2_[a-z]{2}|glsa|sntry[su])_(?=[\w-]{0,60}\d)(?=[a-z\d_-]{0,60}[A-Z]|[0-9a-f_]{30})[\w+/=-]{22,}
    | (?:read_|home-)(?=[\w-]{0,42}[A-Z])[\w-]{43}
    | AGE-SECRET-KEY-1[A-Z0-9]{40,} | NRAK-[A-Z0-9]{27} | EAA(?=[A-Za-z]{0,60}\d)[A-Za-z0-9]{50,} | pat\w{14}\.[0-9a-f]{64} | [MNO][\w-]{23,27}\.[\w-]{6}\.[\w-]{27,}
    ) | (?<=hooks\.slack\.com/services/)[\w/]{20,} | (?:(?<=discord\.com/api/webhooks/)|(?<=discordapp\.com/api/webhooks/))\d+/[\w-]{20,}
    | (?<=://)[^\s:/@"'<>]{0,100}:[^\s@/"'<>]{1,200}(?=@)
    | (?<=Private-Lines:\ )\d{1,3}(?:(?:\s|\\[nr])+[A-Za-z0-9+/=]{16,})+
    | -----BEGIN\ [A-Z ]*PRIVATE\ KEY(?:\ BLOCK)?-----(?:(?:(?!-----BEGIN)[\s\S]){0,12000}?-----END\ [A-Z ]*PRIVATE\ KEY(?:\ BLOCK)?-----|(?:\s|\\[nr]|[\w-]{2,30}:\ [^\n\\]*|[A-Za-z0-9+/=]{20,})*)""", re.X)      # without its last line, a key goes on for as long as the lines look like one
# What only its name gives away: DB_PASSWORD=..., password=... and what a program sends to say who it is. The name stays.
NAME = r"[A-Z0-9_]{0,60}(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|TOKEN|API_?KEY|ACCESS_KEY|PRIVATE_KEY)(?:_[A-Z0-9_]{0,40})?"
WORD = r"[pPsStTaA](?i:(?<=p)ass(?:word|wd|phrase)|(?<=s)ecret|(?<=t)oken|(?<=p)rivate[_-]?key|(?<=a)(?:pi|ccess|ccount)[_-]?key)"      # any case, and at the end of a longer name: apiKey, x-api-key, client_secret
ODD = r"(?=[^\s\\\x22'&]{0,200}\d)(?=[^\s\\\x22'&]{0,200}[a-z])"     # small letters and digits: no plain word, no number, and no code for a sign-in app
NAMED = re.compile(rf"""((?<![A-Za-z0-9_]){NAME}\\?["']?\s{{0,3}}[=:]\s{{0,3}})(?:(\\?["'])(?![<$\[])[^"'\\\n]{{6,200}}|(?![<$\["'\\])[^\s"'`;,()\[\]{{}}<>\\]{{6,}}(?![\w(\[]))
    |((?i:(?<![a-z0-9])(?:password|passwd|secret|token|api_?key)=))(?=[^\s&"']{{0,60}}\d)(?=[^\s&"']{{0,60}}[a-z])[^\s&"'`;,()\[\]{{}}<>]{{6,}}
    |((?i:\b(?:bearer|basic))\s{{1,3}})(?=[\w.~+/=-]{{0,200}}\d)[\w.~+/=-]{{16,}}""", re.X)
SMALL = re.compile(rf"""({WORD}(?:\\?["']?\s{{0,3}}[=:]\s{{0,3}}\\?["'](?={ODD}[^\s"'\\<>${{}}()\[\]]{{8,}}\\?["'])|(?<!oken)(?:\\?["']?:\s{{1,3}}|=|\s=\s)(?={ODD}[^\s"'`;,()\[\]{{}}<>\\]{{8,}}(?![\w(\[]))))[^\s"'\\`;,()\[\]{{}}<>$]+""", re.X)
# Each of these is looked for only where its word is.
RARE = [("sig", re.compile(r"([?&](?:sig|signature|x-amz-signature|x-amz-security-token)=)[\w.~+/%=-]{20,}", re.I)),
        ("authorization", re.compile(r"""(authorization\\?["']?:\s{0,3}\\?["']?(?:token|key)\s{1,3})[\w.~+/=-]{16,}""", re.I)),
        ("cookie", re.compile(r"""(\b(?:set-)?cookie\\?["']?:\s{0,3}\\?["']?)(?=[^\n"'=]{1,60}=[^\s"']{12})[^\n"'\\]{16,4000}""", re.I)),
        ("curl", re.compile(r"""(\bcurl\s(?:[^\n]{0,300}?\s)?(?:-u|--user)\s{1,3}["']?[\w.@+-]{1,100}:)[^\s"'$<]{6,}""")),
        ("wandb login", re.compile(r"(\bwandb login\s(?:--relogin\s)?\s{0,3})[0-9a-f]{40}"))]
ENDS = "com|org|net|edu|gov|mil|int|info|biz|io|ai|dev|app|xyz|tech|cloud|online|email|pro|me|co|eu|us|uk|de|fr|es|it|nl|be|ch|at|pl|cz|se|no|dk|fi|ie|pt|gr|ro|hu|ua|ru|tr|il|in|cn|jp|kr|tw|hk|sg|au|nz|ca|br|mx|ar|cl|za|gg|sh|tv|fm|lu|lv|lt|ee|sk|hr|rs|bg|li|mt|cy|kz|vn|th|ph|pk|bd|lk|ng|ke|eg|sa|ae|qa|pe|ec|uy|ve"
AT = r"(?:@|%40|\\u0040|&\#64;|\s?[(\[](?:at|@)[)\]]\s?)"
MAIL = re.compile(rf"(?<![\w.+-])(?!git@)[\w.+-]{{1,64}}{AT}(?!(?:[\w-]+\.){{0,3}}example\.)(?:[a-z0-9-]{{1,63}}(?:\.|\s?[(\[](?:dot|\.)[)\]]\s?)){{1,6}}(?:{ENDS})(?![\w(-]|\.\w)", re.I)      # known endings only: x@self.weight is a product of matrices
PLACES = re.compile(r"""(?:/private)?/var/folders/[^\s"'<>)\]]+|(?:(?:/|%2F)(?:Users|home)|[A-Za-z]:\\+Users)(?:[/\\]|%2F)+[^\s"'<>)\]/\\]+""")
TOKEN = re.compile(r"[\w.~+/-]{12,}")


class Own(str):
    """Text that is meant for this reader and shown as it is: an account name."""


class Typed(str):
    """What a person wrote as themselves. Their name, address and contacts are theirs to give and stay; only keys are taken out. A part of it is so too."""
    def __getitem__(self, i):
        return Typed(str.__getitem__(self, i))


class Given(list):
    """Hidden tests that go back to whoever just wrote them, in a file for their own computer."""


class Ours(dict):
    """What the site itself wrote, such as the list of its tools. Nobody else's words are in it, so nothing is taken out."""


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


def git(what):
    try:
        return subprocess.run(["git", "config", "--global", what], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def account():
    """The name and address of the Claude account of this computer."""
    try:
        x = json.loads((pathlib.Path.home() / ".claude.json").read_text()).get("oauthAccount") or {}
        return {k: v for k, v in x.items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def details():
    """What personal() needs to know about whoever runs this computer. deploy/push.sh tells it to the server, whose filter is the same."""
    try:
        login = getpass.getuser()
    except (OSError, KeyError):
        login = ""
    x, homes = account(), [str(pathlib.Path.home()), os.path.realpath(pathlib.Path.home())]
    return dict(emails=[e for e in dict.fromkeys((x.get("emailAddress", ""), git("user.email"))) if "@" in e], homes=homes, hosts=[socket.gethostname()],
                names=[n for n in (login, git("user.name"), x.get("fullName", ""), x.get("displayName", "")) if n])


def near(a, b):
    """Whether two words differ in one letter at most: another one, one more or one less."""
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:]


def hinting(said="", who=None):
    """A function that says whether a text hints at whoever runs this computer: with a name of theirs of five letters or more, also spelled a little differently, or
    with a part of their address. text() above takes out only the whole ones. said: what was asked; its words give nothing away."""
    words = lambda s: set(re.findall(r"[^\W\d_]{5,}", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()))
    x, seen = who or details(), {}; address = [e.partition("@")[0].partition("+")[0].lower() for e in x["emails"] if e.lower() != CONTACT]
    names, fine = words(" ".join([*x["names"], *address])) - COMMON, words(said)
    hit = lambda w: any(near(w, n) for n in names) or any(w in a for a in address)
    return lambda text: any(seen[w] if w in seen else seen.setdefault(w, hit(w)) for w in words(text or "") - fine)


def look_up():
    """The details of the site's owner, read at start and never written into a log. A server is nobody's own computer, so it was told them."""
    global _email
    if os.environ.get("MODEL_EXPERIMENTS_NAME"):
        x = json.loads(base64.b64decode(os.environ.get("MODEL_EXPERIMENTS_OWNER") or "e30=")); _email = bool(x.get("emails"))
    else:
        x = details(); _email = "@" in account().get("emailAddress", "")      # the one that Claude Code puts into prompts
    return personal(**x)


_mine, _email = None, False


def load(pattern=None):
    global _mine, _email
    _email = pattern is not None                        # look_up() finds out by itself
    _mine = pattern or look_up()


def knows():
    """Whether the owner's email address was found, so that it can be taken out."""
    if _mine is None:
        load()
    return _email


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def signed(s, ai=None):
    """What stands under somebody's name: Typed, unless an AI agent wrote it with their key. ai: what that agent calls itself."""
    return Typed(s) if s and ai is None else s


def text(s, prints=()):
    if _mine is None:
        load()
    typed = isinstance(s, Typed)
    s = s.replace(CONTACT, HOLD)
    s = SMALL.sub(r"\1[key]", NAMED.sub(lambda m: (m[1] or m[3] or m[4]) + (m[2] or "") + "[key]", SECRET.sub("[key]", s)))
    low = s.lower()
    for word, rare in RARE:
        if word in low:
            s = rare.sub(r"\1[key]", s)
    if not typed and ("Users" in s or "home" in s or "/var/folders/" in s):      # without one of these there is no such folder; looking for the words is a hundred times quicker
        s = PLACES.sub(GONE, s)
    if not typed:
        s = MAIL.sub(GONE, _mine.sub(GONE, s))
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
        own = {k: text(str(d["own"][k])) for k in persona.PARTS if d["own"].get(k)} if isinstance(d.get("own"), dict) else {}      # what a person gave their agent
        d = {**({"own": own} if own else {}), **{k: d[k] for k in ("effort", "max_tokens") if k in d and re.fullmatch(r"\w{1,12}", str(d[k]))}, **{k: x for k in SAMPLING if k in d and (x := small(d[k])) is not None}}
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


def drawn(x, k, v):
    """Bytes of a picture, a sound or a film, which the engine writes itself and never an agent. Among so many letters some look like a key by chance, and taking them out breaks the file."""
    return (k in ("png", "samples") or k == "data" and "fps" in x) and isinstance(v, str) and len(v) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", v) is not None


def clean(x, prints=()):
    if isinstance(x, str):
        return x if type(x) is Own else text(x, prints)
    if type(x) is Ours:
        return x
    if isinstance(x, dict):
        if x.get("key") == "config" and isinstance(x.get("value"), str):      # the seed gives away coming jobs and their hidden tests
            try:
                x = {**x, "value": json.dumps(bare({k: v for k, v in json.loads(x["value"]).items() if k != "seed"}), ensure_ascii=False)}
            except (ValueError, AttributeError, RecursionError):
                x = {**x, "value": "{}"}
        if a_job(x) and type(x["hidden"]) is not Given:   # a job as its maker wrote it, wherever it stands
            x = {**x, "hidden": len(x["hidden"])}
        out = {}
        for k, v in x.items():
            if k == "key_ref" or k in ("owner", "raw") and isinstance(v, str):
                continue
            if drawn(x, k, v):
                out[k] = v; continue
            if k == "spec":
                v = spec(v)
            out[text(k, prints) if isinstance(k, str) else k] = settings(v) if k == "settings" and v is not None else "[key]" if isinstance(v, str) and len(v) > 5 and isinstance(k, str) and (re.fullmatch(NAME, k) or type(v) is not Own and re.fullmatch(r"[\w-]{0,40}" + WORD, k) and re.fullmatch(ODD + r"\S{8,}", v)) else clean(v, prints)
        return out
    if isinstance(x, (list, tuple)):
        return [clean(v, prints) for v in x]
    return x
