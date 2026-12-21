"""The only place that talks to a model provider (plan.md section 7.1)."""

import json
import logging
import time
from typing import Any

import litellm
from pydantic import BaseModel, ValidationError

from atlas import trace
from atlas.config.loader import get_config
from atlas.config.models import ModelsConfig, RoleSpec
from atlas.llm import cache, outbox
from atlas.llm.cost import cost_usd

log = logging.getLogger(__name__)

MAX_TRIES = 3
# Models under this prefix answer only from llm_cache, where prepared answers are stored.
OFFLINE_PREFIX = "session/"
WAITING = "Waiting for an answer"  # starts the error of an offline request not yet answered
RETRYABLE = (
    litellm.RateLimitError,
    litellm.InternalServerError,
    litellm.ServiceUnavailableError,
    litellm.APIConnectionError,
    litellm.Timeout,
)


class LLMOutputError(Exception):
    """The model did not return valid output, even after one repair request."""


class LLMUnavailable(Exception):
    """The provider failed: not reachable, a missing or wrong key, no quota.

    The message names the model and the kind of failure only; the provider's own text, which
    can quote request details, stays in the log and the trace.
    """

    run_id: str | None = None  # set by the caller that knows the run


class ToolCall(BaseModel):
    id: str
    name: str
    args: dict


class LLMResult(BaseModel):
    text: str | None
    data: dict | None = None
    tool_calls: list[ToolCall] = []
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    model: str
    cache_hit: bool = False


def _find_json(content: str) -> dict:
    """Parse a JSON object, allowing code fences or prose around it."""
    start = content.find("{")
    if start < 0:
        raise ValueError("no JSON object in the reply")
    obj, _ = json.JSONDecoder().raw_decode(content[start:])
    return obj


def _with_system(messages: list[dict], extra: str) -> list[dict]:
    if messages and messages[0]["role"] == "system":
        return [{**messages[0], "content": f"{messages[0]['content']}\n\n{extra}"}, *messages[1:]]
    return [{"role": "system", "content": extra}, *messages]


def _as_json_actions(messages: list[dict], tools: list[dict]) -> list[dict]:
    """Rewrite native tool messages as plain text, for models without tool calling."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "tool":
            out.append({"role": "user", "content": f"TOOL RESULT:\n{m['content']}"})
        elif m.get("tool_calls"):
            for call in m["tool_calls"]:
                fn = call["function"]
                action = {"tool": fn["name"], "args": json.loads(fn["arguments"] or "{}")}
                out.append({"role": "assistant", "content": json.dumps(action)})
        else:
            out.append(m)
    specs = "\n".join(json.dumps(t["function"]) for t in tools)
    return _with_system(
        out,
        "Reply with ONE JSON object and nothing else.\n"
        'To call a tool: {"tool": "<name>", "args": {...}}\n'
        'To give the final answer: {"final": "<answer>"}\n'
        f"Tools:\n{specs}",
    )


def _parse_action(content: str, names: set[str]) -> tuple[str | None, list[ToolCall]]:
    obj = _find_json(content)
    if "final" in obj:
        return str(obj["final"]), []
    if obj.get("tool") in names and isinstance(obj.get("args", {}), dict):
        call = ToolCall(id="call_0", name=obj["tool"], args=obj.get("args", {}))
        return None, [call]
    raise ValueError('expected {"tool": ..., "args": ...} with a listed tool, or {"final": ...}')


class Gateway:
    def __init__(self, models: ModelsConfig) -> None:
        self.models = models

    def complete(
        self,
        role: str,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        json_schema: type[BaseModel] | None = None,
        cache_key: str | None = None,
        integration_id: int | None = None,
    ) -> LLMResult:
        spec = self.models.roles[role]
        if cache_key and (hit := cache.get(spec.model, cache_key)):
            # A hit uses no tokens, so it adds nothing to the run's totals.
            result = LLMResult(**hit, model=spec.model, cache_hit=True)
            trace.llm_call(
                role=role,
                model=spec.model,
                prompt=messages,
                response=hit,
                cache_hit=True,
                integration_id=integration_id,
            )
            return result

        if spec.model.startswith(OFFLINE_PREFIX):
            if not cache_key:
                raise LLMUnavailable(f"{spec.model} answers only requests with a cache key.")
            saved = outbox.save(spec.model, role, cache_key, messages, json_schema)
            raise LLMUnavailable(
                f"{WAITING} from {spec.model}: request {saved.name.split('.')[0]} "
                "is in the outbox. Answer it, then run `atlas extract answers`."
            )

        kwargs: dict[str, Any] = {}
        kwargs.update(spec.options)
        json_actions = bool(tools) and spec.tool_mode == "json_actions"
        if json_actions:
            messages = _as_json_actions(messages, tools)
            kwargs["response_format"] = {"type": "json_object"}
        elif tools:
            kwargs["tools"] = tools
        if json_schema:
            if litellm.supports_response_schema(model=spec.model):
                kwargs["response_format"] = json_schema
            else:
                schema = json.dumps(json_schema.model_json_schema())
                messages = _with_system(
                    messages, f"Reply with ONE JSON object that matches this JSON schema:\n{schema}"
                )

        total = LLMResult(text=None, model=spec.model)
        for attempt in (1, 2):
            message = self._call(role, spec, messages, kwargs, total, integration_id)
            content = message.content
            try:
                if json_actions:
                    total.text, total.tool_calls = _parse_action(
                        content or "", {t["function"]["name"] for t in tools}
                    )
                else:
                    total.text = content
                    total.tool_calls = [
                        ToolCall(
                            id=c.id,
                            name=c.function.name,
                            args=json.loads(c.function.arguments or "{}"),
                        )
                        for c in message.tool_calls or []
                    ]
                    if json_schema and not total.tool_calls:
                        parsed = json_schema.model_validate(_find_json(content or ""))
                        total.data = parsed.model_dump(mode="json")
                break
            except (ValueError, ValidationError) as e:
                if attempt == 2:
                    raise LLMOutputError(f"{spec.model} ({role}): {e}") from e
                log.info("repairing invalid output from %s: %s", spec.model, e)
                messages = [
                    *messages,
                    {"role": "assistant", "content": content or "(no text)"},
                    {
                        "role": "user",
                        "content": f"That reply was not valid: {e}\nSend the corrected reply only.",
                    },
                ]

        if cache_key:
            stored = total.model_dump(mode="json", include={"text", "data", "tool_calls"})
            cache.put(spec.model, cache_key, stored)
        return total

    def _call(
        self,
        role: str,
        spec: RoleSpec,
        messages: list[dict],
        kwargs: dict[str, Any],
        total: LLMResult,
        integration_id: int | None,
    ) -> Any:
        """One provider request with retries; adds its usage to `total` and traces it."""
        started = time.perf_counter()
        if spec.temperature is not None:
            kwargs = {**kwargs, "temperature": spec.temperature}
        for attempt in range(1, MAX_TRIES + 1):
            try:
                response = litellm.completion(
                    model=spec.model,
                    messages=messages,
                    max_tokens=spec.max_tokens,
                    drop_params=True,
                    num_retries=0,
                    **kwargs,
                )
                break
            except Exception as e:
                if attempt == MAX_TRIES or not isinstance(e, RETRYABLE):
                    trace.llm_call(
                        role=role,
                        model=spec.model,
                        prompt=messages,
                        response={"error": f"{type(e).__name__}: {e}"},
                        latency_ms=int((time.perf_counter() - started) * 1000),
                        integration_id=integration_id,
                    )
                    log.warning("%s (%s) failed: %s: %s", spec.model, role, type(e).__name__, e)
                    raise LLMUnavailable(
                        f"The model {spec.model} for '{role}' is not available "
                        f"({type(e).__name__})."
                    ) from e
                time.sleep(2 ** (attempt - 1))

        message = response.choices[0].message
        used_in = response.usage.prompt_tokens
        used_out = response.usage.completion_tokens
        cost = cost_usd(self.models.prices, spec.model, used_in, used_out)
        latency = int((time.perf_counter() - started) * 1000)
        total.input_tokens += used_in
        total.output_tokens += used_out
        total.cost_usd += cost
        total.latency_ms += latency
        trace.llm_call(
            role=role,
            model=spec.model,
            prompt=messages,
            response=message.model_dump(mode="json"),
            input_tokens=used_in,
            output_tokens=used_out,
            cost_usd=cost,
            latency_ms=latency,
            integration_id=integration_id,
        )
        return message


def complete(role: str, messages: list[dict], **kwargs: Any) -> LLMResult:
    return Gateway(get_config().models).complete(role, messages, **kwargs)
