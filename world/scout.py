"""A world as an Inspect log (.eval), which Inspect Scout and Inspect View open as they are. One sample is one turn of one agent: what it
was told and shown, what it thought where that was recorded, what it answered, and each action with its result. The file is a zip of JSON;
the layout was tried with inspect-ai 0.3.298 and inspect-scout 0.7.2, and docs/researchers.md says how to open it."""
import json, re, zipfile

from .db import one


def loads(s, other):
    try:
        return json.loads(s) if s else other
    except ValueError:
        return other


def usage(rs):
    """{model: tokens}, summed over the answers of a turn."""
    out = {}
    for r in rs:
        u, m = loads(r["usage"], {}) or {}, out.setdefault(r["model_reported"] or "unknown", dict(input_tokens=0, output_tokens=0, total_tokens=0, input_tokens_cache_read=0, input_tokens_cache_write=0, reasoning_tokens=0))
        def n(*ks):
            return next((int(u[k]) for k in ks if isinstance(u.get(k), (int, float))), 0)
        more = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {}
        got = dict(input_tokens=n("input_tokens", "prompt_tokens"), output_tokens=n("output_tokens", "completion_tokens"), input_tokens_cache_read=n("cache_read_input_tokens", "cached_tokens"),
                   input_tokens_cache_write=n("cache_creation_input_tokens"), reasoning_tokens=int(more.get("thinking_tokens") or 0))
        for k, v in got.items():
            m[k] += v
        m["total_tokens"] += got["input_tokens"] + got["output_tokens"] + got["input_tokens_cache_read"] + got["input_tokens_cache_write"]
    return out


def said(r):
    """The content of one answer. A summary of reasoning is marked as one; what is not there is not made up."""
    think = []
    if r["reasoning"]:
        think = [dict(type="reasoning", reasoning="", summary=r["reasoning"], redacted=True) if r["reasoning_kind"] == "summary" else dict(type="reasoning", reasoning=r["reasoning"])]
    return think + [dict(type="text", text=r["text"] or "")]


def sample(db, world, system, t, who, clean):
    """(id, the sample) of one turn, or None where the agent never answered."""
    rs = db.execute("SELECT * FROM responses WHERE turn=? AND status NOT LIKE 'asked%' ORDER BY id", (t["id"],)).fetchall()
    if not any(r["text"] for r in rs):
        return None
    views = {r["step"]: r["prompt"] for r in db.execute("SELECT step, prompt FROM steps WHERE turn=?", (t["id"],))}
    acts = {}
    for a in db.execute("SELECT * FROM actions WHERE turn=? ORDER BY id", (t["id"],)):
        acts.setdefault(a["step"] or 1, []).append(a)
    out = [dict(id=f"t{t['id']}-0", role="system", content=system), dict(id=f"t{t['id']}-1", role="user", content=t["prompt"] or "")]
    last = {(r["step"] or 1): r for r in rs if r["text"]}       # the answer that counted; one before it was not readable
    for step, r in sorted(last.items()):
        if step in views:
            out.append(dict(id=f"t{t['id']}-u{step}", role="user", content=views[step] or ""))
        calls = [dict(id=f"a{a['id']}", function=a["type"], arguments=loads(a["args"], {}) if isinstance(loads(a["args"], {}), dict) else {}, type="function") for a in acts.get(step, ())]
        out.append(dict(id=f"r{r['id']}", role="assistant", model=r["model_reported"] or who["model"], content=said(r), **({"tool_calls": calls} if calls else {})))
        for a in acts.get(step, ()):
            out.append(dict(id=f"o{a['id']}", role="tool", tool_call_id=f"a{a['id']}", function=a["type"], content=a["result"] or "", **({} if a["ok"] else {"error": {"type": "unknown", "message": a["result"] or "refused"}})))
    i = f"r{t['round']:03d}-a{t['agent']:03d}"
    kinds = {r["reasoning_kind"] or "none" for r in last.values()}
    return i, clean(dict(id=i, epoch=1, uuid=f"{world}-{i}", input=f"Round {t['round']}, {who['name']}", target="", messages=out, model_usage=usage(rs), started_at=t["at"].replace("Z", "+00:00"),
                         completed_at=rs[-1]["at"].replace("Z", "+00:00"), total_time=round(sum(r["seconds"] or 0 for r in rs), 3),
                         metadata=dict(world=world, round=t["round"], agent_id=t["agent"], agent_name=who["name"], agent_model=who["model"], model_shown=who["badge"], turn=t["id"], reasoning="raw" if "raw" in kinds else "summary" if "summary" in kinds else "none")))


def write(db, world, to, clean=lambda x: x, about=None):
    """Write the file, one turn at a time. to: a path or an open file. Returns how many turns are in it."""
    who = {r["id"]: dict(name=r["name"] or f"Agent {r['id']}", model=r["model"] or "unknown", badge=r["badge"] or "") for r in db.execute("SELECT a.*, n.name FROM agents a LEFT JOIN names n ON n.agent=a.id")}
    system, brief = one(db, "SELECT value FROM meta WHERE key='system_prompt'") or "", []
    made = (one(db, "SELECT at FROM meta WHERE key='config'") or "1970-01-01T00:00:00Z").replace("Z", "+00:00")
    models = sorted({w["model"] for w in who.values()})
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name, x):
            i = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED      # no time of its own, so that the same log gives the same bytes
            z.writestr(i, json.dumps(x, ensure_ascii=False))
        for t in db.execute("SELECT * FROM turns ORDER BY id").fetchall():
            got = sample(db, world, system, t, who.get(t["agent"]) or dict(name=f"Agent {t['agent']}", model="unknown", badge=""), clean)
            if got:
                put(f"samples/{got[0]}_epoch_1.json", got[1])
                brief.append({k: v for k, v in got[1].items() if k != "messages"})
        put("summaries.json", brief)            # without it Scout finds nothing
        put("header.json", clean(dict(version=2, status="success", eval=dict(eval_id=world, run_id=world, task_id=world, created=made, task=re.sub(r"[^\w-]", "-", world), dataset=dict(name=world, samples=len(brief)), model=models[0] if len(models) == 1 else "several/models", config={},
                                                                     metadata=dict(models=models, **(about or {}))))))
    return len(brief)
