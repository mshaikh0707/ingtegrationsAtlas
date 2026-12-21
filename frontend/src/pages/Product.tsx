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
import { CategoryBadge, PlatformChip, PlatformDot, shortName } from "@/components/platform";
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

function Licensing({ d }: { d: ProductDetail }) {
  if (!d.licence.length)
    return (
      <Empty icon={KeyRound} title="No licence facts indexed yet">
        Editions, free trial and NFR terms come from {d.product}'s public pricing and permission pages. None have been ingested for this
        product, so every licence answer is unknown.
      </Empty>
    );
  return (
    <Card>
      <CardHeader>
        <CardTitle>Licence facts</CardTitle>
        <CardDescription>From the vendor's own pages. Select a source to see the cited text.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>What</TableHead>
              <TableHead>Minimum tier</TableHead>
              <TableHead>Free trial</TableHead>
              <TableHead>NFR</TableHead>
              <TableHead>Access</TableHead>
              <TableHead>Source</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {d.licence.map((l, n) => (
              <TableRow key={n}>
                <TableCell className="font-medium whitespace-normal">
                  {l.name ? words(l.name) : l.use_case_type ? title(l.use_case_type) : "Unknown"}
                </TableCell>
                <TableCell>{l.min_tier ?? "Unknown"}</TableCell>
                <TableCell>{l.free_trial ?? "Unknown"}</TableCell>
                <TableCell>{l.nfr ?? "Unknown"}</TableCell>
                <TableCell>{l.access ?? l.licensed ?? "Unknown"}</TableCell>
                <TableCell>
                  <SourceButton evidence={l.evidence_id ? d.evidence[String(l.evidence_id)] : undefined} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function Timeline({ d }: { d: ProductDetail }) {
  const dated = d.use_cases
    .filter((u) => u.date_added || u.version_added)
    .sort((a, b) => (a.date_added ?? "").localeCompare(b.date_added ?? ""));
  if (!dated.length)
    return (
      <Empty icon={History} title="No release dates read yet">
        Dates come from changelogs and release notes, which are read when an integration is deep-parsed. None of {d.product}'s use cases has
        a date yet.
      </Empty>
    );
  return (
    <Card>
      <CardHeader>
        <CardTitle>In order</CardTitle>
        <CardDescription>Earliest first, from changelogs and release notes.</CardDescription>
      </CardHeader>
      <CardContent>
        <ol className="relative ml-2 border-l pl-6">
          {dated.map((u) => (
            <li key={u.use_case_id} className="relative pb-5 last:pb-0">
              <span className="absolute top-1.5 -left-[31px] size-2.5 rounded-full bg-primary ring-4 ring-card" />
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{u.name}</span>
                <PlatformChip platform={u.platform} short />
                {u.date_source === "inferred" && <Badge variant="outline">Inferred</Badge>}
              </div>
              <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                {u.version_added && <span>v{u.version_added}</span>}
                {u.date_added && <span>{u.date_added}</span>}
                <SourceButton evidence={u.evidence_id ? d.evidence[String(u.evidence_id)] : undefined} />
              </div>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

function Priority({ d }: { d: ProductDetail }) {
  if (!d.priorities.length)
    return (
      <Empty icon={Trophy} title="Not scored yet">
        Scores combine how many platforms have a use case, how early it appeared, licence access and depth. They are computed once release
        dates and licence facts are indexed for {d.product}.
      </Empty>
    );
  return (
    <Card>
      <CardHeader>
        <CardTitle>Ranked use cases</CardTitle>
        <CardDescription>Top third of scores is P1, middle third P2, the rest P3.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {d.priorities.map((p) => (
            <li key={`${p.use_case_type}/${p.action}`} className="flex items-center gap-3 py-2.5">
              <Badge variant={p.tier === "P1" ? "default" : p.tier === "P2" ? "secondary" : "outline"}>{p.tier}</Badge>
              <span className="flex-1 font-medium">{p.action ? title(p.action) : title(p.use_case_type)}</span>
              <span className="text-lg font-semibold tabular-nums">{p.score.toFixed(2)}</span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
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
