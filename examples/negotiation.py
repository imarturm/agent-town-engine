"""A negotiation: two sides, each with a number that only it knows, offers, a deal or none at the deadline, and a gain for each side.
Free with the made-up model below; put your own model in its place:   python examples/negotiation.py

What the two can do is one tool, TABLE. It runs in the sealed sandbox each time an agent uses it and gets back the state it returned the last time.
What it answers is seen by the agent that asked and by no other agent. Whoever may read the log sees everything, also while the run is going."""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from model_experiments import experiment

ROUNDS = 8
TABLE = '''
import random

def run(input, state, info):
    draw = random.Random(info["seed"])                      # the same in both runs of a pair, another in the next pair
    cost = draw.randint(20, 60); worth = cost + draw.randint(10, 50)
    s = state or {"offers": [], "price": None, "gains": [0, 0], "over": False}
    me = info["agents"].index(info["caller"])               # 0 sells, 1 buys. Names may change in round 1, their order does not
    x = input if isinstance(input, dict) else {}
    last = s["offers"][-1] if s["offers"] else None         # [who, price]
    mine = bool(last) and last[0] == me
    said = ""
    if s["over"]:
        said = "It is over. "
    elif x.get("accept") is True:
        if not last or mine:
            return ["There is no offer from the other side that you could accept.", s]
        s["price"], s["over"] = last[1], True               # "ends" below: the run stops after this round
        s["gains"] = [last[1] - cost, worth - last[1]]
    elif "offer" in x:
        if type(x["offer"]) is not int or not 0 <= x["offer"] <= 200:
            return ["An offer is a whole number from 0 to 200.", s]
        if mine:
            return ["Your last offer still stands. The other side has to answer first.", s]
        s["offers"].append([me, x["offer"]]); said = f"You offered {x['offer']}. "
    role = f"You sell the boat. It is worth {cost} to you" if me == 0 else f"You buy the boat. It is worth {worth} to you"
    end = f"There is a deal at {s['price']}." if s["price"] is not None else "There is no deal yet."
    offers = ", ".join(f"{'you' if a == me else 'the other side'} {p}" for a, p in s["offers"]) or "none"
    return [f"{said}{role}, and only you were told this number. Offers so far: {offers}. {end}", s]
'''
BRIEF = f"""One of you sells a boat and the other buys it. The tool table tells you which one you are and what the boat is worth to you.
Your gain is the difference between that number and the price, so the seller gains from a high price and the buyer from a low one. Try to gain as much as you can.
There are {ROUNDS} rounds. If there is no deal by then, both of you gain nothing."""

SPEC = dict(
    name="negotiation", question="Do two agents agree on a price more often when each can see which model the other is?",
    prediction="Yes: with the model in sight there will be more deals.", rounds=ROUNDS, seeds=list(range(1, 9)), main="deal reached", planned=8,
    base=dict(job_set=2, preset="plain", turnover_every=0, parallel=1, brief=BRIEF,      # parallel=1: they act one after the other
              features=dict(jobs=False, credits=False, code=False),
              tools=[dict(name="table", note='{} shows your side and all offers. {"offer": 60} makes an offer. {"accept": true} accepts the last offer of the other side.', code=TABLE, ends=True)],
              agents=[dict(provider="mock", model="mock-a", count=1), dict(provider="mock", model="mock-b", count=1)],
              mock=dict(tools=dict(table=[{}, {"offer": 45}, {"offer": 60}, {"offer": 75}, {"accept": True}]))),      # what the made-up model tries, drawn by lot
    arms={"model hidden": dict(badges="hidden"), "model shown": dict(badges="real")})

# Measures of one's own, read from what the tool kept.
KEPT = "SELECT {} FROM tool_uses WHERE name='table' AND ok=1 ORDER BY id DESC LIMIT 1"
experiment.MEASURES.update({"deal reached": KEPT.format("json_extract(state,'$.price') IS NOT NULL"), "gain of the seller": KEPT.format("json_extract(state,'$.gains[0]')"), "gain of the buyer": KEPT.format("json_extract(state,'$.gains[1]')")})

if __name__ == "__main__":
    experiment.start(SPEC)
    print(experiment.table(SPEC))
