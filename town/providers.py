"""One small interface to every model. A provider takes (model, settings, system, prompt)
and returns a Response. It has no other power."""
import re
from dataclasses import dataclass, field


@dataclass
class Response:
    text: str = ""
    reasoning: str = ""
    reasoning_kind: str = "none"       # raw | summary | none; a summary is never called raw
    model: str = ""
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    raw: str = ""


THOUGHT = re.compile(r"\s*<(think|thinking|thought|reasoning)>(.*?)(?:</\1>|\Z)|(?!\s*[{\[`])(.*?)</(?:think|thinking)>(?=\s*(?:[\n{\[`]|\Z))", re.S)


def apart(text):
    """(answer, thinking). Many open models write their thinking into the answer, and a draft in there is not what they say. Some servers swallow
    the opening tag. Without an end, all of it is thinking. An answer that begins with the answer is left as it is."""
    out = []
    while m := THOUGHT.match(text):                     # some think more than once before they answer
        out.append((m[2] if m[1] else m[3]).strip()); text = text[m.end():].lstrip()
    return text, "\n".join(out)


class Down(Exception):
    """The provider failed. The agent sleeps this round."""


class LimitReached(Exception):
    """A plan limit, rate limit or spending cap. The town pauses and can resume."""


class Unavailable(Exception):
    """This one agent cannot be run now: its owner paused it, removed the key or hit a cap."""


class Provider:
    real_money = False
    needs_meta = False
    patient = False                    # wait and ask again instead of letting the agent sleep

    def complete(self, model, settings, system, prompt, meta=None) -> Response:
        raise NotImplementedError


def load(name, cfg):
    if name == "mock":
        from .mock import MockProvider
        return MockProvider(cfg)
    if name == "claude-plan":
        from .claude_plan import ClaudePlan
        return ClaudePlan(cfg)
    from . import remote
    return remote.PROVIDERS[name](cfg)
