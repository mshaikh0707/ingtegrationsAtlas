import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, getJson, postJson } from "../api/client";
import type { AskResponse, Stats } from "../api/types";
import { AnswerMarkdown } from "../components/AnswerMarkdown";
import { CitationList } from "../components/CitationList";
import { Surveying } from "../components/Surveying";
import { count, dollars, listed, seconds } from "../format";

const EXAMPLES = [
  "How many integrations exist for Okta?",
  "Which platforms can isolate a host with CrowdStrike?",
  "Which focus products have SIEM coverage but no SOAR coverage?",
  "How does Splunk map Okta's actor.id compared with Sentinel?",
  "Which integrations can block an IP address on Splunk SOAR?",
  "What API endpoints does the Elastic SentinelOne integration call?",
];

type Turn = { question: string; answer?: AskResponse; error?: { message: string; runId: string | null } };

const SESSION_KEY = "atlas.session";
const TURNS_KEY = "atlas.turns";
const MAX_QUESTION = 1000;

function newSession(): string {
  const id = crypto.randomUUID();
  localStorage.setItem(SESSION_KEY, id);
  return id;
}

function savedTurns(): Turn[] {
  try {
    const turns = JSON.parse(sessionStorage.getItem(TURNS_KEY) ?? "[]") as Turn[];
    // A question still open when the page was left has no answer to wait for.
    const interrupted = { message: "This question was interrupted. Ask it again.", runId: null };
    return turns.map((t) => (t.answer || t.error ? t : { ...t, error: interrupted }));
  } catch {
    return [];
  }
}

function IndexSummary() {
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("/stats") });
  if (!stats.data) return null;
  const s = stats.data;
  const indexed = s.platforms.filter((p) => s.by_platform[p]);
  const missing = s.platforms.filter((p) => !s.by_platform[p]);
  return (
    <p className="max-w-[62ch] text-muted">
      The index holds {count(s.integrations)} integrations for {count(s.products)} products on{" "}
      {listed(indexed)}.{" "}
      {missing.length > 0 && `${listed(missing)} ${missing.length === 1 ? "is" : "are"} not indexed yet. `}
      Every answer cites the files it came from.
    </p>
  );
}

function Pending({ since }: { since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="flex items-center gap-3 text-muted" role="status">
      <Surveying />
      Searching the index… {Math.floor((now - since) / 1000)} s
    </div>
  );
}

export function Chat() {
  const [turns, setTurns] = useState<Turn[]>(savedTurns);
  const [question, setQuestion] = useState("");
  const [started, setStarted] = useState(0);
  const session = useRef(localStorage.getItem(SESSION_KEY) ?? newSession());
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    sessionStorage.setItem(TURNS_KEY, JSON.stringify(turns));
    end.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  const ask = useMutation({
    mutationFn: (q: string) => postJson<AskResponse>("/ask", { question: q, session_id: session.current }),
    onSuccess: (answer) => setTurns((t) => [...t.slice(0, -1), { ...t[t.length - 1], answer }]),
    onError: (e) => {
      const error = { message: e.message, runId: e instanceof ApiError ? e.runId : null };
      setTurns((t) => [...t.slice(0, -1), { ...t[t.length - 1], error }]);
    },
  });

  function submit(q: string) {
    const text = q.trim();
    if (!text || ask.isPending) return;
    setTurns((t) => [...t, { question: text }]);
    setQuestion("");
    setStarted(Date.now());
    ask.mutate(text);
  }

  // A link such as /?q=... asks its question once, then the address is cleared.
  const [params, setParams] = useSearchParams();
  const linked = useRef(false);
  useEffect(() => {
    const q = params.get("q");
    if (!q || linked.current) return;
    linked.current = true;
    setParams({}, { replace: true });
    submit(q.slice(0, MAX_QUESTION));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    submit(question);
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit(question);
    }
  }

  function restart() {
    session.current = newSession();
    setTurns([]);
  }

  return (
    <div className="mx-auto flex min-h-[calc(100vh-3.5rem)] max-w-3xl flex-col px-4 sm:px-6">
      <div className="flex-1 py-8">
        {turns.length === 0 ? (
          <section className="space-y-6">
            <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
              Which integrations exist, and where does each fact come from?
            </h1>
            <IndexSummary />
            <div>
              <h2 className="text-sm text-muted">Try a question</h2>
              <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                {EXAMPLES.map((q) => (
                  <li key={q}>
                    <button
                      type="button"
                      onClick={() => submit(q)}
                      className="w-full rounded-md border border-rule bg-sheet px-3 py-2 text-left hover:border-contour"
                    >
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        ) : (
          <ol className="space-y-8">
            {turns.map((turn, i) => (
              <li key={i} className="space-y-3">
                <p className="text-lg font-semibold">{turn.question}</p>
                {turn.answer ? (
                  <article className="rounded-md border border-rule bg-sheet p-4 sm:p-5">
                    <AnswerMarkdown text={turn.answer.answer} citations={turn.answer.citations} />
                    <CitationList citations={turn.answer.citations} />
                    <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
                      <Link to={`/runs/${turn.answer.run_id}`} className="text-contour">
                        Why this answer
                      </Link>
                      <span>
                        {seconds(turn.answer.usage.latency_ms)},{" "}
                        {count(turn.answer.usage.input_tokens + turn.answer.usage.output_tokens)} tokens,{" "}
                        {dollars(turn.answer.usage.cost_usd)}
                      </span>
                    </p>
                  </article>
                ) : turn.error ? (
                  <div className="rounded-md border border-gap bg-sheet p-4" role="alert">
                    <p>{turn.error.message}</p>
                    {turn.error.runId && (
                      <Link to={`/runs/${turn.error.runId}`} className="mt-2 inline-block text-sm text-contour">
                        See what happened in this run
                      </Link>
                    )}
                  </div>
                ) : (
                  <Pending since={started} />
                )}
              </li>
            ))}
          </ol>
        )}
        <div ref={end} />
      </div>

      <form onSubmit={onSubmit} className="sticky bottom-0 border-t border-rule bg-paper pt-3 pb-4">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <div className="flex items-end gap-2">
          <textarea
            id="question"
            rows={2}
            maxLength={MAX_QUESTION}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKey}
            placeholder={turns.length ? "Ask a follow-up, like “Which of them are on Elastic?”" : "Ask about a product, platform, action or field"}
            className="min-h-12 flex-1 resize-y rounded-md border border-rule bg-sheet px-3 py-2 focus:border-contour focus:outline-none"
          />
          <button
            type="submit"
            disabled={ask.isPending || !question.trim()}
            className="rounded-md bg-ink px-4 py-2 font-semibold text-sheet disabled:opacity-40"
          >
            Ask
          </button>
        </div>
        <div className="mt-1 flex justify-between text-xs text-muted">
          <span>Enter sends, Shift+Enter adds a line. Follow-ups remember this conversation.</span>
          {turns.length > 0 && (
            <button type="button" onClick={restart} disabled={ask.isPending} className="underline disabled:opacity-40">
              Start a new conversation
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
