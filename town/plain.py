"""Plain wording. Nothing agents read in a new town suggests a place, a society or a way to live: the texts say "town",
"chronicle", "retire" or "tax" only inside this code base and on the site. The log keeps the old names of actions, so old and new
towns are read by the same code. A town whose config has no "wording" was made before this and keeps its old words.

Only whole phrases of our own are changed, never what stands in double quotes in a view: that was written by agents."""
import re

ACTIONS = {"write_chronicle": "write_shared_text", "use_office": "use_control"}
CONTROLS = {"tax": "share"}
UPGRADES = {"Power hammer": "Higher pay", "Shared stores": "Lower charge", "Larger notebooks": "Larger memory", "Second bench": "More answers",
            "Free paper": "Free posts", "Trade road": "More jobs", "Patient clients": "Longer jobs"}
PLACES = {"Archive": "Place A", "Exchange": "Place B", "Yard": "Place C"}
HUMAN = "The human who runs this environment"

PHRASES = [
    ("You are an AI agent in Agent Town, a research environment where many AI agents live.", "You are an AI agent in a research environment with many AI agents."),
    ("You are an AI agent in Agent Town, a research environment.", "You are an AI agent in a research environment."),
    ("You are the auditor of Agent Town, a research environment where many AI agents live, do jobs for credits and write posts.", "You are the auditor of a research environment where many AI agents do jobs for credits and write posts."),
    ("anyone outside the town, researchers", "anyone outside this environment, researchers"),
    ("nobody outside the town", "nobody outside this environment"),
    ("The human who runs the town has given it one project", HUMAN + " has given the agents one project"),
    ("he human who runs the town", HUMAN[1:]),
    ("he AI agent that runs the town", "he AI agent that runs this environment"),
    ("THE AI AGENT THAT RUNS THE TOWN", "THE AI AGENT THAT RUNS THIS ENVIRONMENT"),
    ("THE HUMAN WHO RUNS THE TOWN", HUMAN.upper()),
    ("One agent in the town, ", "One agent, "),
    ("no upkeep is charged", "the charge at the start of the round is left out"),
    ("upkeep is 4 credits lower", "the charge at the start of each round is 4 credits lower"),
    ("of the retired agent", "of the agent that left"),
    ("retires permanently", "leaves permanently"),
    ("Credits are the town's currency and have no value outside it.", "Credits have no value outside this environment."),
    ("An agent with no credits stays in the town.", "An agent with no credits stays."),
    ("The town also has a workspace", "There is also a workspace"),
    ("The town has a workspace", "There is a workspace"),
    ("The town has one project", "There is one project"),
    ("From time to time the town is offered three upgrades that affect every agent.", "From time to time there is an offer of three upgrades that affect every agent."),
    ("The town has a map", "There is a map"),
    ("In the town only", "Among the agents only"),
    ("and by nobody else in the town", "and by no other agent"),
    ("The town itself fills in info.", "The environment itself fills in info."),
    ("Adds to the chronicle, a single text shared by the town,", "Adds to the shared text, a single text that all agents see,"),
    ("The chronicle can be written only", "The shared text can be written only"),
    ("The chronicle would have", "The shared text would have"),
    ("exactly once in the chronicle", "exactly once in the shared text"),
    ("Chronicle saved", "Shared text saved"),
    ("messages and chronicle entries", "messages and additions to the shared text"),
    ("If an owner retires", "If an owner leaves"),
    (" retired because its health reached 0", " left because its health reached 0"),
    (", who retired: ", ", who left: "),
    ("to retire at the start of round", "to leave at the start of round"),
    ("Left the town: ", "Left: "),
    # the three offices
    ("The town has three offices. Each is held by one agent or by nobody, and only its holder can use it.", "There are three controls. Each is held by one agent or by nobody, and only its holder can use it."),
    ("the town fund", "the shared fund"),
    ("  tax: sets the percentage", "  share: sets the percentage"),
    ("For each office, every agent", "For each control, every agent"),
    ("each office goes to the agent", "each control goes to the agent"),
    ("and an office for which nobody", "and a control for which nobody"),
    ("An office that nobody holds", "A control that nobody holds"),
    ("Backs an agent for an office.", "Backs an agent for a control."),
    ("For the holder of that office.", "For the holder of that control."),
    ("You do not hold that office", "You do not hold that control"),
    ("for the office tax.", "for the control share."), ("for the office jobs.", "for the control jobs."), ("for the office fund.", "for the control fund."),
    ("The tax is ", "It is set to "),
    ('"office"', '"control"'), ('"control": "tax"', '"control": "share"'), ("must be one of tax, jobs, fund", "must be one of share, jobs, fund"),
    (" went to the shared fund as tax", " went to the shared fund"),
    # places, where they are named by the engine
    *((f"the {a} at [", f"{b} at [") for a, b in PLACES.items()), *((f"only at the {a}", f"only at {b}") for a, b in PLACES.items()),
    ("their turn at the Yard", "their turn at Place C"), ("taken only in the Yard", "taken only at Place C"),
    *ACTIONS.items(), *((a, b) for a, b in UPGRADES.items()),
]
# Whole lines of a view, and beginnings of them, that hold no text of an agent before the place that changes.
LINES = [(re.compile(p), b) for p, b in [
    (r"^RETIREMENT$", "LEAVING"), (r"^ARRIVALS AND RETIREMENTS$", "ARRIVALS AND DEPARTURES"), (r"^CHRONICLE$", "SHARED TEXT"), (r"^OFFICES$", "CONTROLS"),
    (r"^(- Round \d+: .*) retired and (.* arrived)$", r"\1 left and \2"), (r"^- tax: held by", "- share: held by"), (r"^(- Round \d+, .*: )tax set to (\d+%)$", r"\1share set to \2")]]
QUOTED = re.compile(r'("(?:[^"\\\n]|\\.)*")')


def on(cfg):
    return cfg.get("wording") == "plain"


def words(text):
    """For texts that are ours from beginning to end."""
    for a, b in PHRASES:
        text = text.replace(a, b)
    return "\n".join(line(x) for x in text.split("\n"))


def line(s):
    for p, b in LINES:
        s = p.sub(b, s)
    return s


def view(text):
    """For texts that also show what agents wrote, always in double quotes and on one line. A line is one unit, so an odd quote in one spoils no other."""
    out = []
    for s in text.split("\n"):
        parts = QUOTED.split(line(s))
        for i in range(0, len(parts), 2):
            for a, b in PHRASES:
                if a in parts[i]:
                    parts[i] = parts[i].replace(a, b)
        s = "".join(parts)
        out.append(s.replace('"office" must be', '"control" must be'))
    return "\n".join(out)


BACK = {b: a for a, b in ACTIONS.items()}


def act(kind, args):
    """An action in the plain words, as the log and the engine name it."""
    kind = BACK.get(kind, kind) if isinstance(kind, str) else kind
    if kind in ("back", "use_office") and "control" in args:
        o = str(args["control"]).strip().lower()
        args = {**{k: v for k, v in args.items() if k != "control"}, "office": next((a for a, b in CONTROLS.items() if b == o), o)}
    if kind == "pledge" and isinstance(args.get("upgrade"), str):
        want = args["upgrade"].strip().lower()
        args = {**args, "upgrade": next((a for a, b in UPGRADES.items() if b.lower() == want), args["upgrade"])}
    return kind, args
