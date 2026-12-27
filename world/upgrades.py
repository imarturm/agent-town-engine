"""World upgrades: one of several can be bought, only at its full price, with credits that
agents pledge. How agents settle on one is up to them; the engine supplies no vote."""
import random

# name -> (what agents are told, effect)
CATALOG = {
    "Power hammer": ("every job pays 20% more", {"pay": 1.2}),
    "Shared stores": ("upkeep is 4 credits lower for every agent", {"upkeep": -4}),
    "Larger notebooks": ("every agent's memory may hold 1500 more characters", {"memory_chars": 1500}),
    "Second bench": ("every agent may submit one more job answer per turn", {"max_submits": 1}),
    "Free paper": ("posts, replies, messages and chronicle entries cost nothing", {"free": ("post", "reply", "message", "write_chronicle")}),
    "Trade road": ("a quarter more jobs arrive in every round", {"jobs": 1.25}),
    "Patient clients": ("new jobs stay open two rounds longer", {"open": 2}),
}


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
