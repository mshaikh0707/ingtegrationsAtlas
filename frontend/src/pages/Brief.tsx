import { useQuery } from "@tanstack/react-query";
import {
  Braces,
  Copy,
  FileText,
  Layers,
  ListChecks,
  LoaderCircle,
  Package,
  ScanSearch,
  Sparkles,
  TriangleAlert,
  Waypoints,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getJson, postJson } from "@/api/client";
import type { BriefPlatform, BriefResponse, BriefUseCase, Citation, CoverageResponse } from "@/api/types";
import { AnswerMarkdown, CitationChip } from "@/components/AnswerMarkdown";
import { fromCitation, lines, useOpenSource } from "@/components/evidence";
import { CategoryBadge, PlatformChip, shortName } from "@/components/platform";
import { StatCard } from "@/components/stat-card";
import { productPath } from "@/paths";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { count, dollars, plural, seconds } from "@/format";

const STEPS = [
  "Gathering use cases, endpoints, mappings, error handling and licence rows from the other platforms",
  "Grouping by use-case type",
  "Writing a summary that cites only that evidence",
];

const MAPPINGS_SHOWN = 12;
const words = (s: string) => s.replaceAll("_", " ");
const title = (s: string) => words(s).replace(/^./, (c) => c.toUpperCase());

/** Which platforms have the product, from the coverage matrix. */
function useProducts() {
  const coverage = useQuery({ queryKey: ["coverage", "brief"], queryFn: () => getJson<CoverageResponse>("/coverage") });
  return useMemo(() => {
    const d = coverage.data;
    if (!d) return { platforms: [] as string[], indexed: new Set<string>(), products: [] as { name: string; on: Set<string> }[], coverage };
    const on = new Map<string, Set<string>>();
    for (const c of d.cells) if (c.integrations > 0) on.set(c.product, (on.get(c.product) ?? new Set()).add(c.platform));
    // A platform with nothing indexed yet is not a gap: whether it has the product is not known.
    const indexed = new Set(d.platforms.filter((p) => d.totals[p]));
    return {
      platforms: d.platforms,
      indexed,
      products: d.products.map((name) => ({ name, on: on.get(name) ?? new Set<string>() })),
      coverage,
    };
  }, [coverage]);
}

function Cite({ n, byId }: { n: number | null; byId: Map<number, Citation> }) {
  const c = n === null ? undefined : byId.get(n);
  return c ? <CitationChip citation={c} /> : null;
}

function Platforms({ refs, byId }: { refs: BriefPlatform[]; byId: Map<number, Citation> }) {
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1">
      {refs.map((r) => (
        <span key={`${r.platform}/${r.integration}`} className="inline-flex items-center text-xs" title={r.integration}>
          <PlatformChip platform={r.platform} short />
          <Cite n={r.cite} byId={byId} />
        </span>
      ))}
    </div>
  );
}

function Picker(props: { product: string; platform: string; onPick: (product: string, platform: string) => void; busy: boolean }) {
  const { products, platforms, indexed } = useProducts();
  const [product, setProduct] = useState(props.product);
  const [platform, setPlatform] = useState(props.platform);
  useEffect(() => {
    setProduct(props.product);
    setPlatform(props.platform);
  }, [props.product, props.platform]);

  // Start with the first product that is missing somewhere, on the first platform it lacks.
  useEffect(() => {
    if (product || !products.length) return;
    const first = products.find((p) => p.on.size > 0 && p.on.size < indexed.size) ?? products[0];
    setProduct(first.name);
    setPlatform([...indexed].find((x) => !first.on.has(x)) ?? platforms[0]);
  }, [product, products, platforms, indexed]);

  const on = products.find((p) => p.name === product)?.on ?? new Set<string>();
  return (
    <Card>
      <CardContent className="flex flex-wrap items-end gap-3">
        <label className="grid min-w-56 flex-1 gap-1.5 text-sm">
          <span className="text-muted-foreground">Product</span>
          <Select value={product} onValueChange={setProduct}>
            <SelectTrigger className="w-full">
              <SelectValue placeholder="Choose a product" />
            </SelectTrigger>
            <SelectContent>
              {products.map((p) => (
                <SelectItem key={p.name} value={p.name}>
                  {p.name}
                  <span className="text-muted-foreground">
                    {p.on.size === 0 ? "· not indexed" : `· missing on ${[...indexed].filter((x) => !p.on.has(x)).length}`}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <label className="grid min-w-56 flex-1 gap-1.5 text-sm">
          <span className="text-muted-foreground">Target platform</span>
          <Select value={platform} onValueChange={setPlatform}>
            <SelectTrigger className="w-full">
              <SelectValue placeholder="Choose a platform" />
            </SelectTrigger>
            <SelectContent>
              {platforms.map((p) => (
                <SelectItem key={p} value={p}>
                  <PlatformChip platform={p} />
                  <span className="text-muted-foreground">
                    {on.has(p) ? "· exists" : indexed.has(p) ? "· not built" : "· not indexed yet"}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <Button disabled={!product || !platform || props.busy} onClick={() => props.onPick(product, platform)}>
          {props.busy ? <LoaderCircle className="motion-safe:animate-spin" /> : <Sparkles />}
          Generate brief
        </Button>
      </CardContent>
    </Card>
  );
}

function Busy() {
  const [since] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <Card role="status">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <LoaderCircle className="size-4 text-primary motion-safe:animate-spin" />
          Building the brief… {Math.floor((now - since) / 1000)} s
        </CardTitle>
        <CardDescription>A local model can take half a minute for the summary.</CardDescription>
      </CardHeader>
      <CardContent>
        <ol className="space-y-2 text-sm text-muted-foreground">
          {STEPS.map((s) => (
            <li key={s} className="flex gap-2">
              <span className="mt-2 size-1.5 shrink-0 rounded-full bg-primary/60" />
              {s}
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

function Empty({ product, platform }: { product: string; platform: string }) {
  return (
    <div className="rounded-xl border border-dashed px-6 py-14 text-center">
      <span className="brand mx-auto mb-4 flex size-12 items-center justify-center rounded-xl">
        <FileText className="size-6" />
      </span>
      <h2 className="text-lg font-semibold">
        {product && platform ? `Brief for ${product} on ${platform}` : "Choose a product and a platform"}
      </h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
        The brief lists the use cases, API calls, field mappings and error handling that other platforms already have for this product, each
        linked to the file it came from.
      </p>
    </div>
  );
}

function markdown(b: BriefResponse): string {
  const ref = (n: number | null) => (n === null ? "" : ` [${n}]`);
  const out = [`# ${b.product} on ${b.platform}`, "", b.summary, ""];
  for (const [type, rows] of Object.entries(b.sections)) {
    out.push(`## ${title(type)}`, "", "| Use case | Already on | API to call | Licence | Priority |", "|---|---|---|---|---|");
    for (const r of rows) {
      const on = r.platforms.map((p) => `${p.platform}${ref(p.cite)}`).join(", ");
      const api = r.endpoints.map((e) => `\`${e.method ?? ""} ${e.path}\`${ref(e.cite)}`).join(", ") || "unknown";
      const name = r.on_target ? `${r.use_case} (already on ${b.platform})` : r.use_case;
      out.push(`| ${name} | ${on} | ${api} | ${r.licence ?? "unknown"} | ${r.priority ?? "unknown"} |`);
    }
    out.push("");
  }
  if (b.mappings.length) {
    out.push("## Field mappings to reuse", "");
    for (const m of b.mappings)
      out.push(`- ${m.platform}: \`${m.source_field}\` → \`${m.target_field}\` (${m.target_schema})${ref(m.cite)}`);
    out.push("");
  }
  out.push("## Sources", "");
  for (const c of b.citations) out.push(`[${c.id}] ${c.url}`);
  return out.join("\n");
}

function UseCaseTable({ rows, b, byId }: { rows: BriefUseCase[]; b: BriefResponse; byId: Map<number, Citation> }) {
  return (
    <Table className="table-fixed">
      <TableHeader>
        <TableRow>
          <TableHead className="w-[28%]">Use case</TableHead>
          <TableHead className="w-[24%]">Already on</TableHead>
          <TableHead>API to call</TableHead>
          <TableHead className="w-24">Licence</TableHead>
          <TableHead className="w-24">Priority</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={`${r.type}/${r.use_case}`} className={r.on_target ? "text-muted-foreground" : undefined}>
            <TableCell className="align-top whitespace-normal">
              <div className="font-medium text-foreground">{r.use_case}</div>
              <div className="mt-1 flex flex-wrap gap-1">
                {r.on_target && <Badge variant="secondary">Already in {shortName(b.platform)}</Badge>}
              </div>
            </TableCell>
            <TableCell className="align-top whitespace-normal">
              <Platforms refs={r.platforms} byId={byId} />
            </TableCell>
            <TableCell className="align-top whitespace-normal">
              {r.endpoints.length ? (
                <ul className="space-y-1">
                  {r.endpoints.map((e) => (
                    <li key={`${e.platform}${e.method}${e.path}`} className="flex items-start gap-1 text-xs">
                      <code className="min-w-0 font-mono break-all">
                        {e.method && <span className="font-semibold">{e.method} </span>}
                        {e.path}
                      </code>
                      <Cite n={e.cite} byId={byId} />
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="text-xs text-muted-foreground">Not linked to an endpoint</span>
              )}
            </TableCell>
            <TableCell className="align-top text-xs whitespace-normal">
              {r.licence ?? <span className="text-muted-foreground">Unknown</span>}
              <Cite n={r.licence_cite} byId={byId} />
            </TableCell>
            <TableCell className="align-top text-xs whitespace-normal">
              {r.priority ?? <span className="text-muted-foreground">Not scored</span>}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Result({ b }: { b: BriefResponse }) {
  const byId = useMemo(() => new Map(b.citations.map((c) => [c.id, c])), [b]);
  const open = useOpenSource();
  const [json, setJson] = useState(false);
  const [copied, setCopied] = useState(false);
  const u = b.usage;
  const unusual = Object.entries(b.sections)
    .filter(([, rows]) => rows.some((r) => !r.usual))
    .map(([type]) => words(type));
  const [allMappings, setAllMappings] = useState(false);
  const mappings = allMappings ? b.mappings : b.mappings.slice(0, MAPPINGS_SHOWN);
  const yes = (v: boolean | null) => (v === null ? "Unknown" : v ? "Yes" : "No");

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
            {b.product} on {b.platform}
            <Badge variant={b.exists ? "secondary" : "default"}>{b.exists ? "Integration exists" : "Not built yet"}</Badge>
            {b.categories.map((c) => (
              <CategoryBadge key={c} category={c} />
            ))}
          </CardTitle>
          {b.exists && (
            <CardDescription>
              Already on {shortName(b.platform)}: {b.on_target.map((t) => t.integration).join(", ")}
            </CardDescription>
          )}
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Other platforms" value={b.stats.other_platforms} icon={Layers} />
            <StatCard label="Use cases that fit" value={b.stats.use_cases} icon={ListChecks} />
            <StatCard label="Still to build" value={b.stats.to_build} icon={Package} />
            <StatCard label="Sources cited" value={b.stats.sources} icon={Waypoints} />
          </div>
          {b.summary ? (
            <div className="text-[15px]">
              <AnswerMarkdown text={b.summary} citations={b.citations} />
            </div>
          ) : (
            <p className="text-muted-foreground">No other platform has {b.product} indexed, so there is nothing to build from yet.</p>
          )}
          {b.summary_note && <p className="text-xs text-muted-foreground">Summary written from the rows below. {b.summary_note}</p>}
          <div className="flex flex-wrap items-center gap-1">
            <Button variant="ghost" size="sm" asChild>
              <Link to={`/runs/${b.run_id}`}>
                <ScanSearch />
                Why this brief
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
                navigator.clipboard?.writeText(markdown(b));
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
            >
              <Copy />
              {copied ? "Copied" : "Copy as Markdown"}
            </Button>
            <Button variant="ghost" size="sm" asChild>
              <Link to={productPath(b.product)}>
                <Package />
                Open product
              </Link>
            </Button>
            <span className="ml-auto text-xs text-muted-foreground">
              {count(u.input_tokens + u.output_tokens)} tokens, {dollars(u.cost_usd)}, {seconds(u.latency_ms)}
            </span>
          </div>
        </CardContent>
      </Card>

      {Object.entries(b.sections).map(([type, rows]) => (
        <Card key={type}>
          <CardHeader>
            <CardTitle>{title(type)}</CardTitle>
            <CardDescription>
              {plural(rows.length, "use case")}, {rows.filter((r) => !r.on_target).length} not on {shortName(b.platform)} yet
              {rows.some((r) => !r.usual) && `. ${b.platform} has no ${words(type)} use cases for any product yet.`}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <UseCaseTable rows={rows} b={b} byId={byId} />
          </CardContent>
        </Card>
      ))}

      {unusual.length > 0 && (
        <Alert>
          <TriangleAlert />
          <AlertTitle>Outside what {b.platform} usually does</AlertTitle>
          <AlertDescription>
            {b.platform} has no {unusual.join(", ")} use cases for any product yet. Check that the platform can do them before planning that
            work.
          </AlertDescription>
        </Alert>
      )}

      {b.endpoints.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>API endpoints the other platforms call</CardTitle>
            <CardDescription>
              {plural(b.endpoints.length + (b.truncated.endpoints ?? 0), "endpoint")}
              {b.truncated.endpoints ? `, first ${b.endpoints.length} shown` : ""}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table className="table-fixed">
              <TableHeader>
                <TableRow>
                  <TableHead>Endpoint</TableHead>
                  <TableHead className="w-[26%]">Platform</TableHead>
                  <TableHead className="w-[22%]">Auth</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {b.endpoints.map((e) => (
                  <TableRow key={`${e.platform}${e.integration}${e.method}${e.path}`}>
                    <TableCell className="whitespace-normal">
                      <code className="font-mono text-xs break-all">
                        {e.method && <span className="font-semibold">{e.method} </span>}
                        {e.path}
                      </code>
                      <Cite n={e.cite} byId={byId} />
                    </TableCell>
                    <TableCell className="text-xs whitespace-normal">
                      <PlatformChip platform={e.platform} short />
                      <div className="text-muted-foreground">{e.integration}</div>
                    </TableCell>
                    <TableCell className="text-xs whitespace-normal">{e.auth ? words(e.auth) : "Unknown"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {b.mappings.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Field mappings to reuse</CardTitle>
            <CardDescription>
              How the other platforms map {b.product}'s fields
              {b.truncated.mappings ? `; first ${b.mappings.length} of ${count(b.mappings.length + b.truncated.mappings)}` : ""}. Standard
              schemas first.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table className="table-fixed">
              <TableHeader>
                <TableRow>
                  <TableHead>Source field</TableHead>
                  <TableHead>Target field</TableHead>
                  <TableHead className="w-24">Schema</TableHead>
                  <TableHead className="w-[22%]">Platform</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {mappings.map((m, i) => (
                  <TableRow key={i}>
                    <TableCell className="font-mono text-xs break-all whitespace-normal">{m.source_field}</TableCell>
                    <TableCell className="font-mono text-xs break-all whitespace-normal">
                      {m.target_field}
                      <Cite n={m.cite} byId={byId} />
                    </TableCell>
                    <TableCell className="text-xs">{m.target_schema}</TableCell>
                    <TableCell className="text-xs whitespace-normal">
                      <PlatformChip platform={m.platform} short />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {b.mappings.length > MAPPINGS_SHOWN && (
              <Button variant="ghost" size="sm" className="mt-2" onClick={() => setAllMappings(!allMappings)}>
                {allMappings ? "Show fewer" : `Show all ${b.mappings.length}`}
              </Button>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Error handling seen elsewhere</CardTitle>
          <CardDescription>
            {b.error_handling.length
              ? "Read from integrations whose files were fully parsed."
              : `None recorded yet. Deep-parse a ${b.product} integration to read its retry and rate-limit handling.`}
          </CardDescription>
        </CardHeader>
        {b.error_handling.length > 0 && (
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Platform</TableHead>
                  <TableHead>Retries</TableHead>
                  <TableHead>Backoff</TableHead>
                  <TableHead>Handles 429</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {b.error_handling.map((h) => (
                  <TableRow key={`${h.platform}${h.integration}`}>
                    <TableCell className="text-xs whitespace-normal">
                      <PlatformChip platform={h.platform} short />
                      <Cite n={h.cite} byId={byId} />
                      <div className="text-muted-foreground">{h.integration}</div>
                    </TableCell>
                    <TableCell>{yes(h.has_retry)}</TableCell>
                    <TableCell>{h.backoff ?? "Unknown"}</TableCell>
                    <TableCell>{yes(h.handles_429)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        )}
      </Card>

      {b.permissions.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Permissions they ask for</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {b.permissions.map((p, i) => (
              <span key={i} className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs">
                <PlatformChip platform={p.platform} short />
                <code className="font-mono">{p.scope_or_role}</code>
                <Cite n={p.cite} byId={byId} />
              </span>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Citations ({b.citations.length})</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="divide-y rounded-lg border">
            {b.citations.map((c) => (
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
                      {c.platform && <PlatformChip platform={c.platform} short />}
                      <span className="text-muted-foreground">{lines(fromCitation(c))}</span>
                    </span>
                    <span className="block truncate font-mono text-xs text-muted-foreground">{c.path}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      <Dialog open={json} onOpenChange={setJson}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>POST /brief</DialogTitle>
            <DialogDescription>The same brief as API clients receive it.</DialogDescription>
          </DialogHeader>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-5">{JSON.stringify(b, null, 2)}</pre>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export function Brief() {
  // The choice lives in the address, so a brief can be linked and survives other pages.
  const [params, setParams] = useSearchParams();
  const product = params.get("product") ?? "";
  const platform = params.get("platform") ?? "";
  const brief = useQuery({
    queryKey: ["brief", product, platform],
    queryFn: () => postJson<BriefResponse>("/brief", { product, platform }),
    enabled: Boolean(product && platform),
    staleTime: Infinity,
    gcTime: 60 * 60 * 1000,
    retry: false,
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <p className="max-w-3xl text-muted-foreground">
        Pick a product and the platform you want to build on. The brief lists what the other platforms already implement, so engineers start
        from evidence instead of a blank page.
      </p>
      <Picker
        product={product}
        platform={platform}
        busy={brief.isFetching}
        onPick={(p, t) => {
          if (p === product && t === platform) brief.refetch();
          else setParams({ product: p, platform: t });
        }}
      />
      {!product || !platform ? (
        <Empty product={product} platform={platform} />
      ) : brief.isFetching && !brief.data ? (
        <Busy />
      ) : brief.isError ? (
        <Alert variant="destructive">
          <TriangleAlert />
          <AlertTitle>No brief</AlertTitle>
          <AlertDescription>{brief.error.message}</AlertDescription>
        </Alert>
      ) : brief.data ? (
        <div className={brief.isFetching ? "opacity-60 transition-opacity" : undefined}>
          <Result b={brief.data} />
        </div>
      ) : (
        <Skeleton className="h-64" />
      )}
    </div>
  );
}
