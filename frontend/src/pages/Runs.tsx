import { useQuery } from "@tanstack/react-query";
import { CircleCheck, Coins, LoaderCircle, MessageSquare, Receipt, Timer, TriangleAlert } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { getJson } from "@/api/client";
import type { RunSummary } from "@/api/types";
import { StatCard, StatGrid } from "@/components/stat-card";
import { Badge } from "@/components/ui/badge";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { count, dollars, moment, plural, seconds } from "@/format";

const KINDS: Record<string, string> = { ask: "Ask", ingest: "Ingest", brief: "Brief", eval: "Eval" };

/** What a run was for, in a line. */
export function describe(run: RunSummary): string {
  const input = run.input ?? {};
  if (typeof input.question === "string") return input.question;
  if (run.kind === "ingest") {
    const ids = Array.isArray(input.source_ids) && input.source_ids.length ? input.source_ids.join(", ") : "every source";
    if (input.list_only) return `List of what ${ids} offers`;
    if (Array.isArray(input.units)) return `Ingest of ${plural(input.units.length, "chosen integration")} from ${ids}`;
    return `Ingest of ${ids}${input.reextract ? ", read again" : ""}`;
  }
  return KINDS[run.kind] ?? run.kind;
}

export function KindBadge({ kind }: { kind: string }) {
  return <Badge variant="secondary">{KINDS[kind] ?? kind}</Badge>;
}

export function Status({ run }: { run: RunSummary }) {
  if (run.status === "ok")
    return (
      <span className="inline-flex items-center gap-1 text-success">
        <CircleCheck className="size-3.5" />
        OK
      </span>
    );
  if (run.status === "running")
    return (
      <span className="inline-flex items-center gap-1 text-primary">
        <LoaderCircle className="size-3.5 motion-safe:animate-spin" />
        Running
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1 text-warning" title={run.error ?? undefined}>
      <TriangleAlert className="size-3.5" />
      Failed
    </span>
  );
}

export function Runs() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const kind = params.get("kind") ?? "all";
  const all = useQuery({
    queryKey: ["runs"],
    queryFn: () => getJson<RunSummary[]>("/runs", { limit: 500 }),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 3000 : false),
  });

  const runs = all.data ?? [];
  const asks = runs.filter((r) => r.kind === "ask");
  const latencies = asks.map((r) => r.latency_ms ?? 0).sort((a, b) => a - b);
  const median = latencies.length ? latencies[Math.floor(latencies.length / 2)] : null;
  const shown = runs.filter((r) => kind === "all" || r.kind === kind);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <StatGrid>
        <StatCard label="Questions asked" value={all.data ? count(asks.length) : "…"} icon={MessageSquare} />
        <StatCard
          label="Tokens"
          value={all.data ? count(runs.reduce((n, r) => n + r.input_tokens + r.output_tokens, 0)) : "…"}
          icon={Coins}
        />
        <StatCard label="Cost" value={all.data ? dollars(runs.reduce((n, r) => n + r.cost_usd, 0)) : "…"} icon={Receipt} />
        <StatCard label="Median answer time" value={all.data ? seconds(median) : "…"} icon={Timer} />
      </StatGrid>

      <Card>
        <CardHeader>
          <CardTitle>Runs</CardTitle>
          <CardDescription>The last {count(runs.length)} runs, newest first. Select one to see its trace.</CardDescription>
          <CardAction>
            <Tabs value={kind} onValueChange={(v) => setParams(v === "all" ? {} : { kind: v })}>
              <TabsList>
                <TabsTrigger value="all">All</TabsTrigger>
                <TabsTrigger value="ask">Ask</TabsTrigger>
                <TabsTrigger value="ingest">Ingest</TabsTrigger>
              </TabsList>
            </Tabs>
          </CardAction>
        </CardHeader>
        <CardContent>
          {all.isPending && <p className="text-muted-foreground">Loading runs…</p>}
          {all.isError && <p className="text-destructive">{all.error.message}</p>}
          {all.data && shown.length === 0 && (
            <p className="text-muted-foreground">
              No runs yet.{" "}
              <Link to="/ask" className="text-primary underline-offset-3 hover:underline">
                Ask a question
              </Link>{" "}
              and it appears here.
            </p>
          )}
          {shown.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Input</TableHead>
                  <TableHead>Started</TableHead>
                  <TableHead className="text-right">Tokens</TableHead>
                  <TableHead className="text-right">Cost</TableHead>
                  <TableHead className="text-right">Time</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((r) => (
                  <TableRow key={r.id} className="cursor-pointer" onClick={() => navigate(`/runs/${r.id}`)}>
                    <TableCell>
                      <Link to={`/runs/${r.id}`} className="font-mono text-xs hover:underline" onClick={(e) => e.stopPropagation()}>
                        {r.id.slice(0, 12)}…
                      </Link>
                    </TableCell>
                    <TableCell>
                      <KindBadge kind={r.kind} />
                    </TableCell>
                    <TableCell className="max-w-xs whitespace-normal">
                      <span className="line-clamp-2">{describe(r)}</span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">{moment(r.started_at)}</TableCell>
                    <TableCell className="text-right tabular-nums">{count(r.input_tokens + r.output_tokens)}</TableCell>
                    <TableCell className="text-right tabular-nums">{dollars(r.cost_usd)}</TableCell>
                    <TableCell className="text-right whitespace-nowrap tabular-nums">{seconds(r.latency_ms)}</TableCell>
                    <TableCell>
                      <Status run={r} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
