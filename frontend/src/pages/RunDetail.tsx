import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronDown, FileCode, Sparkles, Wrench } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { getJson } from "@/api/client";
import type { LlmCall, RunDetail as Run, ToolCall } from "@/api/types";
import { fromEvidence, useOpenSource } from "@/components/evidence";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { count, dollars, moment, plural, seconds } from "@/format";
import { describe, KindBadge, Status } from "./Runs";

type Step = { kind: "llm"; at: string; call: LlmCall } | { kind: "tool"; at: string; call: ToolCall };
type Message = { role?: string; content?: unknown; tool_calls?: { function?: { name?: string; arguments?: string } }[] };

const EVIDENCE_SHOWN = 24;

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function asMessage(value: unknown): Message {
  return value && typeof value === "object" ? (value as Message) : { content: value };
}

/** A model reply in words: its text, or the tools it asked for. */
function replyText(m: Message): string {
  const asked = (m.tool_calls ?? []).map((c) => `Run ${c.function?.name} ${c.function?.arguments ?? ""}`);
  return [text(m.content), ...asked].filter(Boolean).join("\n");
}

function Pre({ children }: { children: string }) {
  return (
    <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 font-mono text-xs leading-5 whitespace-pre-wrap">{children}</pre>
  );
}

function LlmBody({ call }: { call: LlmCall }) {
  const prompt = Array.isArray(call.prompt) ? (call.prompt as unknown[]).map(asMessage) : [asMessage(call.prompt)];
  return (
    <>
      <div className="text-muted-foreground">Prompt ({plural(prompt.length, "message")})</div>
      <Pre>{prompt.map((m) => `${m.role ?? "message"}: ${replyText(m)}`).join("\n\n")}</Pre>
      <div className="text-muted-foreground">Response</div>
      <Pre>{replyText(asMessage(call.response)) || "(empty)"}</Pre>
    </>
  );
}

function ToolBody({ call }: { call: ToolCall }) {
  const open = useOpenSource();
  const [all, setAll] = useState(false);
  const shown = all ? call.evidence : call.evidence.slice(0, EVIDENCE_SHOWN);
  return (
    <>
      <div className="text-muted-foreground">Arguments</div>
      <Pre>{JSON.stringify(call.args, null, 2)}</Pre>
      {call.error && <p className="text-destructive">{call.error}</p>}
      <div className="text-muted-foreground">Evidence returned</div>
      {call.evidence.length === 0 ? (
        <p className="text-muted-foreground">None</p>
      ) : (
        <div className="flex flex-wrap gap-1">
          {shown.map((e) => (
            <button
              key={e.id}
              type="button"
              onClick={() => open(fromEvidence(e))}
              title={`${e.source_id}/${e.path}`}
              className="inline-flex items-center gap-1 rounded border bg-muted px-1.5 font-mono hover:border-primary"
            >
              <FileCode className="size-3" />E{e.id}
            </button>
          ))}
          {call.evidence.length > EVIDENCE_SHOWN && (
            <Button variant="link" size="xs" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${count(call.evidence.length)}`}
            </Button>
          )}
        </div>
      )}
    </>
  );
}

function StepCard({ step, open }: { step: Step; open: boolean }) {
  const llm = step.kind === "llm";
  const Icon = llm ? Sparkles : Wrench;
  const meta =
    step.kind === "llm"
      ? `${step.call.model}, ${count(step.call.input_tokens)} in / ${count(step.call.output_tokens)} out, ${dollars(step.call.cost_usd)}${step.call.cache_hit ? ", cached" : ""}`
      : `${step.call.row_count === null ? "No rows" : plural(step.call.row_count, "row")}, ${plural(step.call.evidence.length, "evidence id")}`;
  return (
    <li className="rounded-lg border">
      <Collapsible defaultOpen={open}>
        <CollapsibleTrigger className="group flex w-full items-center gap-3 px-3 py-2.5 text-left">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-muted">
            <Icon className="size-4" />
          </span>
          <span className="min-w-0 flex-1">
            <span className={`block truncate font-medium ${llm ? "" : "font-mono text-xs"}`}>
              {step.kind === "llm" ? `Model call (${step.call.role})` : step.call.tool}
            </span>
            <span className="block truncate text-xs text-muted-foreground">{meta}</span>
          </span>
          <span className="text-xs text-muted-foreground tabular-nums">{seconds(step.call.latency_ms)}</span>
          <ChevronDown className="size-4 text-muted-foreground transition-transform group-data-[state=open]:rotate-180" />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="space-y-2 border-t px-3 py-3 text-xs">
            {step.kind === "llm" ? <LlmBody call={step.call} /> : <ToolBody call={step.call} />}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </li>
  );
}

function Totals({ run }: { run: Run }) {
  const numbers = Object.entries(run.counts ?? {}).filter(([, v]) => typeof v === "number") as [string, number][];
  const items: [string, string][] =
    run.kind === "ingest"
      ? [...numbers.map(([k, v]) => [k[0].toUpperCase() + k.slice(1), count(v)] as [string, string]), ["Time", seconds(run.latency_ms)]]
      : [
          ["Tokens", count(run.input_tokens + run.output_tokens)],
          ["Cost", dollars(run.cost_usd)],
          ["Time", seconds(run.latency_ms)],
          ["Model calls", String(run.llm_calls.length)],
          ["Tool calls", String(run.tool_calls.length)],
        ];
  return (
    <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
      {items.map(([label, value]) => (
        <div key={label}>
          <div className="text-xs text-muted-foreground">{label}</div>
          <div className="text-lg font-semibold tabular-nums">{value}</div>
        </div>
      ))}
    </div>
  );
}

export function RunDetail() {
  const { id = "" } = useParams();
  const run = useQuery({
    queryKey: ["run", id],
    queryFn: () => getJson<Run>(`/runs/${encodeURIComponent(id)}`),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 3000 : false),
  });

  const back = (
    <Button variant="outline" size="sm" asChild>
      <Link to="/runs">
        <ArrowLeft />
        All runs
      </Link>
    </Button>
  );
  if (run.isPending) return <div className="mx-auto max-w-6xl p-4 text-muted-foreground md:p-6">Loading the run…</div>;
  if (run.isError)
    return (
      <div className="mx-auto max-w-6xl space-y-3 p-4 md:p-6">
        {back}
        <p className="text-destructive">{run.error.message}</p>
      </div>
    );

  const r = run.data;
  const steps: Step[] = [
    ...r.llm_calls.map((call) => ({ kind: "llm" as const, at: call.at, call })),
    ...r.tool_calls.map((call) => ({ kind: "tool" as const, at: call.at, call })),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  const perSource = r.counts && typeof r.counts.sources === "object" ? r.counts.sources : null;

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-3">
        {back}
        <code className="font-mono text-sm">{r.id}</code>
        <KindBadge kind={r.kind} />
        <Status run={r} />
        <span className="text-sm text-muted-foreground">{moment(r.started_at)}</span>
      </div>
      <Card>
        <CardContent>
          <div className="text-sm text-muted-foreground">{r.kind === "ask" ? "Question" : "Input"}</div>
          <div className="mt-1 text-lg leading-snug font-medium">{describe(r)}</div>
          {r.error && <p className="mt-2 text-sm text-destructive">{r.error}</p>}
          <Totals run={r} />
        </CardContent>
      </Card>
      {perSource !== null && (
        <Card>
          <CardHeader>
            <CardTitle>Per source</CardTitle>
          </CardHeader>
          <CardContent>
            <Pre>{JSON.stringify(perSource, null, 2)}</Pre>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Trace</CardTitle>
          <CardDescription>
            {steps.length
              ? "Every model call and tool call, and the evidence each returned, in order"
              : "This run recorded no model calls or tool calls."}
          </CardDescription>
        </CardHeader>
        {steps.length > 0 && (
          <CardContent>
            <ol className="space-y-3">
              {steps.map((s, i) => (
                <StepCard key={`${s.kind}-${i}`} step={s} open={i < 2 && r.kind === "ask"} />
              ))}
            </ol>
          </CardContent>
        )}
      </Card>
    </div>
  );
}
