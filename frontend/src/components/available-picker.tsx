import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, LoaderCircle, Play, RefreshCw, Search, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getJson, postJson } from "@/api/client";
import type { AvailableIntegration, AvailableIntegrations, AvailableStatus, RunDetail, SourcesResponse } from "@/api/types";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { count, moment, plural } from "@/format";

const PAGE = 100; // integrations shown before "Show more"
const MOST = 500; // what one ingest request accepts

const STATUS: Record<AvailableStatus, string> = {
  available: "Not indexed",
  indexed: "Indexed",
  deep: "Read fully",
  failed: "Failed last time",
};

const VIEWS = {
  new: { label: "Not indexed", keep: (r: AvailableIntegration) => canPick(r) },
  indexed: { label: "Indexed", keep: (r: AvailableIntegration) => !canPick(r) },
  all: { label: "All", keep: () => true },
};
type View = keyof typeof VIEWS;

const canPick = (r: AvailableIntegration) => r.status === "available" || r.status === "failed";

/** How the last run started here is going, and what it did once it ends. */
function RunNote({ runId, id }: { runId: string; id: string }) {
  const client = useQueryClient();
  const run = useQuery({
    queryKey: ["runs", runId],
    queryFn: () => getJson<RunDetail>(`/runs/${runId}`),
    refetchInterval: (q) => (!q.state.data || q.state.data.status === "running" ? 2000 : false),
  });
  const status = run.data?.status;
  useEffect(() => {
    // The new integrations change every page's numbers.
    if (status && status !== "running") void client.invalidateQueries({ predicate: (q) => q.queryKey[1] !== runId });
  }, [status, runId, client]);

  if (run.isError)
    return (
      <Alert variant="destructive">
        <TriangleAlert />
        <AlertTitle>The run could not be followed</AlertTitle>
        <AlertDescription>{run.error.message}</AlertDescription>
      </Alert>
    );
  const link = (
    <Link to={`/runs/${runId}`} className="underline underline-offset-4">
      View the run
    </Link>
  );
  const listing = run.data?.input?.list_only === true;
  if (!run.data || status === "running")
    return (
      <Alert role="status">
        <LoaderCircle className="motion-safe:animate-spin" />
        <AlertTitle>{listing ? "Updating the list" : "Ingesting"}</AlertTitle>
        <AlertDescription>
          <p>You can leave this page; the run goes on. {link}</p>
        </AlertDescription>
      </Alert>
    );

  const counts = run.data.counts ?? {};
  const own = ((counts.sources as Record<string, Record<string, unknown>> | undefined) ?? {})[id] ?? {};
  const n = (k: string) => (typeof own[k] === "number" ? (own[k] as number) : 0);
  const error = run.data.error ?? (typeof own.error === "string" ? own.error : null);
  const stored = n("new") + n("changed");
  const parts = [
    listing ? `${plural(n("available"), "integration")} listed` : `${plural(stored, "integration")} added or updated`,
    n("skipped") && `${count(n("skipped"))} unchanged`,
    n("failed") && `${count(n("failed"))} failed`,
    n("not_found") && `${count(n("not_found"))} not found in the source`,
    n("deep_unavailable") && `${count(n("deep_unavailable"))} waiting for a full read`,
  ].filter(Boolean);
  const bad = error !== null || status !== "ok" || n("failed") > 0 || n("not_found") > 0;
  return (
    <Alert role="status" variant={error ? "destructive" : "default"}>
      {bad ? <TriangleAlert /> : <CircleCheck className="text-success" />}
      <AlertTitle>{error ? "The run did not finish" : listing ? "List updated" : "Ingest finished"}</AlertTitle>
      <AlertDescription>
        <p>
          {error ?? `${parts.join(", ")}.`} {link}
        </p>
      </AlertDescription>
    </Alert>
  );
}

/** Every integration a source offers, to tick and ingest. Indexed ones are shown but locked. */
export function AvailablePicker({ id }: { id: string }) {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [typed, setTyped] = useState(params.get("q") ?? "");
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [deep, setDeep] = useState(false);
  const [shown, setShown] = useState(PAGE);
  const [runId, setRunId] = useState<string | null>(null);
  const asked = params.get("show");
  const view: View = asked === "indexed" || asked === "all" ? asked : "new";
  const focusOnly = params.get("focus") === "1";

  const list = useQuery({
    queryKey: ["source", id, "available"],
    queryFn: () => getJson<AvailableIntegrations>(`/sources/${encodeURIComponent(id)}/available`),
  });
  // Another ingest may be running, started here or elsewhere; only one can run at a time.
  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: () => getJson<SourcesResponse>("/sources"),
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const running = sources.data?.running ?? null;
  const source = sources.data?.sources.find((s) => s.id === id);

  const start = useMutation({
    mutationFn: (body: Record<string, unknown>) => postJson<{ run_id: string }>("/ingest", { source_ids: [id], ...body }),
    onSuccess: (r) => {
      setRunId(r.run_id);
      setTicked(new Set());
      void client.invalidateQueries({ queryKey: ["sources"] });
    },
  });
  const busy = running !== null || start.isPending;

  const rows = useMemo(() => list.data?.rows ?? [], [list.data]);
  const found = useMemo(() => {
    const words = typed.trim().toLowerCase();
    return rows.filter(
      (r) =>
        (!focusOnly || r.focus_product) &&
        (!words || [r.name, r.unit_key, r.focus_product ?? ""].some((v) => v.toLowerCase().includes(words))),
    );
  }, [rows, typed, focusOnly]);
  const matching = found.filter(VIEWS[view].keep);
  const pickable = matching.filter(canPick);
  const allTicked = pickable.length > 0 && pickable.every((r) => ticked.has(r.unit_key));
  const tooMany = ticked.size > MOST;

  const setParam = (key: string, value: string | null) => {
    setShown(PAGE);
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  };
  const tick = (keys: string[], on: boolean) =>
    setTicked((t) => {
      const next = new Set(t);
      for (const k of keys)
        if (on) next.add(k);
        else next.delete(k);
      return next;
    });

  const d = list.data;
  const update = (
    <Button variant="outline" size="sm" onClick={() => start.mutate({ list_only: true })} disabled={busy || list.isPending}>
      <RefreshCw />
      {d?.fetched_at ? "Update the list" : "Get the list"}
    </Button>
  );

  return (
    <Card className="overflow-visible">
      <CardHeader>
        <CardTitle>Available integrations</CardTitle>
        <CardDescription>
          {d?.fetched_at
            ? `${plural(rows.length, "integration")} in the files downloaded ${moment(d.fetched_at)}, ${count(rows.filter((r) => !canPick(r)).length)} of them indexed. Tick the ones to ingest.`
            : "What this source offers, before anything is ingested."}
        </CardDescription>
        {d && <CardAction>{update}</CardAction>}
      </CardHeader>
      <CardContent className="space-y-4">
        {runId && <RunNote key={runId} runId={runId} id={id} />}
        {start.isError && (
          <Alert variant="destructive">
            <TriangleAlert />
            <AlertTitle>The ingest did not start</AlertTitle>
            <AlertDescription>{start.error.message}</AlertDescription>
          </Alert>
        )}
        {list.isPending && (
          <div className="space-y-2" role="status" aria-label="Listing integrations">
            <p className="text-muted-foreground">Listing integrations. The first time can take up to half a minute.</p>
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-9 w-full" />
            ))}
          </div>
        )}
        {list.isError && (
          <Alert variant="destructive">
            <TriangleAlert />
            <AlertTitle>The list could not be read</AlertTitle>
            <AlertDescription>{list.error.message}</AlertDescription>
          </Alert>
        )}
        {d && rows.length === 0 && (
          <p className="rounded-md border border-dashed p-4 text-muted-foreground">
            {source?.fetch_mode === "archive_dir"
              ? `No packages yet. Put the downloaded packages in ${source.locations[0]}, then get the list.`
              : "Nothing has been downloaded yet. Get the list first: it downloads this source's files, which can take several minutes, and ingests nothing."}
          </p>
        )}

        {rows.length > 0 && (
          <>
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
              <div className="relative lg:w-80">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  value={typed}
                  onChange={(e) => {
                    setTyped(e.target.value);
                    setParam("q", e.target.value.trim() || null);
                  }}
                  placeholder="Integration, product or folder"
                  aria-label="Search available integrations"
                  className="pl-8"
                />
              </div>
              <Tabs value={view} onValueChange={(v) => setParam("show", v === "new" ? null : v)}>
                <TabsList>
                  {(Object.keys(VIEWS) as View[]).map((v) => (
                    <TabsTrigger key={v} value={v}>
                      {VIEWS[v].label} {count(found.filter(VIEWS[v].keep).length)}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
              <div className="flex items-center gap-2">
                <Checkbox id="avail-focus" checked={focusOnly} onCheckedChange={(v) => setParam("focus", v === true ? "1" : null)} />
                <Label htmlFor="avail-focus" className="font-normal">
                  Focus products only
                </Label>
              </div>
            </div>

            {matching.length === 0 ? (
              <p className="text-muted-foreground">No integration matches. Try another name, or show all.</p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-10">
                      <Checkbox
                        checked={allTicked}
                        disabled={pickable.length === 0}
                        onCheckedChange={(v) =>
                          tick(
                            pickable.map((r) => r.unit_key),
                            v === true,
                          )
                        }
                        aria-label={`Select all ${count(pickable.length)} matching integrations`}
                      />
                    </TableHead>
                    <TableHead>Integration</TableHead>
                    <TableHead>Folder</TableHead>
                    <TableHead>State</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {matching.slice(0, shown).map((r) => {
                    const box = `avail-${r.unit_key}`;
                    return (
                      <TableRow key={r.unit_key} data-state={ticked.has(r.unit_key) ? "selected" : undefined}>
                        <TableCell>
                          <Checkbox
                            id={box}
                            checked={!canPick(r) || ticked.has(r.unit_key)}
                            disabled={!canPick(r)}
                            onCheckedChange={(v) => tick([r.unit_key], v === true)}
                          />
                        </TableCell>
                        <TableCell className="max-w-80 whitespace-normal">
                          <label htmlFor={box} className="font-medium">
                            {r.name}
                          </label>
                          {r.focus_product && (
                            <Badge variant="outline" className="ml-2">
                              Focus
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell className="font-mono text-xs text-muted-foreground">{r.unit_key}</TableCell>
                        <TableCell
                          className={r.status === "failed" ? "text-destructive" : r.status === "available" ? "text-muted-foreground" : ""}
                        >
                          {STATUS[r.status]}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
            {matching.length > 0 && (
              <div className="flex items-center justify-between gap-3 text-muted-foreground">
                <span>
                  Showing {count(Math.min(shown, matching.length))} of {count(matching.length)}
                </span>
                {shown < matching.length && (
                  <Button variant="outline" size="sm" onClick={() => setShown((n) => n + PAGE)}>
                    Show {count(Math.min(PAGE, matching.length - shown))} more
                  </Button>
                )}
              </div>
            )}

            <div className="sticky bottom-0 -mx-4 -mb-4 flex flex-wrap items-center gap-x-5 gap-y-3 rounded-b-xl border-t bg-card px-4 py-3">
              <Button
                onClick={() => start.mutate({ units: [...ticked].map((k) => `${id}:${k}`), deep, offline: true })}
                disabled={ticked.size === 0 || tooMany || busy}
              >
                {busy ? <LoaderCircle className="motion-safe:animate-spin" /> : <Play />}
                {busy ? "Ingest running" : ticked.size ? `Ingest ${plural(ticked.size, "integration")}` : "Ingest integrations"}
              </Button>
              {ticked.size > 0 && (
                <Button variant="ghost" size="sm" onClick={() => setTicked(new Set())}>
                  Clear selection
                </Button>
              )}
              <div className="flex items-center gap-2">
                <Checkbox id="avail-deep" checked={deep} onCheckedChange={(v) => setDeep(v === true)} />
                <Label htmlFor="avail-deep" className="font-normal">
                  Also deep parse them with the model (slower)
                </Label>
              </div>
              {tooMany && <span className="text-destructive">Choose at most {count(MOST)} at a time.</span>}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
