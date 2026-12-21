import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Inbox, LoaderCircle, Play, Plus, ScanSearch, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { deleteJson, getJson, postJson } from "@/api/client";
import type { CoverageResponse, IntegrationList, SelectionChange, SelectionResponse, SelectionRow, SelectionStatus } from "@/api/types";
import { PlatformDot, shortName } from "@/components/platform";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { count, moment, plural } from "@/format";

const ALL = "__all";
const key = (r: { source_id: string; unit_key: string }) => `${r.source_id}/${r.unit_key}`;

const STATUS: Record<SelectionStatus, { label: string; className: string }> = {
  queued: { label: "Not parsed yet", className: "text-muted-foreground" },
  parsed: { label: "Parsed", className: "border-success/40 text-success" },
  waiting: { label: "Waiting for an answer", className: "border-warning/40 text-warning" },
  failed: { label: "Failed", className: "border-destructive/40 text-destructive" },
};

function StatusBadge({ row }: { row: SelectionRow }) {
  const s = STATUS[row.status];
  const badge = (
    <Badge variant="outline" className={s.className}>
      {s.label}
    </Badge>
  );
  if (!row.last_error) return badge;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0}>{badge}</span>
      </TooltipTrigger>
      <TooltipContent className="max-w-sm">{row.last_error}</TooltipContent>
    </Tooltip>
  );
}

/** Pick a platform, then a product, then tick integrations to parse. */
function Picker({ chosen }: { chosen: Set<string> }) {
  const client = useQueryClient();
  const [platform, setPlatform] = useState<string>("");
  const [product, setProduct] = useState<string>(ALL);
  const [filter, setFilter] = useState("");
  const [ticked, setTicked] = useState<Set<number>>(new Set());

  const coverage = useQuery({
    queryKey: ["coverage", { focus_only: false }],
    queryFn: () => getJson<CoverageResponse>("/coverage", { focus_only: false }),
  });
  const products = useMemo(() => {
    const n = new Map<string, number>();
    for (const c of coverage.data?.cells ?? []) if (c.platform === platform) n.set(c.product, (n.get(c.product) ?? 0) + c.integrations);
    return [...n.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [coverage.data, platform]);

  const list = useQuery({
    queryKey: ["integrations", "pick", platform, product],
    queryFn: () => getJson<IntegrationList>("/integrations", { platform, product: product === ALL ? null : product, limit: 500 }),
    enabled: !!platform,
  });
  const rows = (list.data?.rows ?? []).filter((r) => !filter.trim() || r.name.toLowerCase().includes(filter.trim().toLowerCase()));

  const add = useMutation({
    mutationFn: (ids: number[]) => postJson<SelectionChange>("/selection", { integration_ids: ids }),
    onSuccess: () => {
      setTicked(new Set());
      void client.invalidateQueries({ queryKey: ["selection"] });
    },
  });

  const toggle = (id: number, on: boolean) =>
    setTicked((t) => {
      const next = new Set(t);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Choose integrations</CardTitle>
        <CardDescription>Pick a platform and a product, then tick the integrations the model should read file by file.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="pick-platform">Platform</Label>
            <Select
              value={platform}
              onValueChange={(v) => {
                setPlatform(v);
                setProduct(ALL);
                setTicked(new Set());
              }}
            >
              <SelectTrigger id="pick-platform" className="w-full">
                <SelectValue placeholder="Choose a platform" />
              </SelectTrigger>
              <SelectContent>
                {(coverage.data?.platforms ?? []).map((p) => (
                  <SelectItem key={p} value={p}>
                    <PlatformDot platform={p} />
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="pick-product">Product</Label>
            <Select
              value={product}
              onValueChange={(v) => {
                setProduct(v);
                setTicked(new Set());
              }}
              disabled={!platform}
            >
              <SelectTrigger id="pick-product" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>Every product</SelectItem>
                {products.map(([name, n]) => (
                  <SelectItem key={name} value={name}>
                    {name} <span className="text-muted-foreground">({count(n)})</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        {!platform ? (
          <p className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">Choose a platform to list its integrations.</p>
        ) : list.isPending ? (
          <div className="space-y-2">
            <Skeleton className="h-8" />
            <Skeleton className="h-8" />
            <Skeleton className="h-8" />
          </div>
        ) : list.isError ? (
          <Alert variant="destructive">
            <AlertDescription>{list.error.message}</AlertDescription>
          </Alert>
        ) : (
          <>
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name" className="pl-8" aria-label="Filter by name" />
            </div>
            <div className="max-h-[26rem] overflow-y-auto rounded-md border">
              <Table>
                <TableHeader className="sticky top-0 bg-background">
                  <TableRow>
                    <TableHead className="w-10" />
                    <TableHead>Integration</TableHead>
                    <TableHead className="text-right">Use cases</TableHead>
                    <TableHead className="text-right">Endpoints</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((r) => {
                    const already = chosen.has(`${r.integration_id}`);
                    const id = `pick-${r.integration_id}`;
                    return (
                      <TableRow key={r.integration_id} data-state={ticked.has(r.integration_id) ? "selected" : undefined}>
                        <TableCell>
                          <Checkbox
                            id={id}
                            checked={already || ticked.has(r.integration_id)}
                            disabled={already}
                            onCheckedChange={(on) => toggle(r.integration_id, on === true)}
                          />
                        </TableCell>
                        <TableCell className="max-w-0">
                          <label htmlFor={id} className="block truncate font-medium">
                            {r.name}
                          </label>
                          <span className="text-xs text-muted-foreground">
                            {r.products.join(", ") || "No product named"}
                            {r.version && ` · version ${r.version}`}
                            {already && " · already chosen"}
                            {r.layer === "deep" && " · parsed"}
                          </span>
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{count(r.use_cases)}</TableCell>
                        <TableCell className="text-right tabular-nums">{count(r.endpoints)}</TableCell>
                      </TableRow>
                    );
                  })}
                  {rows.length === 0 && (
                    <TableRow>
                      <TableCell colSpan={4} className="text-center text-muted-foreground">
                        No integration matches.
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button onClick={() => add.mutate([...ticked])} disabled={ticked.size === 0 || add.isPending}>
                {add.isPending ? <LoaderCircle className="animate-spin" /> : <Plus />}
                {ticked.size ? `Add ${plural(ticked.size, "integration")}` : "Add integrations"}
              </Button>
              <span className="text-sm text-muted-foreground">
                {plural(list.data.total, "integration")} on {shortName(platform)}
                {product !== ALL && ` for ${product}`}
              </span>
              {add.isError && <span className="text-sm text-destructive">{add.error.message}</span>}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function ModelNote({ s }: { s: SelectionResponse }) {
  if (!s.offline)
    return (
      <p className="text-sm text-muted-foreground">
        Parsed by <span className="font-medium text-foreground">{s.extract_model}</span>.{" "}
        <Link to="/settings" className="underline underline-offset-4">
          Change in Settings
        </Link>
      </p>
    );
  return (
    <Alert>
      <Inbox />
      <AlertTitle>
        {s.waiting_answers ? `${plural(s.waiting_answers, "request")} waiting for an answer` : `Answers come from ${s.extract_model}`}
      </AlertTitle>
      <AlertDescription>
        <p>
          This model does not run on its own. Parsing saves each request in <code>data/llm_outbox</code>; answer them in the Claude session,
          run <code>atlas extract answers</code>, then parse again to store what was found.{" "}
          <Link to="/settings" className="underline underline-offset-4">
            Change the model in Settings
          </Link>
        </p>
      </AlertDescription>
    </Alert>
  );
}

function Chosen({ s }: { s: SelectionResponse }) {
  const client = useQueryClient();
  const [again, setAgain] = useState(false);
  const remove = useMutation({
    mutationFn: (r: SelectionRow) => deleteJson(`/selection/${encodeURIComponent(r.source_id)}/${r.unit_key.split("/").map(encodeURIComponent).join("/")}`),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["selection"] }),
  });
  const parse = useMutation({
    mutationFn: () => postJson<{ run_id: string }>("/ingest", { source_ids: [], reextract: again, selected_only: true }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["selection"] });
      void client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
  const running = s.running;
  const tally = s.rows.reduce<Record<string, number>>((t, r) => ({ ...t, [r.status]: (t[r.status] ?? 0) + 1 }), {});

  return (
    <Card>
      <CardHeader>
        <CardTitle>Chosen for deep parsing</CardTitle>
        <CardDescription>
          {s.rows.length
            ? (Object.keys(STATUS) as SelectionStatus[])
                .filter((k) => tally[k])
                .map((k) => `${count(tally[k])} ${STATUS[k].label.toLowerCase()}`)
                .join(", ")
            : "Nothing chosen yet. Add integrations from the list."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <ModelNote s={s} />
        {s.rows.length > 0 && (
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Integration</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead className="text-right">Found</TableHead>
                  <TableHead className="w-10" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {s.rows.map((r) => (
                  <TableRow key={key(r)}>
                    <TableCell className="max-w-0">
                      <div className="flex items-center gap-2">
                        {r.platform && <PlatformDot platform={r.platform} />}
                        <span className="truncate font-medium">{r.name ?? r.unit_key}</span>
                      </div>
                      <span className="text-xs text-muted-foreground">
                        {r.platform ? shortName(r.platform) : r.source_id}
                        {r.products.length > 0 && ` · ${r.products.join(", ")}`}
                        {r.parsed_at && ` · parsed ${moment(r.parsed_at)}`}
                      </span>
                    </TableCell>
                    <TableCell>
                      <StatusBadge row={r} />
                    </TableCell>
                    <TableCell className="text-right text-xs whitespace-nowrap text-muted-foreground tabular-nums">
                      {plural(r.use_cases, "use case")}
                      <br />
                      {plural(r.endpoints, "endpoint")}, {plural(r.mappings, "mapping")}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Stop parsing ${r.name ?? r.unit_key}`}
                        title="Remove from the list; what was found stays"
                        onClick={() => remove.mutate(r)}
                        disabled={remove.isPending}
                      >
                        <X />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Button onClick={() => parse.mutate()} disabled={!s.rows.length || !!running || parse.isPending}>
            {running || parse.isPending ? <LoaderCircle className="animate-spin" /> : <Play />}
            {running ? "Parsing" : "Parse chosen now"}
          </Button>
          <div className="flex items-center gap-2">
            <Checkbox id="parse-again" checked={again} onCheckedChange={(v) => setAgain(v === true)} />
            <Label htmlFor="parse-again" className="font-normal">
              Parse again even if nothing changed
            </Label>
          </div>
          {running && (
            <Link to={`/runs/${running.id}`} className="text-sm underline underline-offset-4">
              Follow the run
            </Link>
          )}
          {parse.isError && <span className="text-sm text-destructive">{parse.error.message}</span>}
          {parse.isSuccess && !running && (
            <Link to={`/runs/${parse.data.run_id}`} className="text-sm underline underline-offset-4">
              See the last run
            </Link>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export function DeepParse() {
  const selection = useQuery({
    queryKey: ["selection"],
    queryFn: () => getJson<SelectionResponse>("/selection"),
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const chosen = useMemo(() => new Set((selection.data?.rows ?? []).map((r) => `${r.integration_id}`)), [selection.data]);

  return (
    <div className="mx-auto grid max-w-7xl gap-6 p-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <Picker chosen={chosen} />
      {selection.isPending ? (
        <Skeleton className="h-64" />
      ) : selection.isError ? (
        <Alert variant="destructive">
          <ScanSearch />
          <AlertTitle>The list of chosen integrations could not be loaded</AlertTitle>
          <AlertDescription>{selection.error.message}</AlertDescription>
        </Alert>
      ) : (
        <Chosen s={selection.data} />
      )}
    </div>
  );
}
