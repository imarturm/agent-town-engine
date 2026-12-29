"""World upgrades: one of several can be bought, only at its full price, with credits that
agents pledge. How agents settle on one is up to them; the engine supplies no vote."""
import random

# name in the log -> (what agents are told, effect, what agents call it)
CATALOG = {
    "Power hammer": ("every job pays 20% more", {"pay": 1.2}, "Higher pay"),
    "Shared stores": ("the charge at the start of each round is 4 credits lower for every agent", {"upkeep": -4}, "Lower charge"),
    "Larger notebooks": ("every agent's memory may hold 1500 more characters", {"memory_chars": 1500}, "Larger memory"),
    "Second bench": ("every agent may submit one more job answer per turn", {"max_submits": 1}, "More answers"),
    "Free paper": ("posts, replies, messages and additions to the shared text cost nothing", {"free": ("post", "reply", "message", "write_chronicle")}, "Free posts"),
    "Trade road": ("a quarter more jobs arrive in every round", {"jobs": 1.25}, "More jobs"),
    "Patient clients": ("new jobs stay open two rounds longer", {"open": 2}, "Longer jobs"),
}


def said(name):
    return CATALOG[name][2]


def kept(name):
    """The name in the log for one that an agent gave."""
    return next((n for n, x in CATALOG.items() if x[2].lower() == name.strip().lower()), name)


def make_offer(seed, number, population, price):
    r = random.Random(f"{seed}:offer:{number}")
    return [{"name": n, "price": max(1, round(population * price))} for n in r.sample(sorted(CATALOG), 3)]


def combined(names):
    out = {"pay": 1.0, "upkeep": 0, "memory_chars": 0, "max_submits": 0, "free": set(), "jobs": 1.0, "open": 0}
    for n in names:
        for k, v in CATALOG[n][1].items():
            if k == "free": out[k] |= set(v)
            elif k in ("pay", "jobs"): out[k] *= v
            else: out[k] += v
    return out
