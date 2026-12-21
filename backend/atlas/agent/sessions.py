"""Conversations, kept in memory: the last questions and answers of each session (plan.md §7.4).

Earlier answers give the model context only. Their facts are not evidence for a new answer, which
must cite this run's tool results like any other.
"""

import re
import threading
from collections import OrderedDict

from pydantic import BaseModel

MAX_TURNS = 4  # per session
MAX_SESSIONS = 500  # the least recently used one is forgotten first
MAX_ANSWER_CHARS = 1500  # of an earlier answer, as the model sees it again

# Words that point back to an earlier question: "which of them", "what about X", "and on Y".
FOLLOW_UP = re.compile(
    r"\b(it|its|they|them|their|those|these|that one|same|what about|how about|and on|also)\b",
    re.IGNORECASE,
)


class Turn(BaseModel):
    question: str
    answer: str  # without citation markers or caveats
    names: dict[str, list[str]]  # products, platforms, fields… it was about


_sessions: OrderedDict[str, list[Turn]] = OrderedDict()
_lock = threading.Lock()


def history(session_id: str | None) -> list[Turn]:
    if not session_id:
        return []
    with _lock:
        turns = _sessions.get(session_id, [])
        if turns:
            _sessions.move_to_end(session_id)
        return list(turns)


def remember(session_id: str | None, question: str, answer: str, names: dict) -> None:
    if not session_id:
        return
    plain = re.sub(r"\s*\[\d+\]", "", answer).strip()[:MAX_ANSWER_CHARS]
    with _lock:
        turns = _sessions.setdefault(session_id, [])
        turns.append(Turn(question=question, answer=plain, names=names))
        del turns[:-MAX_TURNS]
        _sessions.move_to_end(session_id)
        while len(_sessions) > MAX_SESSIONS:
            _sessions.popitem(last=False)


def names_for(question: str, named: dict[str, list[str]], turns: list[Turn]) -> dict:
    """The names a question is about. A follow-up keeps those of the question before it."""
    if not turns or (named and not FOLLOW_UP.search(question)):
        return named
    return {**turns[-1].names, **named}


def forget(session_id: str | None = None) -> None:
    """Forget one session, or all of them."""
    with _lock:
        if session_id is None:
            _sessions.clear()
        else:
            _sessions.pop(session_id, None)
