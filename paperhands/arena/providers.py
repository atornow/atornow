"""One conversation class per API style. Each keeps its own history in the
provider's native format, because reasoning state must be sent back unchanged.

step(results) -> Turn. No fallback models and no hidden substitutions: a refusal
or an outage counts against the model that caused it.
"""
import json, os
from dataclasses import dataclass


@dataclass
class Turn:
    calls: list          # [(id, name, args dict or None if unparseable)]
    text: str
    usage: dict          # input (uncached), cached, write, output
    stop: str
    model: str           # what the provider says it ran


CUT = "Error: your reply was cut off before this call was complete."


def _args(s):
    try:
        v = json.loads(s or "{}")
        return v if isinstance(v, dict) else None
    except ValueError:
        return None


class Anthropic:
    def __init__(self, m, system, specs, user, max_out):
        import anthropic
        self.c = anthropic.Anthropic(api_key=os.environ[m["key_env"]], base_url=m.get("base_url"), max_retries=4, timeout=600)
        self.kw = dict(model=m["model"], max_tokens=max_out, system=system, cache_control={"type": "ephemeral"},
                       output_config={"effort": m.get("effort", "medium")},
                       tools=[{"name": t["name"], "description": t["description"], "input_schema": t["schema"]} for t in specs])
        self.msgs = [{"role": "user", "content": user}]
        self.open = []       # tool calls cut off mid-write; they still need an answer

    def step(self, results=None):
        if results:
            self.msgs.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": i, "content": out, **({"is_error": True} if err else {})} for i, out, err in results]})
        r = self.c.messages.create(messages=self.msgs, **self.kw)
        self.msgs.append({"role": "assistant", "content": r.content})
        u = r.usage
        calls = [(b.id, b.name, b.input if isinstance(b.input, dict) else None) for b in r.content if b.type == "tool_use"]
        self.open = [] if r.stop_reason == "tool_use" else [c[0] for c in calls]
        return Turn(calls if r.stop_reason == "tool_use" else [], "".join(b.text for b in r.content if b.type == "text"),
                    {"input": u.input_tokens, "cached": u.cache_read_input_tokens or 0, "write": u.cache_creation_input_tokens or 0,
                     "output": u.output_tokens}, r.stop_reason, r.model)

    def nudge(self, text):
        self.msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": CUT, "is_error": True} for i in self.open]
                          + [{"type": "text", "text": text}]})


class _OpenAI:
    def client(self, m):
        import openai
        return openai.OpenAI(api_key=os.environ[m["key_env"]], base_url=m.get("base_url"), max_retries=4, timeout=600)


class Responses(_OpenAI):
    """OpenAI. Its current models only support tools through this API."""
    def __init__(self, m, system, specs, user, max_out):
        self.c = self.client(m)
        self.kw = dict(model=m["model"], instructions=system, max_output_tokens=max_out, store=False,
                       reasoning={"effort": m.get("effort", "medium")}, include=["reasoning.encrypted_content"],
                       tools=[{"type": "function", "name": t["name"], "description": t["description"], "parameters": t["schema"], "strict": False} for t in specs])
        self.items = [{"role": "user", "content": user}]

    def step(self, results=None):
        for i, out, _ in results or []:
            self.items.append({"type": "function_call_output", "call_id": i, "output": out})
        r = self.c.responses.create(input=self.items, **self.kw)
        self.items += [o.model_dump(exclude_none=True) for o in r.output]
        cached = r.usage.input_tokens_details.cached_tokens or 0
        calls = [(o.call_id, o.name, _args(o.arguments)) for o in r.output if o.type == "function_call"]
        self.open = [] if r.status == "completed" else [c[0] for c in calls]
        return Turn(calls if r.status == "completed" else [], r.output_text or "",
                    {"input": r.usage.input_tokens - cached, "cached": cached, "write": 0, "output": r.usage.output_tokens}, r.status, r.model)

    def nudge(self, text):
        self.items += [{"type": "function_call_output", "call_id": i, "output": CUT} for i in self.open]
        self.items.append({"role": "user", "content": text})


class Chat(_OpenAI):
    """Gemini, xAI, DeepSeek. Messages are echoed back with every extra field,
    which is where Gemini's thought signatures and DeepSeek's reasoning live."""
    def __init__(self, m, system, specs, user, max_out):
        self.c = self.client(m)
        self.kw = dict(model=m["model"], max_tokens=max_out,
                       tools=[{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["schema"]}} for t in specs])
        if m.get("effort"):
            self.kw["reasoning_effort"] = m["effort"]
        self.msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def step(self, results=None):
        for i, out, _ in results or []:
            self.msgs.append({"role": "tool", "tool_call_id": i, "content": out})
        r = self.c.chat.completions.create(messages=self.msgs, **self.kw)
        ch = r.choices[0]
        self.msgs.append(ch.message.model_dump(exclude_none=True))
        u = r.usage
        cached = (u.prompt_tokens_details and u.prompt_tokens_details.cached_tokens) or 0
        # total - prompt catches reasoning tokens that some providers leave out of completion_tokens.
        out = max(u.completion_tokens or 0, (u.total_tokens or 0) - (u.prompt_tokens or 0))
        calls = [(c.id, c.function.name, _args(c.function.arguments)) for c in ch.message.tool_calls or [] if c.type == "function"]
        self.open = [c[0] for c in calls] if ch.finish_reason == "length" else []
        return Turn(calls if ch.finish_reason != "length" else [], ch.message.content or "",
                    {"input": u.prompt_tokens - cached, "cached": cached, "write": 0, "output": out}, ch.finish_reason, r.model)

    def nudge(self, text):
        self.msgs += [{"role": "tool", "tool_call_id": i, "content": CUT} for i in self.open]
        self.msgs.append({"role": "user", "content": text})


APIS = {"anthropic": Anthropic, "openai-responses": Responses, "openai-chat": Chat}


def cost(price, u):
    return (u["input"] * price["input"] + u["cached"] * price["cached"] + u["write"] * price.get("write", price["input"])
            + u["output"] * price["output"]) / 1e6


def check(m):
    """For `doctor`: is the key accepted and does the model exist?"""
    if m["api"] == "anthropic":
        import anthropic
        c = anthropic.Anthropic(api_key=os.environ[m["key_env"]], base_url=m.get("base_url"))
    else:
        c = _OpenAI().client(m)
    ids = [x.id.removeprefix("models/") for x in c.models.list()]
    return m["model"] in ids, ids
