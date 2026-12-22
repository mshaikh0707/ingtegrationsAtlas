import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Check,
  FileSearch,
  FileText,
  History,
  KeyRound,
  LayoutDashboard,
  MessageSquare,
  Trophy,
  TriangleAlert,
} from "lucide-react";
import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { getJson } from "@/api/client";
import type { Category, Evidence, ProductDetail } from "@/api/types";
import { fromEvidence, useOpenSource } from "@/components/evidence";
import { CategoryBadge, categoryColour, PlatformChip, PlatformDot, shortName } from "@/components/platform";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { plural } from "@/format";

type UseCase = ProductDetail["use_cases"][number];
type Row = { key: string; label: string; type: string; category: Category | null; on: Map<string, UseCase[]> };

const words = (s: string) => s.replaceAll("_", " ");
const title = (s: string) => words(s).replace(/^./, (c) => c.toUpperCase());

/** One row per use-case type, or per action for response actions: comparable across platforms. */
function rowsOf(d: ProductDetail): Row[] {
  const rows = new Map<string, Row>();
  for (const u of d.use_cases) {
    const key = `${u.type}/${u.action ?? ""}`;
    const row = rows.get(key) ?? {
      key,
      label: u.action ? title(u.action) : title(u.type),
      type: u.type,
      category: u.category,
      on: new Map(),
    };
    row.on.set(u.platform, [...(row.on.get(u.platform) ?? []), u]);
    rows.set(key, row);
  }
  return [...rows.values()].sort((a, b) => b.on.size - a.on.size || a.label.localeCompare(b.label));
}

function Stat({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <Card className="gap-1 px-4 sm:px-5">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="text-xl font-semibold tabular-nums sm:text-2xl">{value}</div>
      {note && <div className="text-xs text-muted-foreground">{note}</div>}
    </Card>
  );
}

function Empty({ icon: Icon, title, children }: { icon: typeof History; title: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
        <Icon className="size-8 text-muted-foreground" />
        <div className="font-medium">{title}</div>
        <p className="max-w-md text-sm text-muted-foreground">{children}</p>
      </CardContent>
    </Card>
  );
}

function SourceButton({ evidence }: { evidence: Evidence | undefined }) {
  const open = useOpenSource();
  if (!evidence) return <span className="text-xs text-muted-foreground">No source</span>;
  return (
    <Button variant="ghost" size="xs" className="font-mono text-muted-foreground" onClick={() => open(fromEvidence(evidence))}>
      <FileSearch />E{evidence.id}
    </Button>
  );
}

function Matrix({ d, rows, platforms }: { d: ProductDetail; rows: Row[]; platforms: string[] }) {
  const open = useOpenSource();
  return (
    <Card>
      <CardHeader>
        <CardTitle>What each platform implements</CardTitle>
        <CardDescription>
          One row per use-case type, and per action for response actions. Select a tick to see the file it was read from.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Use case</TableHead>
              {platforms.map((p) => (
                <TableHead key={p} className="text-center">
                  <span className="inline-flex items-center gap-1.5">
                    <PlatformDot platform={p} />
                    {shortName(p)}
                  </span>
                </TableHead>
              ))}
              <TableHead>Platforms</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.key}>
                <TableCell>
                  <div className="font-medium">{r.label}</div>
                  <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                    {r.category && <CategoryBadge category={r.category} />}
                    {r.key.endsWith("/") ? null : <span>{words(r.type)}</span>}
                  </div>
                </TableCell>
                {platforms.map((p) => {
                  const found = r.on.get(p);
                  const first = found?.[0];
                  const ev = first?.evidence_id ? d.evidence[String(first.evidence_id)] : undefined;
                  const names = found?.map((u) => u.name) ?? [];
                  return (
                    <TableCell key={p} className="text-center">
                      {found ? (
                        <button
                          type="button"
                          disabled={!ev}
                          onClick={() => ev && open(fromEvidence(ev))}
                          className="inline-flex h-8 min-w-8 items-center justify-center gap-1 rounded-md bg-primary/10 px-1.5 text-xs font-semibold text-primary hover:ring-2 hover:ring-ring disabled:cursor-default"
                          title={`${names.slice(0, 4).join(", ")}${names.length > 4 ? ` and ${names.length - 4} more` : ""}`}
                          aria-label={`${r.label} on ${p}: ${plural(found.length, "use case")}. Open the source`}
                        >
                          <Check className="size-4" />
                          {found.length > 1 && <span className="tabular-nums">{found.length}</span>}
                        </button>
                      ) : (
                        <span className="text-muted-foreground" aria-label="not implemented">
                          ·
                        </span>
                      )}
                    </TableCell>
                  );
                })}
                <TableCell>
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-16 rounded-full bg-muted">
                      <div className="h-1.5 rounded-full bg-primary" style={{ width: `${(r.on.size / platforms.length) * 100}%` }} />
                    </div>
                    <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">
                      {r.on.size} of {platforms.length}
                    </span>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function Integrations({ d }: { d: ProductDetail }) {
  const byIntegration = useMemo(() => {
    const m = new Map<number, UseCase[]>();
    for (const u of d.use_cases) m.set(u.integration_id, [...(m.get(u.integration_id) ?? []), u]);
    return m;
  }, [d]);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Integrations</CardTitle>
        <CardDescription>Select one to see its endpoints, mappings, error handling and evidence.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table className="table-fixed">
          <TableHeader>
            <TableRow>
              <TableHead className="w-[18%]">Platform</TableHead>
              <TableHead className="w-[26%]">Integration</TableHead>
              <TableHead>Use cases</TableHead>
              <TableHead className="w-28">Read</TableHead>
              <TableHead className="w-24">Version</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {d.integrations.map((i) => {
              const ucs = byIntegration.get(i.integration_id) ?? [];
              const cats = [...new Set(ucs.map((u) => u.category).filter((c): c is Category => c !== null))];
              return (
                <TableRow key={i.integration_id}>
                  <TableCell className="whitespace-normal">
                    <PlatformChip platform={i.platform} short />
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    <Link to={`/integrations?open=${i.integration_id}`} className="font-medium hover:underline">
                      {i.name}
                    </Link>
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    {ucs.length ? (
                      <>
                        <div className="flex flex-wrap gap-1">
                          {cats.map((c) => (
                            <CategoryBadge key={c} category={c} />
                          ))}
                        </div>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {ucs
                            .slice(0, 6)
                            .map((u) => u.name)
                            .join(", ")}
                          {ucs.length > 6 && `, and ${ucs.length - 6} more`}
                        </div>
                      </>
                    ) : (
                      <span className="text-xs text-muted-foreground">None found yet</span>
                    )}
                  </TableCell>
                  <TableCell className="text-xs whitespace-normal">{i.layer === "deep" ? "Fully read" : "Listing only"}</TableCell>
                  <TableCell className="font-mono text-xs">{i.version ?? "Unknown"}</TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

const ACCESS: Record<string, string> = {
  free_trial: "Free or trial",
  nfr: "Not for resale",
  base: "Any paid plan",
  licensed: "Paid licence",
  add_on: "Add-on",
  enterprise_only: "Enterprise only",
  unknown: "Not stated",
};
const BASIS: Record<string, string> = {
  doc_statement: "Vendor page says so",
  scope_match: "Its permissions are licensed features",
  unknown: "Not on the vendor's pages",
};

function YesNo({ value }: { value: string | null }) {
  if (value === "yes") return <span>Yes</span>;
  if (value === "no") return <span>No</span>;
  return <span className="text-muted-foreground">Unknown</span>;
}

function Licensing({ d }: { d: ProductDetail }) {
  const tiers = d.licence.filter((l) => l.kind === "tier");
  const features = d.licence.filter((l) => l.kind === "feature");
  const needs = d.licence
    .filter((l) => l.kind === "requirement")
    .sort((a, b) => Number(a.basis === "unknown") - Number(b.basis === "unknown") || (a.name ?? "").localeCompare(b.name ?? ""));
  const stated = needs.filter((l) => l.basis !== "unknown").length;
  const cite = (l: ProductDetail["licence"][number]) => (l.evidence_id ? d.evidence[String(l.evidence_id)] : undefined);
  if (!d.licence.length)
    return (
      <Empty icon={KeyRound} title="No licence pages read yet">
        Editions, free trials and what each use case needs come from {d.product}'s own pricing and permission pages. None are listed for
        this product in licensing_sources.yaml, so every licence answer is unknown.
      </Empty>
    );
  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader>
          <CardTitle>What each use case needs</CardTitle>
          <CardDescription>
            {stated
              ? `The vendor's pages settle ${plural(stated, "use case")} of ${needs.length}. The rest count as unknown in the priority score.`
              : `The vendor's pages say nothing about these ${plural(needs.length, "use case")}, so each counts as unknown in the priority score.`}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Use case</TableHead>
                <TableHead>Needs</TableHead>
                <TableHead>Edition</TableHead>
                <TableHead>How it is known</TableHead>
                <TableHead>Source</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {needs.map((l, n) => (
                <TableRow key={n} className={l.basis === "unknown" ? "text-muted-foreground" : undefined}>
                  <TableCell className="whitespace-normal">
                    <div className="font-medium text-foreground">{title(l.action ?? l.use_case_type ?? "unknown")}</div>
                    {l.notes && <div className="text-xs text-muted-foreground">{l.notes}</div>}
                  </TableCell>
                  <TableCell>
                    {l.basis === "unknown" ? (
                      "Not stated"
                    ) : (
                      <Badge variant={l.access === "free_trial" || l.access === "base" ? "secondary" : "outline"}>
                        {ACCESS[l.access ?? "unknown"] ?? l.access}
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell>{l.min_tier ?? "-"}</TableCell>
                  <TableCell className="whitespace-normal">{BASIS[l.basis ?? "unknown"]}</TableCell>
                  <TableCell>{l.basis === "unknown" ? <span className="text-xs">-</span> : <SourceButton evidence={cite(l)} />}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Editions</CardTitle>
            <CardDescription>Cheapest first, as the vendor names them.</CardDescription>
          </CardHeader>
          <CardContent>
            {tiers.length ? (
              <ol className="grid gap-1">
                {tiers.map((t, n) => (
                  <li key={n} className="flex items-center gap-3 rounded-md px-2 py-1.5 hover:bg-muted/50">
                    <span className="w-5 text-right font-mono text-xs text-muted-foreground tabular-nums">{t.tier_rank}</span>
                    <span className="min-w-0 flex-1 font-medium">{t.name}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">{ACCESS[t.tier_kind ?? ""] ?? t.tier_kind}</span>
                    <SourceButton evidence={cite(t)} />
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-sm text-muted-foreground">The pages name no editions.</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Features by edition</CardTitle>
            <CardDescription>Capabilities and API access whose edition the pages state.</CardDescription>
          </CardHeader>
          <CardContent>
            {features.length ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Feature</TableHead>
                    <TableHead>Cheapest edition</TableHead>
                    <TableHead>Free or trial</TableHead>
                    <TableHead>Source</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {features.map((f, n) => (
                    <TableRow key={n}>
                      <TableCell className="font-medium whitespace-normal">{f.name}</TableCell>
                      <TableCell className="whitespace-normal">
                        {f.min_tier ?? <span className="text-muted-foreground">Not stated</span>}
                      </TableCell>
                      <TableCell>
                        <YesNo value={f.free_trial} />
                      </TableCell>
                      <TableCell>
                        <SourceButton evidence={cite(f)} />
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <p className="text-sm text-muted-foreground">The pages state no features by edition.</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

const SOURCE: Record<string, string> = {
  changelog: "Changelog",
  git: "File added (Git)",
  package: "Package date",
  inferred: "Inferred",
};
const SOURCE_HELP: Record<string, string> = {
  changelog: "The oldest changelog or release-note entry that names this use case.",
  git: "No changelog entry names it, so this is the date its file was first added to the repository.",
  inferred: "Nothing names it, so this is the integration's oldest changelog entry.",
};

function Timeline({ d }: { d: ProductDetail }) {
  const open = useOpenSource();
  const dated = d.use_cases
    .filter((u) => u.date_added)
    .sort((a, b) => a.date_added!.localeCompare(b.date_added!) || a.platform.localeCompare(b.platform));
  if (!dated.length)
    return (
      <Empty icon={History} title="No release dates read yet">
        Dates come from changelogs, release notes and Git history, read at ingest. None of {d.product}'s use cases has a date yet.
      </Empty>
    );
  const years = dated.map((u) => Number(u.date_added!.slice(0, 4)));
  const y0 = Math.min(...years);
  const y1 = Math.max(...years) + 1;
  const at = (iso: string) => {
    const [y, m, day] = iso.split("-").map(Number);
    return ((y - y0 + (m - 1 + day / 31) / 12) / (y1 - y0)) * 100;
  };
  const platforms = [...new Set(dated.map((u) => u.platform))].sort();
  const firstOf = new Map<string, number>();
  for (const u of dated) {
    const key = `${u.type}/${u.action ?? ""}`;
    if (!firstOf.has(key)) firstOf.set(key, u.use_case_id);
  }
  const evidenceOf = (u: UseCase) => d.evidence[String(u.date_evidence_id ?? u.evidence_id)];
  const undated = d.use_cases.length - dated.length;
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>When {d.product} use cases arrived on each platform</CardTitle>
          <CardDescription>
            {plural(dated.length, "dated use case")}
            {undated ? `, ${undated} without a date` : ""}. Select a dot to see where its date comes from.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {platforms.map((p) => (
            <div key={p} className="grid grid-cols-[7rem_1fr] items-center gap-3">
              <span className="truncate text-sm">
                <PlatformChip platform={p} short />
              </span>
              <div className="relative h-7 rounded-md bg-muted/60">
                {dated
                  .filter((u) => u.platform === p)
                  .map((u) => {
                    const ev = evidenceOf(u);
                    return (
                      <button
                        key={u.use_case_id}
                        type="button"
                        disabled={!ev}
                        onClick={() => ev && open(fromEvidence(ev))}
                        title={`${u.name}, ${u.version_added ? `v${u.version_added}, ` : ""}${u.date_added}`}
                        aria-label={`${u.name}, added ${u.date_added}. Open the source`}
                        className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card transition-transform hover:scale-150 focus-visible:scale-150 focus-visible:outline-none"
                        style={{
                          left: `${at(u.date_added!)}%`,
                          background: u.category ? categoryColour(u.category) : "var(--muted-foreground)",
                        }}
                      />
                    );
                  })}
              </div>
            </div>
          ))}
          <div className="grid grid-cols-[7rem_1fr] gap-3">
            <span />
            <div className="relative h-4 text-xs text-muted-foreground">
              {Array.from({ length: y1 - y0 + 1 }, (_, k) => (
                <span key={k} className="absolute -translate-x-1/2" style={{ left: `${(k / (y1 - y0)) * 100}%` }}>
                  {y1 - y0 > 6 && k % 2 ? "" : y0 + k}
                </span>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>In order</CardTitle>
          <CardDescription>Earliest first. Each date says where it comes from.</CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="relative ml-2 border-l pl-6">
            {dated.map((u) => (
              <li key={u.use_case_id} className="relative pb-5 last:pb-0">
                <span
                  className="absolute top-1.5 -left-[31px] size-2.5 rounded-full ring-4 ring-card"
                  style={{ background: u.category ? categoryColour(u.category) : "var(--muted-foreground)" }}
                />
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{u.name}</span>
                  <PlatformChip platform={u.platform} short />
                  {firstOf.get(`${u.type}/${u.action ?? ""}`) === u.use_case_id && platforms.length > 1 && (
                    <Badge variant="secondary">First platform</Badge>
                  )}
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                  {u.version_added && <span>v{u.version_added}</span>}
                  <span>{u.date_added}</span>
                  {u.date_source && (
                    <span title={SOURCE_HELP[u.date_source]} className="underline decoration-dotted underline-offset-2">
                      {SOURCE[u.date_source] ?? u.date_source}
                    </span>
                  )}
                  <SourceButton evidence={evidenceOf(u)} />
                </div>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
    </div>
  );
}

function Bar({ label, value }: { label: string; value: number }) {
  return (
    <div className="grid grid-cols-[1.2rem_1fr_2.4rem] items-center gap-2 text-xs">
      <span className="font-medium text-muted-foreground">{label}</span>
      <div className="h-1.5 rounded-full bg-muted">
        <div className="h-1.5 rounded-full bg-primary" style={{ width: `${value * 100}%` }} />
      </div>
      <span className="text-right text-muted-foreground tabular-nums">{value.toFixed(2)}</span>
    </div>
  );
}

function Priority({ d }: { d: ProductDetail }) {
  if (!d.priorities.length)
    return (
      <Empty icon={Trophy} title="Not scored yet">
        Scores are computed after each ingest, or with atlas derive, from the use cases of {d.product}.
      </Empty>
    );
  const w = d.priorities[0].components.weights;
  const unknownLicence = d.priorities.every((p) => p.components.licence_basis === "unknown");
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[1fr_18rem]">
      <Card>
        <CardHeader>
          <CardTitle>Ranked use cases</CardTitle>
          <CardDescription>Top third of scores is P1, middle third P2, the rest P3.</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="divide-y">
            {d.priorities.map((p, i) => {
              const c = p.components;
              return (
                <li key={`${p.use_case_type}/${p.action}`} className="grid gap-3 py-3 md:grid-cols-[1fr_14rem]">
                  <div className="flex items-start gap-3">
                    <span className="mt-0.5 w-5 text-right text-sm text-muted-foreground tabular-nums">{i + 1}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={p.tier === "P1" ? "default" : p.tier === "P2" ? "secondary" : "outline"}>{p.tier}</Badge>
                        <span className="font-medium">{p.action ? title(p.action) : title(p.use_case_type)}</span>
                      </div>
                      {p.action && <div className="mt-0.5 text-xs text-muted-foreground">{words(p.use_case_type)}</div>}
                    </div>
                    <span className="text-xl font-semibold tabular-nums">{p.score.toFixed(2)}</span>
                  </div>
                  <div className="space-y-1">
                    <Bar label="C" value={c.C} />
                    <Bar label="M" value={c.M} />
                    <Bar label="L" value={c.L} />
                    <Bar label="D" value={c.D} />
                  </div>
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>How the score is made</CardTitle>
          <CardDescription>Weights from config/priority.yaml.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-xs text-muted-foreground">
          <div className="rounded-lg bg-muted p-3 font-mono leading-5 text-foreground">
            S = {w.coverage.toFixed(2)}C + {w.maturity.toFixed(2)}M + {w.licence.toFixed(2)}L + {w.depth.toFixed(2)}D
          </div>
          <p>
            <span className="font-medium text-foreground">Coverage</span>: share of the platforms with {d.product} that have it.
          </p>
          <p>
            <span className="font-medium text-foreground">Maturity</span>: 1 when it came with an integration's first version, 0 with its
            latest; 0.5 without a version.
          </p>
          <p>
            <span className="font-medium text-foreground">Licence access</span>: from the vendor's licence terms.
            {unknownLicence && " The vendor's pages settle none of these use cases, so each counts 0.5."}
          </p>
          <p>
            <span className="font-medium text-foreground">Depth</span>: endpoints, mappings and rows behind it, against the product's
            largest.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}

const TABS = [
  { value: "overview", label: "Overview", icon: LayoutDashboard },
  { value: "licensing", label: "Licensing", icon: KeyRound },
  { value: "timeline", label: "Timeline", icon: History },
  { value: "priority", label: "Priority", icon: Trophy },
];

export function Product() {
  const { name = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.value === params.get("tab")) ? params.get("tab")! : "overview";
  const q = useQuery({ queryKey: ["product", name], queryFn: () => getJson<ProductDetail>(`/products/${encodeURIComponent(name)}`) });
  const d = q.data;
  const rows = useMemo(() => (d ? rowsOf(d) : []), [d]);

  const back = (
    <Button variant="outline" size="sm" asChild>
      <Link to="/coverage">
        <ArrowLeft />
        Coverage
      </Link>
    </Button>
  );
  if (q.isPending)
    return (
      <div className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
        {back}
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-64" />
      </div>
    );
  if (q.isError || !d)
    return (
      <div className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
        {back}
        <Alert variant="destructive">
          <TriangleAlert />
          <AlertTitle>No such product</AlertTitle>
          <AlertDescription>{q.error?.message}</AlertDescription>
        </Alert>
      </div>
    );

  const on = [...new Set(d.integrations.map((i) => i.platform))];
  // A platform with nothing indexed yet is not a gap: whether it has the product is not known.
  const missing = d.indexed.filter((p) => !on.includes(p));
  const unknown = d.platforms.filter((p) => !d.indexed.includes(p));
  const p1 = d.priorities.filter((p) => p.tier === "P1").length;
  const types = new Set(d.use_cases.map((u) => u.type)).size;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-3">
        {back}
        <span className="text-sm text-muted-foreground">
          {[d.vendor && `Vendor: ${d.vendor}`, d.is_focus ? "Focus product" : "Indexed product"].filter(Boolean).join(", ")}
        </span>
      </div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-2xl font-semibold tracking-tight">{d.product}</h2>
          {d.aliases.length > 0 && <p className="mt-1 text-sm text-muted-foreground">Also indexed as {d.aliases.join(", ")}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" asChild>
            <Link to={`/?q=${encodeURIComponent(`Which use cases does ${d.product} have on each platform?`)}`}>
              <MessageSquare />
              Ask about it
            </Link>
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/brief?${new URLSearchParams({ product: d.product, platform: missing[0] ?? d.platforms[0] })}`}>
              <FileText />
              Build brief{missing[0] ? ` for ${shortName(missing[0])}` : ""}
            </Link>
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
        <Stat label="Integrations" value={d.integrations.length} note={`On ${plural(on.length, "platform")} of ${d.platforms.length}`} />
        <Stat label="Use cases" value={d.use_cases.length} note={plural(types, "use-case type")} />
        <Stat label="P1 use cases" value={d.priorities.length ? p1 : "Not scored"} />
        <Stat
          label="Not built on"
          value={missing.length}
          note={[
            missing.length ? missing.map(shortName).join(", ") : "Every indexed platform has it",
            unknown.length ? `${unknown.map(shortName).join(", ")} not indexed yet` : "",
          ]
            .filter(Boolean)
            .join(". ")}
        />
      </div>

      <Tabs value={tab} onValueChange={(v) => setParams(v === "overview" ? {} : { tab: v }, { replace: true })}>
        <TabsList>
          {TABS.map((t) => (
            <TabsTrigger key={t.value} value={t.value}>
              <t.icon className="hidden sm:block" />
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="overview" className="mt-4 space-y-5">
          {rows.length ? (
            <Matrix d={d} rows={rows} platforms={on} />
          ) : (
            <Empty icon={LayoutDashboard} title="No use cases read yet">
              Its integrations were only read from their listings. Deep-parse one to see what it does.
            </Empty>
          )}
          <Integrations d={d} />
        </TabsContent>
        <TabsContent value="licensing" className="mt-4">
          <Licensing d={d} />
        </TabsContent>
        <TabsContent value="timeline" className="mt-4">
          <Timeline d={d} />
        </TabsContent>
        <TabsContent value="priority" className="mt-4">
          <Priority d={d} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
