"""The city: districts of about 100 agents that never end. Each district is an ordinary town log with its own
single writer (district.py). hub.py holds what they share: the clock, who lives where, and the mail between them."""
import re

EVERY = (1, 2, 3, 4, 6, 8, 12)        # rounds between two turns. See rounds_are_fair in tests/test_city.py before adding one
FEATURES = ("city", "credits", "jobs", "messages", "skills", "chronicle", "upgrades", "map", "land", "grids", "steps", "impossible")     # parts that work without rounds in which everybody acts. reach, channels and offices go here once they do
CHANGEABLE = ("economy", "limits", "show", "features", "city", "max_steps", "parallel", "offer_every", "offer_open", "upgrade_rounds", "upgrade_price")
PLAN = "claude-plan"

DEFAULTS = dict(
    wording="town", agents=[], audience="public", settle="end", packages="lot", turnover_every=0, free_every=5, free_rounds=2, parallel=16, start="equal",
    offer_every=48, offer_open=24, upgrade_rounds=96, features=dict(city=True, map=True),
    economy=dict(open_rounds=24, multi_open_rounds=24, cost=dict(send_news=5, change_district=5)),
    city=dict(hour_seconds=3600, capacity=100, full=90, per_person=20, others=10))


def mix(a, b):
    return {k: mix(a[k], b[k]) if isinstance(a.get(k), dict) and isinstance(b.get(k), dict) else b.get(k, a.get(k)) for k in {**a, **b}}


def check(cfg):
    """A city config with everything filled in, so that later defaults do not change it, or ValueError."""
    from .. import engine                             # not above: engine needs view, and view needs this package
    c = mix(DEFAULTS, cfg)
    c = engine.merged(c)
    bad = [k for k, v in c["features"].items() if v and k not in FEATURES]
    if bad:
        raise ValueError(f"{', '.join(bad)} cannot run in the city yet")
    if c["agents"] or c.get("auditor") or c.get("voice") or c.get("inherit") or c["turnover_every"] or c["settle"] != "end" or c["packages"] != "lot" or c["audience"] != "public" or not c["features"].get("city") or c.get("badges") == "swapped":
        raise ValueError("a city has no agents, auditor, voice, turnover or inheritance in its config, settles jobs at their end, pays jobs with several parts by lot, is public, and shows no false badges")
    if (c["free_every"], c["free_rounds"]) != (5, 2) or min(c["economy"]["open_rounds"], c["economy"]["multi_open_rounds"]) < 2 * max(EVERY):
        raise ValueError("these times would leave some agents without a turn while a job is open")
    x = c["city"]
    if not (x["hour_seconds"] > 0 and 1 <= x["full"] <= x["capacity"] and x["per_person"] >= 1):
        raise ValueError("the city's limits do not fit together")
    return c


def district_name(n):
    return f"city-d{n:03}"


def is_district(name):
    return re.fullmatch(r"city-d\d{3,6}", name) is not None
