import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { getJson, sourceHref } from "../api/client";
import type { Evidence, LlmCall, RunDetail as Run, ToolCall } from "../api/types";
import { count, dollars, moment, plural, seconds } from "../format";
import { describe, Status } from "./Runs";

type Step = { kind: "llm"; at: string; call: LlmCall } | { kind: "tool"; at: string; call: ToolCall };

type Message = { role?: string; content?: unknown; tool_calls?: { function?: { name?: string; arguments?: string } }[] };

const EVIDENCE_SHOWN = 8;

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function asMessage(value: unknown): Message {
  return value && typeof value === "object" ? (value as Message) : { content: value };
}

function Requested({ message }: { message: Message }) {
  const calls = message.tool_calls ?? [];
  if (calls.length === 0) return null;
  return (
    <ul className="mt-1 space-y-1">
      {calls.map((c, i) => (
        <li key={i}>
          Asked to run <strong className="font-semibold">{c.function?.name}</strong>{" "}
          <code className="break-all">{c.function?.arguments}</code>
        </li>
      ))}
    </ul>
  );
}

function LlmStep({ call }: { call: LlmCall }) {
  const reply = asMessage(call.response);
  const prompt = Array.isArray(call.prompt) ? (call.prompt as unknown[]).map(asMessage) : [asMessage(call.prompt)];
  return (
    <>
      <h3 className="font-semibold">
        Model call <span className="font-normal text-muted">({call.role}, {call.model})</span>
      </h3>
      <p className="text-sm text-muted">
        {count(call.input_tokens)} tokens in, {count(call.output_tokens)} out, {seconds(call.latency_ms)},{" "}
        {dollars(call.cost_usd)}
        {call.cache_hit && ", from the cache"}
      </p>
      <div className="mt-2 text-sm">
        {text(reply.content) && <p className="wrap-break-word whitespace-pre-wrap">{text(reply.content)}</p>}
        <Requested message={reply} />
      </div>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-contour select-none">Show the prompt ({plural(prompt.length, "message")})</summary>
        <ol className="mt-2 space-y-2">
          {prompt.map((m, i) => (
            <li key={i} className="rounded-md bg-paper p-2">
              <p className="text-xs font-semibold text-muted">{m.role ?? "message"}</p>
              <p className="max-h-72 overflow-y-auto wrap-break-word whitespace-pre-wrap">{text(m.content)}</p>
              <Requested message={m} />
            </li>
          ))}
        </ol>
      </details>
    </>
  );
}

function EvidenceItem({ e }: { e: Evidence }) {
  const lines = e.line_start ? `:${e.line_start}${e.line_end && e.line_end !== e.line_start ? `–${e.line_end}` : ""}` : "";
  return (
    <li>
      <a href={sourceHref(e.link)} target="_blank" rel="noreferrer" className="break-all">
        {e.source_id}/{e.path}
        {lines}
      </a>
      <p className="line-clamp-2 wrap-break-word text-muted">{e.quote}</p>
    </li>
  );
}

function ToolStep({ call }: { call: ToolCall }) {
  const [all, setAll] = useState(false);
  const args = Object.entries(call.args ?? {});
  const shown = all ? call.evidence : call.evidence.slice(0, EVIDENCE_SHOWN);
  return (
    <>
      <h3 className="font-semibold">
        Query <span className="font-normal">{call.tool}</span>
      </h3>
      <p className="text-sm text-muted">
        {call.row_count === null ? "No rows" : plural(call.row_count, "row")}, {seconds(call.latency_ms)}
      </p>
      {args.length > 0 && (
        <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 text-sm">
          {args.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted">{k}</dt>
              <dd className="wrap-break-word">{text(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {call.error && <p className="mt-2 text-sm text-gap">{call.error}</p>}
      {call.evidence.length > 0 && (
        <div className="mt-2 text-sm">
          <p className="text-muted">Evidence in its rows</p>
          <ul className="mt-1 space-y-1.5">
            {shown.map((e) => (
              <EvidenceItem key={e.id} e={e} />
            ))}
          </ul>
          {call.evidence.length > EVIDENCE_SHOWN && (
            <button type="button" onClick={() => setAll(!all)} className="mt-1 text-contour underline">
              {all ? "Show fewer" : `Show all ${count(call.evidence.length)}`}
            </button>
          )}
        </div>
      )}
    </>
  );
}

function Counts({ counts }: { counts: Record<string, unknown> }) {
  const numbers = Object.entries(counts).filter(([, v]) => typeof v === "number");
  const rest = Object.fromEntries(Object.entries(counts).filter(([, v]) => typeof v !== "number"));
  return (
    <section className="mt-6">
      <h2 className="font-semibold">Counts</h2>
      <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {numbers.map(([k, v]) => (
          <div key={k}>
            <dt className="inline text-muted">{k} </dt>
            <dd className="inline font-semibold">{count(v as number)}</dd>
          </div>
        ))}
      </dl>
      {Object.keys(rest).length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-contour select-none">Per source</summary>
          <pre className="mt-2 overflow-x-auto rounded-md bg-paper p-2">{JSON.stringify(rest, null, 2)}</pre>
        </details>
      )}
    </section>
  );
}

export function RunDetail() {
  const { id = "" } = useParams();
  const run = useQuery({
    queryKey: ["run", id],
    queryFn: () => getJson<Run>(`/runs/${encodeURIComponent(id)}`),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 3000 : false),
  });

  if (run.isPending) return <p className="mx-auto max-w-4xl px-4 py-8 text-muted sm:px-6">Loading the run…</p>;
  if (run.isError)
    return (
      <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <p>{run.error.message}</p>
        <Link to="/runs" className="mt-2 inline-block text-contour">
          All runs
        </Link>
      </div>
    );

  const r = run.data;
  const steps: Step[] = [
    ...r.llm_calls.map((call) => ({ kind: "llm" as const, at: call.at, call })),
    ...r.tool_calls.map((call) => ({ kind: "tool" as const, at: call.at, call })),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <Link to="/runs" className="text-sm text-contour">
        All runs
      </Link>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight">{describe(r)}</h1>
      <p className="mt-1 text-sm text-muted">
        <Status run={r} />, started {moment(r.started_at)}, {seconds(r.latency_ms)}, {count(r.input_tokens)} tokens in,{" "}
        {count(r.output_tokens)} out, {dollars(r.cost_usd)}
      </p>
      {r.error && (
        <p className="mt-3 rounded-md border border-gap bg-sheet p-3 text-sm" role="alert">
          {r.error}
        </p>
      )}
      {r.counts && <Counts counts={r.counts} />}

      <section className="mt-8">
        <h2 className="font-semibold">Steps, in order</h2>
        {steps.length === 0 && <p className="mt-2 text-sm text-muted">This run recorded no model calls or queries.</p>}
        <ol className="mt-3 border-l-2 border-rule">
          {steps.map((s, i) => (
            <li key={`${s.kind}-${i}`} className="relative pb-6 pl-6 last:pb-0">
              <span
                className={`absolute top-0 left-[-0.8rem] flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold ${
                  s.kind === "llm" ? "bg-ink text-sheet" : "border-2 border-contour bg-sheet text-contour"
                }`}
              >
                {i + 1}
              </span>
              <div className="rounded-md border border-rule bg-sheet p-3">
                {s.kind === "llm" ? <LlmStep call={s.call} /> : <ToolStep call={s.call} />}
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
