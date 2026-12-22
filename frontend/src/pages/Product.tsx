import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Check,
  CircleCheck,
  CircleHelp,
  CircleX,
  ExternalLink,
  FileSearch,
  FileText,
  Globe,
  Handshake,
  History,
  KeyRound,
  LayoutDashboard,
  MessageSquare,
  RotateCcw,
  Timer,
  Trophy,
  TriangleAlert,
  Waypoints,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";
import { getJson } from "@/api/client";
import type { Category, Evidence, ProductDetail } from "@/api/types";
import { fromEvidence, useOpenSource } from "@/components/evidence";
import { CATEGORY_ICON, CategoryBadge, PlatformChip, PlatformDot, platformColour, shortName } from "@/components/platform";
import { StatCard, StatGrid } from "@/components/stat-card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { plural } from "@/format";
import { type ProductFrom, productMapPath } from "@/paths";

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

/** A use case's category as a small icon: the ring around it has the platform's colour. */
function CategoryMark({ category }: { category: Category | null }) {
  const Icon = category ? CATEGORY_ICON[category] : CircleHelp;
  return <Icon className="size-2.5" aria-hidden="true" />;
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

/** The dearest edition any of an integration's use cases needs, and whether a trial runs them all. */
function HighestTier({ d, ucs }: { d: ProductDetail; ucs: UseCase[] }) {
  const needs = ucs.map((u) => needOf(d, u.type, u.action));
  if (!ucs.length || needs.some((l) => !l || !settled(l))) return <span className="text-muted-foreground">Unknown</span>;
  const known = needs as Lic[];
  const rank = (l: Lic) => l.tier_rank ?? (l.access === "free_trial" ? 0 : 50);
  const top = known.reduce((a, b) => (rank(b) > rank(a) ? b : a));
  const trial = known.every((l) => l.access === "free_trial");
  return (
    <span>
      {top.min_tier ?? ACCESS[top.access ?? "unknown"]}
      {trial && <span className="text-xs text-success"> · trial ok</span>}
    </span>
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
              <TableHead className="w-40">Highest tier needed</TableHead>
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
                  <TableCell className="whitespace-normal">
                    <HighestTier d={d} ucs={ucs} />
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
  connector_doc: "An integration's docs say so",
  unknown: "Not on the vendor's pages",
};
const PAGE_KIND: Record<string, string> = {
  licence: "Editions and pricing",
  api_permissions: "API and permissions",
  other: "Product docs",
};
const savedOn = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

type Lic = ProductDetail["licence"][number];
const ucLabel = (l: { action: string | null; use_case_type?: string | null; type?: string | null }) =>
  title(l.action ?? l.use_case_type ?? l.type ?? "unknown");
const settled = (l: Lic) => l.basis !== "unknown" && !!l.access && l.access !== "unknown";
/** Whether a free or trial edition runs it: null when nobody says. */
const onTrial = (l: Lic) => (settled(l) ? l.access === "free_trial" : null);
/** Not-for-resale is only known when a page names it. */
const onNfr = (l: Lic) => (settled(l) && l.access === "nfr" ? true : null);
const same = (a: string | null, b: string | null) => (a ?? "").trim().toLowerCase() === (b ?? "").trim().toLowerCase();

/** The requirement that covers this use case: its own action's, else its type's. */
function needOf(d: ProductDetail, type: string, action: string | null): Lic | undefined {
  const needs = d.licence.filter((l) => l.kind === "requirement" && l.use_case_type === type);
  return needs.find((l) => (l.action ?? null) === (action ?? null)) ?? needs.find((l) => l.action === null);
}

function YesNo({ value }: { value: boolean | string | null }) {
  if (value === true || value === "yes")
    return (
      <span className="inline-flex items-center gap-1 text-success">
        <CircleCheck className="size-4" />
        Yes
      </span>
    );
  if (value === false || value === "no")
    return (
      <span className="inline-flex items-center gap-1 text-muted-foreground">
        <CircleX className="size-4" />
        No
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1 text-muted-foreground">
      <CircleHelp className="size-4" />
      Unknown
    </span>
  );
}

function UseCaseChips({ rows, none }: { rows: Lic[]; none: string }) {
  if (!rows.length) return <span className="text-xs text-muted-foreground">{none}</span>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {rows.map((r, n) => (
        <Badge key={n} variant="outline" className="font-normal">
          {ucLabel(r)}
        </Badge>
      ))}
    </div>
  );
}

function EditionCard({
  icon: Icon,
  name,
  editions,
  missing,
  rows,
  total,
  cite,
}: {
  icon: typeof Timer;
  name: string;
  editions: Lic[];
  missing: string;
  rows: Lic[];
  total: number;
  cite: (l: Lic) => Evidence | undefined;
}) {
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardDescription className="flex items-center gap-2 font-medium text-foreground">
          <Icon className="size-4 text-muted-foreground" />
          {name}
        </CardDescription>
        <CardTitle className="text-lg leading-snug">
          {editions.length ? editions.map((e) => e.name).join(", ") : <span className="text-muted-foreground">{missing}</span>}
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          Covers {rows.length} of {plural(total, "use case")}
        </p>
      </CardHeader>
      <CardContent className="flex flex-wrap items-end justify-between gap-3">
        <UseCaseChips rows={rows} none="None that the pages confirm" />
        {editions[0] && <SourceButton evidence={cite(editions[0])} />}
      </CardContent>
    </Card>
  );
}

function Licensing({ d }: { d: ProductDetail }) {
  const open = useOpenSource();
  const tiers = d.licence.filter((l) => l.kind === "tier").sort((a, b) => (a.tier_rank ?? 99) - (b.tier_rank ?? 99));
  const features = d.licence.filter((l) => l.kind === "feature");
  const needs = d.licence
    .filter((l) => l.kind === "requirement")
    .sort((a, b) => Number(!settled(a)) - Number(!settled(b)) || ucLabel(a).localeCompare(ucLabel(b)));
  const known = needs.filter(settled);
  const cite = (l: { evidence_id: number | null }) => (l.evidence_id ? d.evidence[String(l.evidence_id)] : undefined);
  const scopesOf = (l: Lic) => d.scopes.filter((s) => s.type === l.use_case_type && (l.action === null || (s.action ?? null) === l.action));
  // Use cases whose cheapest edition is a named tier; the rest are paid but unnamed, or unknown.
  const tierOf = (l: Lic) => tiers.find((t) => same(t.name, l.min_tier));
  const unnamed = known.filter((l) => !tierOf(l) && l.access !== "free_trial" && l.access !== "nfr");
  const unknown = needs.filter((l) => !settled(l));

  if (!d.licence.length && !d.licence_notes.length)
    return (
      <Empty icon={KeyRound} title="No licence pages read yet">
        Editions, free trials and what each use case needs come from {d.product}'s own pricing and permission pages. None are listed for
        this product in licensing_sources.yaml, so every licence answer is unknown.
      </Empty>
    );
  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted-foreground">
        Which edition each use case needs, from {d.product}'s public pages and the integrations' own docs.{" "}
        {needs.length
          ? `They settle ${known.length} of ${plural(needs.length, "use case")}; the rest show as unknown and count 0.5 in the priority score.`
          : "No use case has a licence answer yet."}
      </p>

      <div className="grid gap-4 md:grid-cols-2">
        <EditionCard
          icon={Timer}
          name="Free trial"
          editions={tiers.filter((t) => t.tier_kind === "free_trial")}
          missing="No free or trial edition on the vendor's pages"
          rows={needs.filter((l) => onTrial(l) === true)}
          total={needs.length}
          cite={cite}
        />
        <EditionCard
          icon={Handshake}
          name="NFR"
          editions={tiers.filter((t) => t.tier_kind === "nfr")}
          missing="The vendor's pages name no not-for-resale licence"
          rows={needs.filter((l) => onNfr(l) === true)}
          total={needs.length}
          cite={cite}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Licensed tiers</CardTitle>
          <CardDescription>Cheapest first, as the vendor names them, with the use cases each is the minimum for.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className={`grid gap-3 ${tiers.length < 3 ? "md:grid-cols-2" : "md:grid-cols-2 lg:grid-cols-3"}`}>
            {tiers.map((t, n) => {
              const rows = needs.filter((l) => tierOf(l) === t);
              return (
                <div key={n} className="flex flex-col gap-3 rounded-lg border p-4">
                  <div className="flex items-start gap-2">
                    <span className="flex size-5 shrink-0 items-center justify-center rounded bg-muted text-xs tabular-nums">
                      {(t.tier_rank ?? n) + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="leading-5 font-medium">{t.name}</div>
                      <div className="text-xs text-muted-foreground">{ACCESS[t.tier_kind ?? ""] ?? t.tier_kind}</div>
                    </div>
                    <span className="shrink-0 text-xs text-muted-foreground">{plural(rows.length, "use case")}</span>
                  </div>
                  <UseCaseChips rows={rows} none="No use case needs this tier as a minimum" />
                  <div className="mt-auto">
                    <SourceButton evidence={cite(t)} />
                  </div>
                </div>
              );
            })}
            {unnamed.length > 0 && (
              <div className="flex flex-col gap-3 rounded-lg border p-4">
                <div className="flex items-center gap-2 font-medium">
                  <KeyRound className="size-4 text-muted-foreground" />
                  Paid, edition not named
                </div>
                <UseCaseChips rows={unnamed} none="" />
              </div>
            )}
            {unknown.length > 0 && (
              <div className="flex flex-col gap-3 rounded-lg border border-dashed p-4">
                <div className="flex items-center gap-2 font-medium">
                  <CircleHelp className="size-4 text-muted-foreground" />
                  Unknown
                </div>
                <UseCaseChips rows={unknown} none="" />
              </div>
            )}
            {!tiers.length && !unnamed.length && !unknown.length && (
              <p className="text-sm text-muted-foreground">The pages name no editions.</p>
            )}
          </div>
        </CardContent>
      </Card>

      {needs.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Licence needed per use case</CardTitle>
            <CardDescription>Select a source to see the cited text. Unknown rows are last.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Use case</TableHead>
                  <TableHead>Minimum tier</TableHead>
                  <TableHead>Free trial</TableHead>
                  <TableHead>NFR</TableHead>
                  <TableHead>Scope</TableHead>
                  <TableHead>How it is known</TableHead>
                  <TableHead>Source</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {needs.map((l, n) => {
                  const scopes = scopesOf(l);
                  return (
                    <TableRow key={n} className={settled(l) ? undefined : "text-muted-foreground"}>
                      <TableCell className="whitespace-normal">
                        <div className="font-medium text-foreground">{ucLabel(l)}</div>
                        {l.notes && <div className="max-w-xs text-xs text-muted-foreground">{l.notes}</div>}
                      </TableCell>
                      <TableCell className="whitespace-normal">
                        {settled(l) ? (
                          <div className="flex flex-col items-start gap-1">
                            <span className="text-foreground">{l.min_tier ?? "Not named"}</span>
                            <Badge variant={l.access === "free_trial" || l.access === "base" ? "secondary" : "outline"}>
                              {ACCESS[l.access ?? "unknown"] ?? l.access}
                            </Badge>
                          </div>
                        ) : (
                          "Unknown"
                        )}
                      </TableCell>
                      <TableCell>
                        <YesNo value={onTrial(l)} />
                      </TableCell>
                      <TableCell>
                        <YesNo value={onNfr(l)} />
                      </TableCell>
                      <TableCell className="whitespace-normal">
                        {scopes.length ? (
                          <div className="flex flex-col items-start gap-1">
                            {scopes.slice(0, 3).map((s) => (
                              <code key={s.scope} className="font-mono text-xs text-foreground">
                                {s.scope}
                              </code>
                            ))}
                            {scopes.length > 3 && <span className="text-xs">and {scopes.length - 3} more</span>}
                          </div>
                        ) : (
                          <span className="text-xs whitespace-nowrap text-muted-foreground">None found</span>
                        )}
                      </TableCell>
                      <TableCell className="whitespace-normal">{BASIS[l.basis ?? "unknown"] ?? l.basis}</TableCell>
                      <TableCell>{settled(l) ? <SourceButton evidence={cite(l)} /> : <span className="text-xs">-</span>}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {d.licence_notes.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>What the integrations' docs say</CardTitle>
            <CardDescription>
              Sentences in connector docs that name a licence. They settle a use case only where the vendor's pages say nothing.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-[45%]">Statement</TableHead>
                  <TableHead>Integration</TableHead>
                  <TableHead>Use case</TableHead>
                  <TableHead>Needs</TableHead>
                  <TableHead>Source</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {d.licence_notes.map((n) => (
                  <TableRow key={n.note_id}>
                    <TableCell className="whitespace-normal">
                      <blockquote className="border-l-2 pl-3 text-sm italic">{n.statement}</blockquote>
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      <PlatformChip platform={n.platform} short />
                      <div className="mt-0.5 text-xs text-muted-foreground">{n.integration}</div>
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      {n.type ? ucLabel(n) : <span className="text-muted-foreground">Whole integration</span>}
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      <div className="flex flex-col items-start gap-1">
                        {n.tier && <span>{n.tier}</span>}
                        <Badge variant={n.access === "free_trial" ? "secondary" : "outline"}>{ACCESS[n.access] ?? n.access}</Badge>
                      </div>
                    </TableCell>
                    <TableCell>
                      <SourceButton evidence={cite(n)} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {features.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Features by edition</CardTitle>
            <CardDescription>Capabilities and API access whose edition the pages state.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Feature</TableHead>
                  <TableHead>Cheapest edition</TableHead>
                  <TableHead>Free trial</TableHead>
                  <TableHead>NFR</TableHead>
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
                      <YesNo value={f.nfr} />
                    </TableCell>
                    <TableCell>
                      <SourceButton evidence={cite(f)} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {d.licence_sources.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Vendor sources</CardTitle>
            <CardDescription>Saved at ingest and cited by URL, from licensing_sources.yaml.</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y">
              {d.licence_sources.map((s) => (
                <li key={s.url}>
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="-mx-2 flex items-center gap-3 rounded-md px-2 py-2.5 hover:bg-muted/50"
                  >
                    <Globe className="size-4 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium">{PAGE_KIND[s.kind] ?? s.kind}</span>
                      <span className="block truncate font-mono text-xs text-muted-foreground">{s.url}</span>
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {s.fetched ? `Saved ${savedOn.format(new Date(s.fetched))}` : "Not saved yet"}
                    </span>
                    <ExternalLink className="size-4 shrink-0 text-muted-foreground" />
                  </a>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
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
  const [only, setOnly] = useState("all");
  const all = d.use_cases
    .filter((u) => u.date_added)
    .sort((a, b) => a.date_added!.localeCompare(b.date_added!) || a.platform.localeCompare(b.platform));
  if (!all.length)
    return (
      <Empty icon={History} title="No release dates read yet">
        Dates come from changelogs, release notes and Git history, read at ingest. None of {d.product}'s use cases has a date yet.
      </Empty>
    );
  const years = all.map((u) => Number(u.date_added!.slice(0, 4)));
  const y0 = Math.min(...years);
  const y1 = Math.max(...years) + 1;
  const at = (iso: string) => {
    const [y, m, day] = iso.split("-").map(Number);
    return ((y - y0 + (m - 1 + day / 31) / 12) / (y1 - y0)) * 100;
  };
  const platforms = [...new Set(all.map((u) => u.platform))].sort();
  const dated = only === "all" ? all : all.filter((u) => u.platform === only);
  const categories = [...new Set(all.map((u) => u.category).filter((c): c is Category => c !== null))];
  const firstOf = new Map<string, number>();
  for (const u of all) {
    const key = `${u.type}/${u.action ?? ""}`;
    if (!firstOf.has(key)) firstOf.set(key, u.use_case_id);
  }
  const evidenceOf = (u: UseCase) => d.evidence[String(u.date_evidence_id ?? u.evidence_id)];
  const undated = d.use_cases.length - all.length;
  return (
    <div className="space-y-5">
      {platforms.length > 1 && (
        <Tabs value={only} onValueChange={setOnly}>
          <TabsList className="max-w-full overflow-x-auto">
            <TabsTrigger value="all">All platforms</TabsTrigger>
            {platforms.map((p) => (
              <TabsTrigger key={p} value={p}>
                <PlatformDot platform={p} />
                {shortName(p)}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      )}
      <Card>
        <CardHeader>
          <CardTitle>When {d.product} use cases arrived on each platform</CardTitle>
          <CardDescription>
            {plural(all.length, "dated use case")} across {plural(platforms.length, "platform")}
            {undated ? `, ${undated} without a date` : ""}. Select a mark to see where its date comes from.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {platforms.map((p) => (
            <div key={p} className={`grid grid-cols-[7rem_1fr] items-center gap-3 ${only !== "all" && only !== p ? "opacity-40" : ""}`}>
              <span className="truncate text-sm">
                <PlatformChip platform={p} short />
              </span>
              <div className="relative h-7 rounded-md bg-muted/60">
                {all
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
                        className="absolute top-1/2 flex size-5 items-center justify-center rounded-full border-2 bg-card -translate-x-1/2 -translate-y-1/2 transition-transform hover:z-10 hover:scale-125 focus-visible:z-10 focus-visible:scale-125 focus-visible:outline-none"
                        style={{
                          left: `${at(u.date_added!)}%`,
                          borderColor: platformColour(p),
                        }}
                      >
                        <CategoryMark category={u.category} />
                      </button>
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
          {categories.length > 0 && (
            <div className="flex flex-wrap gap-2 pt-2">
              {categories.map((c) => (
                <CategoryBadge key={c} category={c} />
              ))}
            </div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>In order</CardTitle>
          <CardDescription>
            Earliest first{only === "all" ? "" : ` on ${shortName(only)}`}. Each date says where it comes from.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="relative ml-2 border-l pl-6">
            {dated.map((u) => (
              <li key={u.use_case_id} className="relative pb-5 last:pb-0">
                <span
                  className="absolute top-0.5 -left-[35px] flex size-5 items-center justify-center rounded-full border-2 bg-card ring-4 ring-card"
                  style={{ borderColor: platformColour(u.platform) }}
                >
                  <CategoryMark category={u.category} />
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{u.name}</span>
                  <PlatformChip platform={u.platform} short />
                  {only === "all" && firstOf.get(`${u.type}/${u.action ?? ""}`) === u.use_case_id && platforms.length > 1 && (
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

type Weights = { coverage: number; maturity: number; licence: number; depth: number };
const PARTS: { key: keyof Weights; letter: "C" | "M" | "L" | "D"; label: string }[] = [
  { key: "coverage", letter: "C", label: "Coverage" },
  { key: "maturity", letter: "M", label: "Maturity" },
  { key: "licence", letter: "L", label: "Licence access" },
  { key: "depth", letter: "D", label: "Depth" },
];
// Tier cut-offs of config/priority.yaml: thirds, as derive/priority.py rounds them.
const P1_FRACTION = 0.3334;
const P2_FRACTION = 0.6667;

function Priority({ d }: { d: ProductDetail }) {
  const saved: Weights | undefined = d.priorities[0]?.components.weights as Weights | undefined;
  const [w, setW] = useState<Weights | null>(null);
  if (!d.priorities.length || !saved)
    return (
      <Empty icon={Trophy} title="Not scored yet">
        Scores are computed after each ingest, or with atlas derive, from the use cases of {d.product}.
      </Empty>
    );
  const weights = w ?? saved;
  const changed = w !== null && PARTS.some((p) => Math.abs(w[p.key] - saved[p.key]) > 1e-9);
  // Re-rank with the slider weights the way derive/priority.py does: by score, ties by coverage.
  const n = d.priorities.length;
  const cut1 = Math.ceil(Math.round(n * P1_FRACTION * 100) / 100);
  const cut2 = Math.ceil(Math.round(n * P2_FRACTION * 100) / 100);
  const ranked = d.priorities
    .map((p) => {
      const c = p.components;
      return { p, score: PARTS.reduce((s, x) => s + weights[x.key] * c[x.letter], 0) };
    })
    .sort((a, b) => b.score - a.score || b.p.components.C - a.p.components.C)
    .map((r, i) => ({ ...r, tier: changed ? (i < cut1 ? "P1" : i < cut2 ? "P2" : "P3") : r.p.tier }));
  const top = ranked.filter((r) => r.tier === "P1");
  const ucsOf = (type: string, action: string | null) =>
    d.use_cases.filter((u) => u.type === type && (action === null || u.action === action));
  const unknownLicence = d.priorities.every((p) => p.components.licence_basis === "unknown");
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Take to market first:{" "}
        <span className="font-medium text-foreground">
          {top.map((r) => (r.p.action ? title(r.p.action) : title(r.p.use_case_type))).join(", ") || "none"}
        </span>
        {changed && " (with your weights, not saved)"}
      </p>
      <div className="grid items-start gap-5 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader>
            <CardTitle>Ranked use cases</CardTitle>
            <CardDescription>Top third of scores is P1, middle third P2, the rest P3.</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y">
              {ranked.map(({ p, score, tier }, i) => {
                const c = p.components;
                const ucs = ucsOf(p.use_case_type, p.action);
                const pls = [...new Set(ucs.map((u) => u.platform))].sort();
                const first = ucs
                  .map((u) => u.date_added)
                  .filter((x): x is string => !!x)
                  .sort()[0];
                const category = ucs.find((u) => u.category)?.category ?? null;
                const need = needOf(d, p.use_case_type, p.action);
                return (
                  <li key={`${p.use_case_type}/${p.action}`} className="grid gap-3 py-3 md:grid-cols-[1fr_14rem]">
                    <div className="flex items-start gap-3">
                      <span className="mt-0.5 w-5 text-right text-sm text-muted-foreground tabular-nums">{i + 1}</span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant={tier === "P1" ? "default" : tier === "P2" ? "secondary" : "outline"}>{tier}</Badge>
                          <span className="font-medium">{p.action ? title(p.action) : title(p.use_case_type)}</span>
                          {category && <CategoryBadge category={category} />}
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                          {p.action && <span>{words(p.use_case_type)}</span>}
                          {pls.length > 0 && (
                            <span className="inline-flex items-center gap-1.5">
                              <span className="flex gap-1">
                                {pls.map((x) => (
                                  <PlatformDot key={x} platform={x} />
                                ))}
                              </span>
                              {plural(pls.length, "platform")}
                            </span>
                          )}
                          {first && <span>first seen {first.slice(0, 7)}</span>}
                          <span>
                            {need && settled(need)
                              ? `Needs ${need.min_tier ?? ACCESS[need.access ?? "unknown"]?.toLowerCase()}`
                              : "Licence unknown"}
                          </span>
                        </div>
                      </div>
                      <span className="text-xl font-semibold tabular-nums">{score.toFixed(2)}</span>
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
        <Card className="lg:sticky lg:top-4">
          <CardHeader className="flex flex-row items-start justify-between gap-3">
            <div className="space-y-1.5">
              <CardTitle>Score weights</CardTitle>
              <CardDescription>From config/priority.yaml. Drag to see the ranking change; nothing is saved.</CardDescription>
            </div>
            <Button variant="outline" size="sm" disabled={!changed} onClick={() => setW(null)}>
              <RotateCcw />
              Reset
            </Button>
          </CardHeader>
          <CardContent className="space-y-4">
            {PARTS.map((x) => (
              <div key={x.key}>
                <div className="mb-1 flex justify-between text-sm">
                  <label htmlFor={`w-${x.key}`}>
                    {x.letter} · {x.label}
                  </label>
                  <span className="text-muted-foreground tabular-nums">{weights[x.key].toFixed(2)}</span>
                </div>
                <input
                  id={`w-${x.key}`}
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={weights[x.key]}
                  onChange={(e) => setW({ ...weights, [x.key]: Number(e.target.value) })}
                  className="h-2 w-full cursor-pointer accent-primary"
                />
              </div>
            ))}
            <div className="rounded-lg bg-muted p-3 font-mono text-xs leading-5">
              S = {weights.coverage.toFixed(2)}C + {weights.maturity.toFixed(2)}M + {weights.licence.toFixed(2)}L +{" "}
              {weights.depth.toFixed(2)}D
            </div>
            <dl className="space-y-2 text-xs text-muted-foreground">
              <div>
                <dt className="inline font-medium text-foreground">Coverage</dt> share of the platforms with {d.product} that have it.
              </div>
              <div>
                <dt className="inline font-medium text-foreground">Maturity</dt> 1 when it came with an integration's first version, 0 with
                its latest; 0.5 without a version.
              </div>
              <div>
                <dt className="inline font-medium text-foreground">Licence access</dt> 1 free trial or any paid plan, 0.75 licensed, 0.4
                add-on, 0.2 enterprise only, 0.5 unknown.
                {unknownLicence && " Nothing settles these use cases yet, so each counts 0.5."}
              </div>
              <div>
                <dt className="inline font-medium text-foreground">Depth</dt> endpoints, mappings and rows behind it, against the product's
                largest.
              </div>
            </dl>
          </CardContent>
        </Card>
      </div>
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

  // Opened from a source's product list, it goes back there.
  const { state } = useLocation() as { state: { from?: ProductFrom } | null };
  const from = state?.from ?? { to: "/coverage", label: "Coverage" };
  const back = (
    <Button variant="outline" size="sm" asChild>
      <Link to={from.to}>
        <ArrowLeft />
        {from.label}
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
  const needs = d.licence.filter((l) => l.kind === "requirement");
  const trial = needs.filter((l) => onTrial(l) === true).length;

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
          {d.integrations.length > 0 && (
            <Button size="sm" asChild>
              <Link to={productMapPath(d.product)}>
                <Waypoints />
                Open architecture
              </Link>
            </Button>
          )}
          <Button variant="outline" size="sm" asChild>
            <Link to={`/ask?q=${encodeURIComponent(`Which use cases does ${d.product} have on each platform?`)}`}>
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

      <StatGrid className="lg:grid-cols-5 max-lg:[&>:last-child]:col-span-2">
        <StatCard
          label="Integrations"
          value={d.integrations.length}
          note={`On ${plural(on.length, "platform")} of ${d.platforms.length}`}
        />
        <StatCard label="Use cases" value={d.use_cases.length} note={plural(types, "use-case type")} />
        <StatCard label="P1 use cases" value={d.priorities.length ? p1 : "Not scored"} />
        <StatCard
          label="Not built on"
          value={missing.length}
          note={[
            missing.length ? missing.map(shortName).join(", ") : "Every indexed platform has it",
            unknown.length ? `${unknown.map(shortName).join(", ")} not indexed yet` : "",
          ]
            .filter(Boolean)
            .join(". ")}
        />
        <StatCard
          label="On free trial"
          value={needs.length ? `${trial} of ${needs.length}` : "Not known"}
          note={needs.length ? "Use cases a free or trial edition runs" : "No licence pages read yet"}
        />
      </StatGrid>

      <Tabs value={tab} onValueChange={(v) => setParams(v === "overview" ? {} : { tab: v }, { replace: true, state })}>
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
