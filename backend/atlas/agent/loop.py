"""Answer a question with the tools, then keep only what they support (plan.md section 7.4)."""

import json
import logging
import re

from pydantic import BaseModel

from atlas import trace
from atlas.agent import citations, guard, prompts, sessions
from atlas.agent.citations import Backing, Citation
from atlas.agent.tools import TOOL_SCHEMAS, Names, index_size, run_tool
from atlas.config.loader import get_config
from atlas.llm import gateway
from atlas.llm.gateway import LLMOutputError, LLMUnavailable, ToolCall
from atlas.settings import get_settings
from atlas.store.db import agent_engine

log = logging.getLogger(__name__)

DETAILS = re.compile(
    r"\b(endpoints?|apis?|api calls?|fields?|mappings?|permissions?|scopes?|paginat\w+|auth\w*)\b",
    re.IGNORECASE,
)
MAPPING = re.compile(r"\b(maps?|mapped|mappings?|fields?|normali[sz]\w*)\b", re.IGNORECASE)


class AskResult(BaseModel):
    answer: str
    citations: list[Citation]
    run_id: str
    usage: trace.RunUsage


def _called(call: ToolCall) -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.args)},
            }
        ],
    }


def _gather(
    role: str,
    messages: list[dict],
    backing: Backing,
    names: str,
    mapping: bool = False,
    on_subject: bool = False,
) -> str:
    """Let the model call tools until it answers. Returns its draft answer.

    `mapping`: the question asks how a named product's fields are mapped.
    `on_subject`: the rules are sure of the subject, so a first refusal is questioned once.
    """
    limits = get_config().models.limits
    done: set[str] = set()
    nudged = False
    for _ in range(limits.agent_max_tool_calls):
        reply = gateway.complete(role, messages, tools=TOOL_SCHEMAS)
        if not reply.tool_calls and guard.is_out_of_scope(reply.text or ""):
            if not on_subject:
                return guard.OUT_OF_SCOPE
            on_subject = False
            # Small models go on refusing while the rule about it is in sight.
            system = messages[0]["content"].replace(prompts.SCOPE, "")
            messages[0] = {"role": "system", "content": system}
            messages.append({"role": "user", "content": prompts.ON_SUBJECT})
            continue
        if not reply.tool_calls:
            last = next((r for r in reversed(backing.results) if not r.error), None)
            listed = last and last.tool == "find_integrations" and 0 < len(last.rows) <= 10
            compare = mapping and not any(r.tool == "compare_mappings" for r in backing.results)
            if nudged or (
                last and not compare and not (listed and DETAILS.search(backing.question))
            ):
                return reply.text or ""
            nudged = True
            if compare:
                hint = prompts.COMPARE
            elif listed:
                hint = prompts.OPEN_ROWS
            else:
                hint = prompts.FIX_CALL if backing.results else prompts.USE_A_TOOL
            messages += [
                # Not the draft itself: the model would go on to repeat what it made up.
                {"role": "assistant", "content": "(answer withheld: not enough facts yet)"},
                {"role": "user", "content": hint},
            ]
            continue
        repeated = True
        for n, call in enumerate(reply.tool_calls):
            # Some providers reuse ids between turns.
            call = call.model_copy(update={"id": f"call_{len(messages)}_{n}"})
            key = json.dumps([call.name, call.args], sort_keys=True)
            filters = {k: v for k, v in call.args.items() if v and k != "group_by"}
            if key in done:
                content = prompts.ALREADY_CALLED
            elif call.name == "get_integration" and not backing.has_integration(call.args):
                repeated = False
                content = prompts.UNSEEN_ID
            elif names and call.name == "find_integrations" and not filters:
                repeated = False
                done.add(key)
                content = prompts.NO_FILTER.format(names=names)
            else:
                repeated = False
                done.add(key)
                result = run_tool(call.name, call.args)
                content = result.for_model(limits.tool_max_chars)
                backing.results.append(result)
                backing.texts.append(content)
            messages += [
                _called(call),
                {"role": "tool", "tool_call_id": call.id, "content": content},
            ]
        if repeated:
            break
    messages.append({"role": "user", "content": prompts.LAST_STEP})
    return gateway.complete(role, messages).text or ""


def ask(question: str, session_id: str | None = None) -> AskResult:
    """Answer one question. With `session_id`, the last turns of that session give context.

    Raises LLMUnavailable, with the run id, when the model provider fails.
    """
    cfg = get_config()
    role = get_settings().agent_role
    turns = sessions.history(session_id)
    request = {"question": question, "role": role, "session_id": session_id}
    with trace.run("ask", request) as run:
        with agent_engine().connect() as c:
            sizes = index_size(c)
            known = Names(c, cfg)
            mentioned = sessions.names_for(question, known.mentioned(question), turns)
        verdict = guard.classify(
            question, known.mentioned(question), cfg.taxonomy, cfg.glossary, bool(turns)
        )
        if verdict.kind != "on_topic":
            # Answered by rules: no model call, no tools and nothing remembered for follow-ups.
            run.counts = {"tools": 0, "citations": 0, "guard": verdict.kind}
            answer = (
                prompts.definition(verdict.term, cfg.glossary[verdict.term].definition)
                if verdict.term
                else prompts.OFF_TOPIC
            )
            return AskResult(answer=answer, citations=[], run_id=run.id, usage=run.usage())
        names = "; ".join(f"{kind}: {', '.join(v)}" for kind, v in mentioned.items())
        asks_fields = MAPPING.search(question) or "source_field" in mentioned
        mapping = bool(asks_fields and mentioned.get("product"))
        system = prompts.system_prompt(sizes, known.platforms, cfg.taxonomy, cfg.views)
        messages = [{"role": "system", "content": system}]
        for t in turns:
            messages += [
                {"role": "user", "content": t.question},
                {"role": "assistant", "content": t.answer},
            ]
        messages.append(
            {
                "role": "user",
                "content": prompts.NAMED.format(question=question, names=names)
                if names
                else question,
            }
        )
        backing = Backing(question=question)
        try:
            on_subject = guard.is_on_subject(question, mentioned)
            draft = _gather(role, messages, backing, names, mapping, on_subject)
            if guard.is_out_of_scope(draft):
                run.counts = {"tools": len(backing.results), "citations": 0, "guard": "model"}
                return AskResult(
                    answer=prompts.OFF_TOPIC, citations=[], run_id=run.id, usage=run.usage()
                )
            answer, problems = citations.check(draft, backing)
            if problems:
                log.info("asking for one repair: %s", "; ".join(problems))
                messages += [
                    {"role": "assistant", "content": draft},
                    {
                        "role": "user",
                        "content": prompts.REPAIR.format(problems="\n".join(problems)),
                    },
                ]
                answer = gateway.complete(role, messages).text or ""
                answer = citations.drop_unsupported(answer, backing)
        except LLMOutputError as e:
            log.warning("the model gave no usable answer: %s", e)
            answer = ""
        except LLMUnavailable as e:
            e.run_id = run.id
            raise

        source_platform = {p.id: p.platform for p in cfg.profiles.values()}
        if not citations.MARKER.search(answer):
            empty = [r for r in backing.results if not r.total and r.note and not r.error]
            searched = list(dict.fromkeys(f"{r.note} [{r.query_id}]" for r in empty))
            answer = prompts.not_covered(question, sizes, searched)
        else:
            answer = "\n\n".join([answer, *citations.caveats(answer, backing)])
        with agent_engine().connect() as c:
            answer, sources = citations.number(c, answer, backing, run.id, source_platform)
        run.counts = {"tools": len(backing.results), "citations": len(sources)}
        sessions.remember(session_id, question, answer, mentioned)
        return AskResult(answer=answer, citations=sources, run_id=run.id, usage=run.usage())
