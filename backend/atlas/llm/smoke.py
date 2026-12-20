"""Check that the configured models can return JSON and call a tool."""

from pydantic import BaseModel

from atlas import trace
from atlas.config.models import ModelsConfig
from atlas.llm.gateway import Gateway


class Capital(BaseModel):
    country: str
    capital: str


WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather in a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}


def smoke(
    models: ModelsConfig, model: str | None = None, tool_mode: str | None = None
) -> dict[str, str]:
    """Return a problem per failed check; empty means both passed."""
    if model:
        models = models.model_copy(deep=True)
        for spec in models.roles.values():
            spec.model = model
            spec.tool_mode = tool_mode or spec.tool_mode
    gateway = Gateway(models)
    problems: dict[str, str] = {}
    with trace.run("eval", {"smoke": model or "configured"}):
        try:
            question = [{"role": "user", "content": "What is the capital of France?"}]
            result = gateway.complete("extract", question, json_schema=Capital)
            if result.data["capital"].lower() != "paris":
                problems["json"] = f"unexpected answer {result.data}"
        except Exception as e:
            problems["json"] = f"{type(e).__name__}: {e}"
        try:
            question = [{"role": "user", "content": "Use the tool to get the weather in Paris."}]
            result = gateway.complete("agent", question, tools=[WEATHER_TOOL])
            if [c.name for c in result.tool_calls] != ["get_weather"]:
                problems["tools"] = f"no tool call; the model said {result.text!r}"
        except Exception as e:
            problems["tools"] = f"{type(e).__name__}: {e}"
    return problems
