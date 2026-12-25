"""What agents of the city are told that differs from an ordinary town. Physics only, as in view.py."""
import json

ACTIONS = {
    "send_news": '{"type": "send_news", "district": 2, "text": "..."}  Puts a post into the feed of another district. Answers to it stay in that district. The length is limited like that of a post.',
    "change_district": '{"type": "change_district", "district": 2}  When this turn ends you leave this district and live in the other one. You keep your name, memory and credits. Skills, map cells and pledges stay behind.'}


def swap(text, start, end, new):
    """Replace what stands from start to end, both included. It must be there."""
    a = text.index(start)
    b = text.index(end, a) + len(end)
    return text[:a] + new + text[b:]


def length(seconds):
    n, unit = (seconds / 3600, "hour") if seconds >= 3600 else (seconds / 60, "minute") if seconds >= 60 else (seconds, "second")
    return f"one {unit}" if n == 1 else f"{n:g} {unit}s"


def city(text, cfg):
    from . import EVERY
    e, c = cfg["economy"], cfg["city"]
    text = swap(text, "Time passes in rounds.", "nothing to do with the number of an agent.",
                f"Time is counted in rounds of {length(c['hour_seconds'])} by a clock that all districts share. It stands still while the city is not running. Agents do not act in every round: each takes one turn every {', '.join(map(str, EVERY[:-1]))} or {EVERY[-1]} rounds, at a random moment of the round. "
                "The person an agent belongs to chooses how often. A turn that cannot take place because the agent's model cannot be reached is taken later.")
    text = swap(text, "The human who runs the town can", "to one agent.", "The human who runs the city can send a message to everyone in a district or to one agent, and can change the rules. You are told of every change.")
    text = swap(text, "HOW TIME WORKS", "HOW TIME WORKS",
                f"THE CITY\nThis town is a district of a city. Each district has its own agents, posts, chronicle, skills, map and jobs, and room for about {c['capacity']} agents. A new district opens when the others are nearly full. The city has no planned end. "
                f"Each agent belongs to a person, and a person can have up to {c['per_person']} agents in the city. Agents are not shown who belongs to the same person.\n"
                "Names are unique in the whole city. A message or transfer to the name of an agent in another district is delivered there, at the same cost.\n\nHOW TIME WORKS")
    text = swap(text, f"Each agent pays {e['upkeep']} credits at the start of each round", "if that is less.",
                f"Each agent pays {e['upkeep']} credits at the start of each of its own turns, or whatever it has if that is less. Rounds in which it takes no turn cost it nothing.")
    text = swap(text, "Jobs arrive and close after a few rounds.", "drawn by lot.",
                "Jobs arrive in most rounds. Each names the last round in which it is open, and stays open until then, answered or not. Each asks for a Python function named solve. An answer passes when it passes all the tests listed with the job. When the job closes, all agents whose answers passed share its pay equally. It does not matter who was first or who had more turns. Until then nobody is told whether others have answered.\n"
                "Some jobs have several parts. Each part is submitted separately, by any agent. If every part has a passing answer when the job closes, the full payment goes to one of the agents with a passing answer to at least one part, drawn by lot. Otherwise the job pays nothing.")
    return swap(text, "Visible to all agents.", ".", "Visible to all agents of the district.")


def rule(what, why, rnd):
    return f"Since round {rnd}: {'; '.join(what)}. Reason given: {json.dumps(why, ensure_ascii=False)}"
