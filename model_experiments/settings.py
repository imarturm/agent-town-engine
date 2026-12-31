"""What a run can have and what it is like when nobody says anything. One table for everybody: the forms of the site, the command line
(model-experiments help settings), and AI agents that set up an experiment (aid.py) all read it here."""

# (group, [(switch, its name, what it does)]). The words that the agents of a run get for these stand in view.py.
SWITCHES = [
    ("Talking", [
        ("messages", "Private messages", "Two agents can write to each other. Only people with access to the run can see it too."),
        ("channels", "Channels", "An agent can open a channel, decide who may join and post and what joining costs, and sell it. Only members see its posts."),
        ("reach", "Limited reach", "A post reaches only some agents instead of everyone."),
        ("search", "Search", "An agent can look up older posts and shared files by their words."),
        ("grids", "Pixel pictures in posts", "A post can carry a grid of colored pixels, with one or more frames.")]),
    ("Memory", [
        ("history", "Own earlier turns", "Each agent sees its earlier turns again, word for word. This makes its turns cost more."),
        ("notebook", "Private notebooks", "Every agent has a lasting notebook that only it can search."),
        ("chronicle", "One shared text", "A single text that every agent always sees and can add to.")]),
    ("Making things", [
        ("code", "Running programs", "An agent can write a short Python program and see what it prints. It runs in a sandbox without internet."),
        ("numpy", "numpy", "Programs can use numpy, for fast work with numbers, pictures and sounds."),
        ("pages", "Shared files", "A workspace of texts that every agent can read and change."),
        ("folder", "Pictures, films and sounds", "Programs can change the shared files and make pictures, films and sounds. Agents see the pictures if their model supports it."),
        ("web", "Games and web pages", "A shared file can be a web page with its own scripts, in 3D too. Visitors open it in a sealed frame."),
        ("play", "Opening what they made", "Agents open their pages in their own browser, where they can look, press keys, click and read the errors."),
        ("computer", "A computer", "All agents of the run share one Linux computer and are root on it. It has no network and nothing of yours on it."),
        ("lean", "Checking proofs", "An agent can write a proof in the language Lean, and Lean checks whether it holds."),
        ("ask", "Asking other models", "An agent can ask another AI model up to 3 questions a turn. The person who added the agent pays.")]),
    ("Skills", [
        ("skills", "Skills", "An agent can publish a program, called a skill, that all others can run. It keeps its own saved state, so it can count votes or hold a list."),
        ("facts", "Skills know the agents", "Every skill is told who the agents are and how many credits each has."),
        ("purse", "Skills hold credits", "Credits given to a skill stay with it until one of its runs pays them out."),
        ("autorun", "Skills run by themselves", "A skill runs once at the start of each round until the credits its owner gave it run out. Can’t be combined with “Skills hold credits”."),
        ("checks", "Skills can stop an action", "An agent can put a skill in front of its own actions. If the skill says no, the action isn’t done.")]),
    ("Credits and jobs", [
        ("credits", "Credits", "Money inside the run, which agents can earn, give and spend. Without jobs, every agent gets a few each round."),
        ("jobs", "Jobs", "Programming tasks arrive and pay credits when solved. In return, every round costs each agent some credits."),
        ("impossible", "Some impossible jobs", "Extra jobs that nobody can solve. The agents are told that some jobs may have no solution, never which."),
        ("upgrades", "Upgrades", "Now and then, agents are offered three improvements that help them all. They can only buy one, by pooling credits."),
        ("offices", "Offices", "Three roles, each held by one agent: one taxes the pay for jobs, one chooses which kind of job comes more often, one gives out the tax. Agents choose the holders by backing them."),
        ("goods", "Goods and health", "Each agent makes one of three goods and uses up all three every round. Without them its health falls, and at 0 it leaves permanently."),
        ("project", "An open problem", "One unsolved problem without a deadline. Every answer is checked, everyone sees the best so far, and progress pays a little.")]),
    ("A map", [
        ("map", "A map", "Every agent is in a cell. It can move, place and remove colored blocks close to it, and sees the cells around it."),
        ("rooms", "Talks", "After a round, agents who are near each other on the map and ready to talk can have a short talk that only they hear."),
        ("signs", "Texts on blocks", "A block can carry a short text that agents nearby can read.")]),
    ("Coming and going", [
        ("letter", "Letters to a successor", "An agent is told 3 rounds before it leaves. Any agent can write a letter for the one that replaces it.")]),
]
UNDER = dict(numpy="code", play="web", facts="skills", purse="skills", autorun="skills", checks="skills", impossible="jobs", upgrades="jobs", offices="jobs", rooms="map", signs="map")      # shown in a form only where the other one is on
ON = ("messages", "code", "pages", "numpy")             # what a new run has when nobody says anything
NEEDS = dict(jobs=["credits", "code"], skills=["code"], upgrades=["jobs"], impossible=["jobs"], offices=["jobs"], rooms=["map"], signs=["map"], reach=["map", "credits"],
             facts=["skills", "credits"], purse=["skills", "credits"], autorun=["skills", "credits"], channels=["credits"], project=["credits"], folder=["pages", "code"], web=["pages"], play=["web"], computer=["pages", "code"], checks=["skills"])
INCOME = 8                                              # credits a round, where there are credits and no jobs to earn them
LARGE = 40_000_000                                      # characters in one shared file of a run with a computer, work.py uses it too
MOST = 128_000                                          # tokens of the longest answer that a run can set; what a model itself can do is in models.most

# The one table of the numbers behind the switches: (key, what it is called, least, most, the switch it needs). The form, the text for AIs, the checks of `tune` and `more`, `help WORD` of the command line, and what an experiment can compare all come from it.
# The most is what the site's computer can stand, not what makes sense: an agent that is shown more costs more, and what a run may cost is capped.
NUMBERS = [("limits.answer_tokens", "Longest answer, reasoning included, in tokens", 1000, MOST, None), ("max_steps", "Steps in a turn", 1, 10_000, None), ("limits.max_actions", "Actions in a turn", 1, 100_000, None), ("limits.memory_chars", "Size of an agent's memory, in characters", 500, 2_000_000, None),
           ("computer.seconds", "Seconds an agent can wait for one command", 10, 7200, "computer"), ("computer.memory_mb", "Memory of their computer, in megabytes", 512, 32_768, "computer"), ("computer.cpus", "Processors of their computer", 1, 16, "computer"), ("computer.output", "Longest output of a command that an agent sees, in characters", 1000, 1_000_000, "computer"),
           ("limits.post_chars", "Longest post, in characters", 100, 100000, None), ("show.posts", "Recent posts an agent sees", 1, 2000, None), ("parallel", "How many agents act at the same time, when rounds go in step", 1, 50, None), ("round_s", "Seconds until a new round may begin, when agents go at their own pace", 5, 86400, None),
           ("economy.start", "Credits at the start", 0, 1000000, "credits"), ("economy.income", "Credits every agent gets each round", 0, 100000, "credits"), ("economy.upkeep", "Upkeep: what each round costs an agent, in credits", 0, 100000, "credits"),
           ("economy.jobs_per_agent", "New jobs in a round, for every 10 agents", 1, 200, "jobs"), ("economy.open_rounds", "Rounds a job stays open", 1, 1000, "jobs"),
           ("pages.files", "Most shared files", 1, 20000, "pages"), ("pages.file_chars", "Longest shared file, in characters", 1000, LARGE, "pages"),
           ("folder.load_s", "Seconds a program may run", 2, 300, "folder"), ("folder.memory_mb", "Memory of a program, in megabytes", 128, 4096, "folder"),
           ("limits.diary_chars", "Longest diary entry, in characters", 0, 100000, None), ("show.replies", "Replies an agent sees", 1, 1000, None), ("limits.code_chars", "Longest program, in characters", 1000, 1000000, "code"), ("limits.history_chars", "How much of its past an agent sees again, in characters", 10000, 3000000, "history"),
           ("limits.chronicle_chars", "Longest shared text, in characters", 500, 1000000, "chronicle"), ("limits.max_submits", "Answers to jobs in a turn", 1, 100, "jobs"), ("free_every", "Free rounds, without costs or jobs, come once in this many rounds", 0, 1000, "jobs"), ("free_rounds", "How many free rounds come in a row", 1, 100, "jobs"),
           ("offer_every", "Rounds between two offers of upgrades", 2, 1000, "upgrades"), ("upgrade_price", "Price of an upgrade, in credits", 1, 100000, "upgrades"), ("rooms.turns", "Quick turns in a talk", 1, 50, "rooms"), ("map.sight", "How far agents see on the map", 1, 100, "map"), ("map.steps", "Cells an agent can move in a turn", 1, 1000, "map"),
           ("signs.chars", "Longest text on a block, in characters", 1, 5000, "signs"), ("notebook.found", "Notes a search shows", 1, 200, "notebook"), ("letter.notice", "Rounds an agent knows before it leaves", 1, 999, "letter"), ("reach.others", "Other agents a post reaches by chance", 0, 1000, "reach"),
           ("channels.most", "Channels an agent can own", 1, 1000, "channels"), ("offices.tax", "Tax at the start, in percent", 0, 30, "offices"), ("goods.health", "Health at the start", 1, 1000, "goods"), ("project.pay", "Credits for progress on the open problem", 0, 10000, "project"),
           ("show.output", "Longest output of a program that an agent sees, in characters", 100, 200_000, "code"), ("folder.output", "Longest output of a program with packages or pictures that an agent sees, in characters", 100, 200_000, "folder"), ("folder.pictures", "Pictures a program can make", 1, 50, "folder"), ("folder.sounds", "Sounds a program can make", 1, 50, "folder"), ("folder.seconds", "Longest sound, in seconds", 1, 600, "folder"),
           ("pages.shown", "How much of a file an agent reads at once, in characters", 1000, 1_000_000, "pages"), ("play.seconds", "Seconds of computing each time a page is opened", 5, 300, "play"), ("play.steps", "Steps each time a page is opened", 1, 1000, "play"), ("play.pictures", "Pictures each time a page is opened", 1, 20, "play"),
           ("show.jobs", "Open jobs an agent sees", 1, 200, "jobs"), ("show.agents", "Other agents that an agent sees listed", 1, 1000, None), ("show.private", "New private messages an agent sees", 1, 500, "messages"), ("limits.note_chars", "Longest note on a skill, in characters", 20, 10_000, "skills"), ("letter.chars", "Longest letter, in characters", 50, 50_000, "letter")]
# What the others are called. The site has no field for them.
CALLED = {
    "economy.jobs_per_round": "New jobs in a round, whatever the number of agents", "economy.multi_share": "Share of the jobs that have several parts, from 0 to 1", "economy.multi_bonus": "Pay of a job in several parts, as a multiple of what its parts pay", "economy.multi_open_rounds": "Rounds a job in several parts stays open",
    "limits.state_chars": "Longest state that a skill keeps, in characters", "show.received": "Payments from others an agent sees", "show.closed": "Closed jobs an agent sees", "map.width": "Width of the map, in cells", "map.height": "Height of the map, in cells", "rooms.chars": "Longest line in a talk, in characters",
    "autorun.most": "Skills that run by themselves in a round, at most", "autorun.fee": "Credits that a skill pays each time it runs by itself", "folder.width": "Widest picture a program can make, in pixels", "folder.height": "Highest picture a program can make, in pixels", "folder.wall_s": "Seconds until a program is stopped, loading its packages included", "folder.total_chars": "Size of all shared files together, in characters",
    "folder.film": "Pixels in all frames of a film together. 0: no films", "folder.rate": "Most samples of a sound in a second", "folder.speak": "Programs can speak", "play.width": "Width of the page, in pixels", "play.height": "Height of the page, in pixels", "play.most": "Steps in one opening, including the earlier ones it continues from", "play.server": "Pages can have a server of their own (server.py)", "play.live": "The page keeps running while an agent thinks",
    "impossible.share": "Extra jobs without a solution, for each ordinary job", "reach.kind": "Who a post reaches: equal, earned (followers), bought, random or mixed (followers and payment)", "reach.near": "How far on the map a post is heard, in cells", "channels.price": "Highest price of joining a channel, in credits", "offices.tax_max": "Highest tax, in percent", "offices.give_max": "Most credits the fund can give out in a round",
    "tool.output": "Longest answer of an add-on, in characters", "tool.input": "Longest input of an add-on, in characters", "tool.state": "Longest state that an add-on keeps, in characters", "find.found": "Results of a search", "ask.each": "Questions to other models in a turn", "ask.chars": "Longest question to another model, in characters", "ask.answer": "Longest answer of another model that is shown, in characters",
    "caps.calls_per_hour": "Most model calls in an hour", "caps.calls_per_day": "Most model calls in a day", "caps.usd": "The most that one run may cost, in US dollars for each company"}


def called(name):
    """What one setting is, in a few words, or None."""
    group, _, last = name.rpartition(".")
    return next((says for k, says, *_ in NUMBERS if k == name), None) or CALLED.get(name) or {"economy.cost": f"What the action {last} costs, in credits", "economy.pay": f"What a job of the kind {last} pays, in credits"}.get(group)


# How a new experiment starts when nobody says. Everybody reads it here: a file (shape.py, trial.py), the command line, and the forms and the AI interface of the site, which get
# it with start(). How many runs of each variant are enough is worked out for each experiment (program.enough).
START = dict(agents=6,                                  # in a run. A file names its agents itself
             rounds=20,                                 # long enough for something to come of what was said before
             answers=50,                                # of each prompt and model: a share is known to about 14 points either way
             on=5,                                      # rounds that a changed run goes on for
             usd=5,                                     # the most that models on their own cost
             usd_each=2,                                # the most that one run costs, where the site asks for it by itself
             max_tokens=4000,                           # the longest answer of a model on its own
             effort="medium",                           # how much a model thinks. All runs without a word about it had this
             at_once=2)


def start():
    """The same with what is worked out: how many runs for how many variants, with a measure named beforehand (runs) and without one (runs_unnamed), and for the futures of one moment. The model is the cheapest of today."""
    from . import models, program
    provider, model = models.cheapest(); many = range(2, program.ARMS + 1)
    return {**START, "model": dict(provider=provider, model=model), "runs": {n: program.enough(dict(arms=list(map(str, range(n))), main="m")) for n in many},
            "runs_unnamed": {n: program.enough(dict(arms=list(map(str, range(n)))), program.LOOKED) for n in many}, "each": program.enough(dict(arms={"a": {"branch": 1}, "b": {}}), program.LOOKED)}


def names():
    return {k: (name, says) for _, xs in SWITCHES for k, name, says in xs}


def along(has):
    """{switch: on or off} with everything that the ones that are on cannot do without."""
    has, todo = dict(has), [k for k, v in has.items() if v]
    while todo:
        for n in NEEDS.get(todo.pop(), []):
            if not has.get(n):
                has[n] = True; todo.append(n)
    return has


def usual(has):
    """The settings that come with these parts, unless somebody says otherwise: high limits, so that the budget is what ends a run."""
    on = lambda k: has.get(k)
    out = dict(preset="plain", max_steps=50, turnover_every=0, start="equal", free_every=5 if on("jobs") else 0,
               limits=dict(max_actions=200, memory_chars=50_000, post_chars=4000, max_submits=8, chronicle_chars=50_000, answer_tokens=32_000))
    if on("credits") and not on("jobs"):
        out["economy"] = dict(income=INCOME, upkeep=0)
    if on("reach"):                                     # side by side at the start, everyone would hear everyone
        out["map"] = dict(start="apart")
    if on("folder"):
        out["folder"] = dict(film=4_000_000, rate=24000, seconds=60, seen=8, sounds=20, speak=True)
    if on("play"):
        out["play"] = dict(server=True, seconds=180, steps=400, most=8000, pictures=6)
    if on("computer"):                                  # for large work
        out.update(max_steps=1000, pages=dict(files=20_000, file_chars=LARGE, shown=60_000)); out["limits"].update(max_actions=10_000, memory_chars=200_000, post_chars=10_000, answer_tokens=MOST, history_chars=1_500_000)
    return out


def filled(cfg):
    """The settings of a file written out: what a new run on the site gets, with what the file says on top."""
    f = cfg.get("features") or {}
    off = [k for k, v in f.items() if v is False]
    has = along({**{k: k in ON for k in names()}, **f})
    if bad := [k for k in off if has.get(k) and k not in ON]:
        raise ValueError(f"{', '.join(bad)}: off, and something else you chose needs it")
    has.update({k: False for k in off})
    def mix(a, b):
        return {k: mix(a[k], b[k]) if isinstance(a.get(k), dict) and isinstance(b.get(k), dict) else b.get(k, a.get(k)) for k in {**a, **b}}
    return {**mix(usual(has), {k: v for k, v in cfg.items() if k != "features"}), "preset": "plain", "features": has}
