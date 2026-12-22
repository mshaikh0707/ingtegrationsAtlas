import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Boxes, ExternalLink, FileSearch, MessageSquare, Network, Package, Search } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getJson, sourceHref } from "@/api/client";
import {
  CATEGORIES,
  type Category,
  type Evidence,
  type IntegrationDetail,
  type IntegrationList,
  type IntegrationRow,
  type Stats,
} from "@/api/types";
import { fromEvidence, useOpenSource } from "@/components/evidence";
import { CategoryBadge, PlatformChip, PlatformDot, shortName } from "@/components/platform";
import { StatCard, StatGrid } from "@/components/stat-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { count, plural } from "@/format";

const PAGE = 100;

/** Waits until typing stops before the value is used. */
function useSettled<T>(value: T, ms = 250): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

function Known({ value, yes = "Yes", no = "No" }: { value: boolean | null; yes?: string; no?: string }) {
  if (value === null) return <span className="text-muted-foreground">Unknown</span>;
  return value ? <span className="text-success">{yes}</span> : <span>{no}</span>;
}

function EvidenceButton({ evidence, label = "Evidence" }: { evidence: Evidence | null; label?: string }) {
  const open = useOpenSource();
  if (!evidence) return null;
  return (
    <Button
      variant="ghost"
      size={label ? "xs" : "icon-xs"}
      className="text-muted-foreground"
      onClick={() => open(fromEvidence(evidence))}
      title={`${evidence.path}, evidence E${evidence.id}`}
      aria-label={label || `Evidence E${evidence.id}`}
    >
      <FileSearch />
      {label}
    </Button>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] items-baseline gap-3 py-1.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-dashed p-4 text-muted-foreground">{children}</p>;
}

function Overview({ d }: { d: IntegrationDetail }) {
  const i = d.integration;
  return (
    <div className="space-y-5">
      <dl className="divide-y">
        <Fact label="Platform">
          <PlatformChip platform={i.platform} />
        </Fact>
        <Fact label="Products">
          {i.products.length ? i.products.join(", ") : <span className="text-muted-foreground">None matched</span>}
        </Fact>
        {d.aliases.length > 0 && <Fact label="Also called">{d.aliases.join(", ")}</Fact>}
        <Fact label="Version">
          <span className="inline-flex items-center gap-1">
            {i.version ?? <span className="text-muted-foreground">Unknown</span>}
            <EvidenceButton evidence={d.version_evidence} />
          </span>
        </Fact>
        <Fact label="Publisher">{d.publisher ?? <span className="text-muted-foreground">Unknown</span>}</Fact>
        <Fact label="Read">{i.layer === "deep" ? "Fully read" : "From its listing only"}</Fact>
        <Fact label="Source">
          <span className="inline-flex flex-wrap items-center gap-1">
            <span className="font-mono text-xs">{d.source_id}</span>
            <EvidenceButton evidence={d.evidence} label="Listing" />
          </span>
        </Fact>
      </dl>
      <section className="space-y-2">
        <h3 className="font-medium">{plural(d.use_cases.length, "use case")}</h3>
        {d.use_cases.length === 0 && <Empty>No use cases read for this integration yet.</Empty>}
        <ul className="divide-y rounded-md border">
          {d.use_cases.map((u, n) => (
            <li key={n} className="flex items-center justify-between gap-2 px-3 py-2">
              <div className="min-w-0">
                <div className="line-clamp-2">{u.name ?? u.raw_name}</div>
                {(u.type || u.action) && (
                  <div className="text-xs text-muted-foreground">{[u.type, u.action].filter(Boolean).join(", ")}</div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {u.category && <CategoryBadge category={u.category} />}
                <EvidenceButton evidence={u.evidence} label="" />
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

/** A value read from code, or nothing when the extractor recorded it as unknown. */
const read = (v: string | null) => (v && v.toLowerCase() !== "unknown" ? v : null);

function Endpoints({ d }: { d: IntegrationDetail }) {
  if (d.endpoints.length === 0)
    return <Empty>No API endpoints read for this integration. They come from its code, which is read only for some integrations.</Empty>;
  return (
    <ul className="divide-y rounded-md border">
      {d.endpoints.map((e, n) => (
        <li key={n} className="space-y-1 px-3 py-2">
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-baseline gap-2">
              {read(e.method) && (
                <Badge variant="outline" className="font-mono">
                  {e.method}
                </Badge>
              )}
              <code className="break-all text-xs">{e.path_template}</code>
            </div>
            <EvidenceButton evidence={e.evidence} label="" />
          </div>
          <div className="text-xs text-muted-foreground">
            {[
              read(e.host),
              read(e.auth) && `auth: ${e.auth}`,
              read(e.pagination) && `paging: ${e.pagination}`,
              read(e.rate_limit) && `rate limit: ${e.rate_limit}`,
              e.use_cases.length > 0 && `used by ${e.use_cases.join(", ")}`,
            ]
              .filter(Boolean)
              .join("; ")}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Mappings({ d }: { d: IntegrationDetail }) {
  if (d.mappings.length === 0) return <Empty>No field mappings read for this integration.</Empty>;
  const total = d.integration.mappings;
  return (
    <div className="space-y-2">
      {total > d.mappings.length && (
        <p className="text-muted-foreground">
          The first {count(d.mappings.length)} of {count(total)} mappings.
        </p>
      )}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Source field</TableHead>
            <TableHead />
            <TableHead>Target field</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {d.mappings.map((m, n) => (
            <TableRow key={n}>
              <TableCell className="max-w-40 font-mono text-xs break-all whitespace-normal">{m.source_field}</TableCell>
              <TableCell className="px-0 text-muted-foreground">
                <ArrowLeftRight className="size-3.5" />
              </TableCell>
              <TableCell className="max-w-48 whitespace-normal">
                <div className="font-mono text-xs break-all">{m.target_field}</div>
                {m.target_schema && <div className="text-xs text-muted-foreground">{m.target_schema}</div>}
              </TableCell>
              <TableCell className="text-right">
                <EvidenceButton evidence={m.evidence} label="" />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function Errors({ d }: { d: IntegrationDetail }) {
  const h = d.error_handling;
  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="font-medium">Error handling</h3>
          <EvidenceButton evidence={h?.evidence ?? null} />
        </div>
        {!h && <Empty>Not read yet. It is known only once an integration's code has been read.</Empty>}
        {h && (
          <dl className="divide-y">
            <Fact label="Retries">
              <Known value={h.has_retry} />
            </Fact>
            <Fact label="Backoff">{h.backoff ?? <span className="text-muted-foreground">Unknown</span>}</Fact>
            <Fact label="Handles 429">
              <Known value={h.handles_429} />
            </Fact>
            <Fact label="Logs errors">
              <Known value={h.logs_errors} />
            </Fact>
          </dl>
        )}
      </section>
      <section className="space-y-2">
        <h3 className="font-medium">Permissions</h3>
        {d.permissions.length === 0 && <Empty>None read yet.</Empty>}
        <ul className="divide-y rounded-md border empty:hidden">
          {d.permissions.map((p, n) => (
            <li key={n} className="flex items-center justify-between gap-2 px-3 py-2">
              <div className="min-w-0">
                <code className="text-xs">{p.scope_or_role}</code>
                {p.use_case && <div className="text-xs text-muted-foreground">for {p.use_case}</div>}
              </div>
              <EvidenceButton evidence={p.evidence} label="" />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function DetailSheet({ id, onClose }: { id: number | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ["integration", id],
    queryFn: () => getJson<IntegrationDetail>(`/integrations/${id}`),
    enabled: id !== null,
  });
  const d = detail.data;
  const i = d?.integration;
  return (
    <Sheet open={id !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full gap-0 overflow-y-auto sm:max-w-2xl">
        <SheetHeader className="border-b">
          <SheetTitle>{i ? i.name : "Integration"}</SheetTitle>
          <SheetDescription>
            {i
              ? `${i.products[0] ?? "No product matched"} on ${i.platform}${i.version ? `, version ${i.version}` : ""}`
              : detail.isError
                ? "This integration could not be loaded"
                : "Loading…"}
          </SheetDescription>
          {i && (
            <div className="flex flex-wrap gap-2 pt-2">
              <Button variant="outline" size="sm" asChild>
                <a href={sourceHref(i.url)} target="_blank" rel="noreferrer">
                  <ExternalLink />
                  Open the source
                </a>
              </Button>
              <Button variant="outline" size="sm" asChild>
                <Link
                  to={`/ask?q=${encodeURIComponent(`What does the ${i.name} integration on ${i.platform} do, and which version is it?`)}`}
                >
                  <MessageSquare />
                  Ask about it
                </Link>
              </Button>
            </div>
          )}
        </SheetHeader>
        <div className="p-4">
          {detail.isError && <p className="text-destructive">{detail.error.message}</p>}
          {d && (
            <Tabs defaultValue="overview">
              <TabsList>
                <TabsTrigger value="overview">Overview</TabsTrigger>
                <TabsTrigger value="endpoints">Endpoints {d.endpoints.length > 0 && `(${count(d.endpoints.length)})`}</TabsTrigger>
                <TabsTrigger value="mappings">Mappings {d.integration.mappings > 0 && `(${count(d.integration.mappings)})`}</TabsTrigger>
                <TabsTrigger value="errors">Errors</TabsTrigger>
              </TabsList>
              <TabsContent value="overview" className="pt-3">
                <Overview d={d} />
              </TabsContent>
              <TabsContent value="endpoints" className="pt-3">
                <Endpoints d={d} />
              </TabsContent>
              <TabsContent value="mappings" className="pt-3">
                <Mappings d={d} />
              </TabsContent>
              <TabsContent value="errors" className="pt-3">
                <Errors d={d} />
              </TabsContent>
            </Tabs>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function Row({ r, onOpen }: { r: IntegrationRow; onOpen: () => void }) {
  return (
    <TableRow className="cursor-pointer" onClick={onOpen}>
      <TableCell className="max-w-64 whitespace-normal">
        <button type="button" className="text-left font-medium hover:underline" onClick={(e) => (e.stopPropagation(), onOpen())}>
          {r.products[0] ?? r.name}
        </button>
        {(r.products[0] ?? r.name) !== r.name && <div className="text-xs text-muted-foreground">{r.name}</div>}
      </TableCell>
      <TableCell>
        <PlatformChip platform={r.platform} short />
      </TableCell>
      <TableCell>
        <div className="flex flex-wrap items-center gap-1">
          {r.categories.map((c) => (
            <CategoryBadge key={c} category={c} />
          ))}
          <span className="text-muted-foreground tabular-nums">{count(r.use_cases)}</span>
        </div>
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {r.endpoints ? count(r.endpoints) : <span className="text-muted-foreground">0</span>}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {r.mappings ? count(r.mappings) : <span className="text-muted-foreground">0</span>}
      </TableCell>
      <TableCell>
        <Known value={r.has_retry} />
      </TableCell>
      <TableCell className="font-mono text-xs">{r.version ?? <span className="font-sans text-muted-foreground">Unknown</span>}</TableCell>
      <TableCell className="text-muted-foreground">{r.layer === "deep" ? "Fully" : "Listing"}</TableCell>
    </TableRow>
  );
}

/** Integrations as a table; a row opens its details. */
function IntegrationTable({ rows, onOpen, dim = false }: { rows: IntegrationRow[]; onOpen: (id: number) => void; dim?: boolean }) {
  return (
    <Table className={dim ? "opacity-60" : undefined}>
      <TableHeader>
        <TableRow>
          <TableHead>Product</TableHead>
          <TableHead>Platform</TableHead>
          <TableHead>Use cases</TableHead>
          <TableHead className="text-right">Endpoints</TableHead>
          <TableHead className="text-right">Mappings</TableHead>
          <TableHead>Retry</TableHead>
          <TableHead>Version</TableHead>
          <TableHead title="Whether its code was read, or only its listing">Read</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <Row key={r.integration_id} r={r} onOpen={() => onOpen(r.integration_id)} />
        ))}
      </TableBody>
    </Table>
  );
}

export function Integrations() {
  const [params, setParams] = useSearchParams();
  const platform = params.get("platform") ?? "all";
  const category = (params.get("category") ?? "any") as Category | "any";
  const openId = params.get("open") ? Number(params.get("open")) : null;
  const [typed, setTyped] = useState(params.get("q") ?? "");
  const q = useSettled(typed.trim());

  const change = (key: string, value: string | null) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (value === null) next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: key === "q" },
    );
  useEffect(() => {
    if ((params.get("q") ?? "") !== q) change("q", q || null);
    // Only the settled search goes into the address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const stats = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("/stats") });
  const filters = {
    q: q || undefined,
    platform: platform === "all" ? undefined : platform,
    category: category === "any" ? undefined : category,
  };
  const list = useInfiniteQuery({
    queryKey: ["integrations", "list", filters],
    queryFn: ({ pageParam }) => getJson<IntegrationList>("/integrations", { ...filters, limit: PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const seen = pages.reduce((n, p) => n + p.rows.length, 0);
      return seen < last.total ? seen : undefined;
    },
    placeholderData: (previous) => previous,
  });
  const rows = list.data?.pages.flatMap((p) => p.rows) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;
  const s = stats.data;
  const mappings = s ? Object.values(s.field_mappings).reduce((a, b) => a + b, 0) : 0;
  const filtered = q || platform !== "all" || category !== "any";

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <StatGrid>
        <StatCard label="Integrations" value={s ? count(s.integrations) : "…"} icon={Boxes} />
        <StatCard label="Products" value={s ? count(s.products) : "…"} icon={Package} />
        <StatCard label="API endpoints" value={s ? count(s.endpoints) : "…"} icon={Network} />
        <StatCard label="Field mappings" value={s ? count(mappings) : "…"} icon={ArrowLeftRight} />
      </StatGrid>

      <Card>
        <CardHeader>
          <CardTitle>Integrations</CardTitle>
          <CardDescription>
            {list.data
              ? filtered
                ? `${count(total)} of ${count(s?.integrations ?? total)} integrations match.`
                : `All ${count(total)} integrations, by product then platform. Select one for its use cases, endpoints and mappings.`
              : "Every indexed integration and what it implements."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
            <div className="relative lg:w-80">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                placeholder="Product, other name or API path"
                aria-label="Search integrations"
                className="pl-8"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <Tabs value={platform} onValueChange={(v) => change("platform", v === "all" ? null : v)}>
                <TabsList className="h-auto flex-wrap">
                  <TabsTrigger value="all">All</TabsTrigger>
                  {(s?.platforms ?? []).map((p) => (
                    <TabsTrigger key={p} value={p} title={p}>
                      <PlatformDot platform={p} />
                      {shortName(p)}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
              <Tabs value={category} onValueChange={(v) => change("category", v === "any" ? null : v)}>
                <TabsList>
                  <TabsTrigger value="any">Any</TabsTrigger>
                  {CATEGORIES.map((c) => (
                    <TabsTrigger key={c} value={c}>
                      {c}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
            </div>
          </div>

          {list.isPending && <p className="text-muted-foreground">Loading integrations…</p>}
          {list.isError && <p className="text-destructive">{list.error.message}</p>}
          {list.data && rows.length === 0 && (
            <Empty>
              Nothing matches. Try another name, or{" "}
              <button
                type="button"
                className="text-primary underline-offset-3 hover:underline"
                onClick={() => {
                  setTyped("");
                  setParams({});
                }}
              >
                clear the filters
              </button>
              .
            </Empty>
          )}
          {rows.length > 0 && <IntegrationTable rows={rows} dim={list.isPlaceholderData} onOpen={(id) => change("open", String(id))} />}
          {list.data && rows.length > 0 && (
            <div className="flex items-center justify-between gap-3 text-muted-foreground">
              <span>
                Showing {count(rows.length)} of {count(total)}
              </span>
              {list.hasNextPage && (
                <Button variant="outline" size="sm" onClick={() => list.fetchNextPage()} disabled={list.isFetchingNextPage}>
                  {list.isFetchingNextPage ? "Loading…" : `Show ${count(Math.min(PAGE, total - rows.length))} more`}
                </Button>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <DetailSheet id={openId} onClose={() => change("open", null)} />
    </div>
  );
}
