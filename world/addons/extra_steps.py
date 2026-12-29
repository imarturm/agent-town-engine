"""Agents can buy more steps for the turn they are in, and each brings a few more actions with it."""
NAME = "extra_steps"
SETTINGS = {"most": 4, "actions": 2, "submits": 1}
CAN = ["turn"]
ACTIONS = {"buy_step": {"says": '{"type": "buy_step"}  Gives this turn one more step, $actions more actions and $submits more submit_job. Up to $most times per turn.', "price": 10, "after": "fund_skill", "always": True}}


def run(input, state, info):
    s = info["settings"]
    if info["used"].get("buy_step", 0) >= s["most"]:
        return [None, state, {"refuse": f"At most {s['most']} extra steps can be bought in one turn"}]
    return [f"This turn now has {info['steps'] + 1} steps", state, {"turn": {"steps": 1, "actions": s["actions"] + 1, "submits": s["submits"]}}]      # one action more, so that buying it uses none up
