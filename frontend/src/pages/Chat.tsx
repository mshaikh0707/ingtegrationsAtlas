import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUp, Braces, ChevronRight, Compass, Copy, FileSearch, LoaderCircle, Plus, ScanSearch, TriangleAlert } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, getJson, postJson } from "@/api/client";
import type { AskResponse, Stats } from "@/api/types";
import { AnswerMarkdown } from "@/components/AnswerMarkdown";
import { fromCitation, lines, useOpenSource } from "@/components/evidence";
import { PlatformChip } from "@/components/platform";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { count, dollars, plural, seconds } from "@/format";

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

/** The answer as plain text with its sources listed, for pasting elsewhere. */
function plainText(a: AskResponse): string {
  const sources = a.citations.map((c) => `[${c.id}] ${c.kind === "query" ? `run ${a.run_id}` : c.url}`);
  return `${a.answer}\n\nSources:\n${sources.join("\n")}`;
}

function Avatar() {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full border bg-background">
      <Compass className="size-4 text-primary" />
    </span>
  );
}

function Waiting({ since }: { since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="flex gap-3" role="status">
      <Avatar />
      <div className="flex items-center gap-2 pt-1.5 text-sm text-muted-foreground">
        <LoaderCircle className="size-4 text-primary motion-safe:animate-spin" />
        Searching the index and writing a cited answer… {Math.floor((now - since) / 1000)} s
      </div>
    </div>
  );
}

function Sources({ answer }: { answer: AskResponse }) {
  const open = useOpenSource();
  if (answer.citations.length === 0) return null;
  return (
    <div className="rounded-lg border">
      <div className="flex items-center gap-2 border-b px-3 py-2 text-xs font-medium text-muted-foreground">
        <FileSearch className="size-3.5" />
        Sources ({answer.citations.length})
      </div>
      <ul className="divide-y">
        {answer.citations.map((c) => (
          <li key={c.id}>
            <button
              type="button"
              onClick={() => open(fromCitation(c))}
              className="flex w-full items-start gap-3 px-3 py-2 text-left hover:bg-muted/50"
            >
              <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded border bg-muted font-mono text-xs">
                {c.id}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2 text-xs font-medium">
                  {c.kind === "query" ? "Query result" : c.platform ? <PlatformChip platform={c.platform} short /> : null}
                  <span className="text-muted-foreground">
                    {c.kind === "query" ? "what the tools returned" : lines(fromCitation(c))}
                  </span>
                </span>
                <span className="block truncate font-mono text-xs text-muted-foreground">
                  {c.kind === "query" ? c.quote.split("\n")[0] : c.path}
                </span>
              </span>
              <ChevronRight className="mt-1 size-4 text-muted-foreground" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Answer({ answer }: { answer: AskResponse }) {
  const [json, setJson] = useState(false);
  const [copied, setCopied] = useState(false);
  const u = answer.usage;
  return (
    <div className="flex gap-3">
      <Avatar />
      <div className="min-w-0 flex-1 space-y-3 text-[15px]">
        <AnswerMarkdown text={answer.answer} citations={answer.citations} />
        <Sources answer={answer} />
        <div className="flex flex-wrap items-center gap-1">
          <Button variant="ghost" size="sm" asChild>
            <Link to={`/runs/${answer.run_id}`}>
              <ScanSearch />
              Why this answer
            </Link>
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setJson(true)}>
            <Braces />
            API response
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              navigator.clipboard?.writeText(plainText(answer));
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            <Copy />
            {copied ? "Copied" : "Copy"}
          </Button>
          <span className="ml-auto text-xs text-muted-foreground">
            {count(u.input_tokens + u.output_tokens)} tokens, {dollars(u.cost_usd)}, {seconds(u.latency_ms)}
          </span>
        </div>
      </div>
      <Dialog open={json} onOpenChange={setJson}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>POST /ask</DialogTitle>
            <DialogDescription>The same answer as API clients receive it.</DialogDescription>
          </DialogHeader>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-5">
            {JSON.stringify(answer, null, 2)}
          </pre>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Welcome({ onAsk }: { onAsk: (q: string) => void }) {
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("/stats") });
  const s = stats.data;
  const indexed = s ? s.platforms.filter((p) => s.by_platform[p]).length : 0;
  return (
    <>
      <div className="py-6 text-center md:py-12">
        <span className="mx-auto mb-4 flex size-12 items-center justify-center rounded-xl bg-primary text-primary-foreground">
          <Compass className="size-6" />
        </span>
        <h2 className="text-2xl font-semibold tracking-tight">Ask about any indexed integration</h2>
        <p className="mx-auto mt-2 max-w-md text-muted-foreground">
          {s
            ? `${count(s.integrations)} integrations across ${plural(indexed, "platform")}. Every answer links to the file and lines it came from.`
            : "Every answer links to the file and lines it came from."}
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {EXAMPLES.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => onAsk(q)}
            className="rounded-xl border bg-card p-4 text-left shadow-sm transition-colors hover:bg-accent"
          >
            <span className="text-sm leading-snug font-medium">{q}</span>
          </button>
        ))}
      </div>
    </>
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

  const empty = turns.length === 0;
  const unasked = EXAMPLES.filter((q) => !turns.some((t) => t.question === q));

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 p-4 md:p-6">
          {empty ? (
            <Welcome onAsk={submit} />
          ) : (
            turns.map((turn, i) => (
              <div key={i} className="space-y-6">
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-[15px] leading-6 text-primary-foreground">
                    {turn.question}
                  </div>
                </div>
                {turn.answer ? (
                  <Answer answer={turn.answer} />
                ) : turn.error ? (
                  <div className="flex gap-3">
                    <Avatar />
                    <Alert variant="destructive" className="flex-1">
                      <TriangleAlert />
                      <AlertTitle>No answer</AlertTitle>
                      <AlertDescription>
                        <p>{turn.error.message}</p>
                        {turn.error.runId && (
                          <Link to={`/runs/${turn.error.runId}`} className="underline underline-offset-3">
                            See what happened in this run
                          </Link>
                        )}
                      </AlertDescription>
                    </Alert>
                  </div>
                ) : (
                  <Waiting since={started} />
                )}
              </div>
            ))
          )}
          <div ref={end} />
        </div>
      </div>

      <div className="shrink-0 border-t bg-background p-3 md:p-4">
        <div className="mx-auto max-w-3xl space-y-2">
          {!empty && unasked.length > 0 && (
            <div className="flex gap-2 overflow-x-auto pb-1">
              {unasked.map((q) => (
                <button
                  key={q}
                  type="button"
                  disabled={ask.isPending}
                  onClick={() => submit(q)}
                  className="shrink-0 rounded-full border bg-background px-3 py-1.5 text-xs hover:bg-accent disabled:opacity-50"
                >
                  {q}
                </button>
              ))}
            </div>
          )}
          <form onSubmit={onSubmit} className="rounded-xl border bg-card shadow-sm focus-within:ring-2 focus-within:ring-ring">
            <label htmlFor="question" className="sr-only">
              Question
            </label>
            <textarea
              id="question"
              rows={2}
              maxLength={MAX_QUESTION}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={onKey}
              placeholder={
                empty ? "Ask about products, use cases, APIs, field mappings…" : "Ask a follow-up, like “Which of them are on Elastic?”"
              }
              className="block w-full resize-none bg-transparent px-4 pt-3 text-base outline-none placeholder:text-muted-foreground md:text-sm"
            />
            <div className="flex items-center gap-2 px-3 pb-2">
              <span className="hidden text-xs text-muted-foreground sm:inline">
                Answers use only indexed files. Enter to send, Shift+Enter for a new line.
              </span>
              <span className="flex-1" />
              {!empty && (
                <Button type="button" variant="ghost" size="sm" onClick={restart} disabled={ask.isPending}>
                  <Plus />
                  New chat
                </Button>
              )}
              <Button type="submit" size="icon" aria-label="Send" disabled={ask.isPending || !question.trim()}>
                <ArrowUp />
              </Button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
