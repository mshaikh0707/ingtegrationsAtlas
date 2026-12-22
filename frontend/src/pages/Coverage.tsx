import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Boxes, ExternalLink, FileText, Layers, MessageSquare, Package, Plus, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getJson, sourceHref } from "@/api/client";
import { CATEGORIES, type Category, type CoverageCell, type CoverageResponse, type IntegrationList, type Stats } from "@/api/types";
import { CATEGORY_ICON, CategoryBadge, PlatformChip, PlatformDot, platformColour, shortName } from "@/components/platform";
import { StatCard, StatGrid } from "@/components/stat-card";
import { productPath } from "@/paths";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { count, plural } from "@/format";

const SHOWN = 200; // product rows drawn at once

type Picked = { product: string; platform: string };
type Gap = { have: Category | "any"; missing: Category | "none" };

function Choice<T extends string>(props: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-muted-foreground">{props.label}</span>
      <Select value={props.value} onValueChange={(v) => props.onChange(v as T)}>
        <SelectTrigger size="sm" className="min-w-36">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {props.options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </label>
  );
}

function IntegrationsSheet({ picked, onClose }: { picked: Picked | null; onClose: () => void }) {
  const rows = useQuery({
    queryKey: ["integrations", picked],
    queryFn: () => getJson<IntegrationList>("/integrations", { ...picked, limit: 500 }),
    enabled: picked !== null,
  });
  return (
    <Sheet open={picked !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full gap-0 overflow-y-auto sm:max-w-xl">
        {picked && (
          <>
            <SheetHeader className="border-b">
              <SheetTitle>
                <Link to={productPath(picked.product)} className="hover:underline">
                  {picked.product}
                </Link>{" "}
                on {picked.platform}
              </SheetTitle>
              <SheetDescription>
                {rows.data ? plural(rows.data.total, "integration") : "The integrations behind this cell"}
              </SheetDescription>
            </SheetHeader>
            <div className="space-y-3 p-4">
              {rows.isPending && <p className="text-muted-foreground">Loading…</p>}
              {rows.isError && <p className="text-destructive">{rows.error.message}</p>}
              {rows.data?.rows.map((r) => (
                <Card key={r.integration_id} size="sm" className="px-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <Link to={`/integrations?open=${r.integration_id}`} className="font-medium hover:underline">
                        {r.name}
                      </Link>
                      <div className="text-xs text-muted-foreground">
                        {r.version ? `Version ${r.version}` : "Version unknown"}, {plural(r.use_cases, "use case")},{" "}
                        {r.layer === "deep" ? "fully read" : "read from its listing"}
                      </div>
                    </div>
                    <Button variant="outline" size="sm" asChild>
                      <a href={sourceHref(r.url)} target="_blank" rel="noreferrer">
                        <ExternalLink />
                        Source
                      </a>
                    </Button>
                  </div>
                  {r.categories.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {r.categories.map((c) => (
                        <CategoryBadge key={c} category={c} />
                      ))}
                    </div>
                  )}
                </Card>
              ))}
              <div className="mt-2 flex flex-wrap gap-2">
                <Button asChild variant={rows.data?.total ? "default" : "outline"}>
                  <Link to={`/ask?q=${encodeURIComponent(`What does ${picked.product} do on ${picked.platform}, and which version?`)}`}>
                    <MessageSquare />
                    Ask about {picked.product} on {shortName(picked.platform)}
                  </Link>
                </Button>
                <Button asChild variant={rows.data?.total ? "outline" : "default"}>
                  <Link to={`/brief?${new URLSearchParams({ product: picked.product, platform: picked.platform })}`}>
                    <FileText />
                    Build brief
                  </Link>
                </Button>
              </div>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

/** Use cases in one product-platform cell, summed over its categories. */
function useCases(cells: CoverageCell[]): number {
  return cells.reduce((n, c) => n + c.use_cases, 0);
}

export function Coverage() {
  const [focusOnly, setFocusOnly] = useState(true);
  const [gap, setGap] = useState<Gap>({ have: "any", missing: "none" });
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<Picked | null>(null);

  const stats = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("/stats") });
  const coverage = useQuery({
    queryKey: ["coverage", focusOnly],
    queryFn: () => getJson<CoverageResponse>("/coverage", { focus_only: focusOnly }),
  });
  const focus = useQuery({
    queryKey: ["coverage", true],
    queryFn: () => getJson<CoverageResponse>("/coverage", { focus_only: true }),
  });

  const view = useMemo(() => {
    if (!coverage.data) return null;
    const { cells, platforms, products } = coverage.data;
    const at = new Map<string, CoverageCell[]>();
    const has = new Map<string, Set<Category | null>>();
    for (const c of cells) {
      const key = `${c.product}\u0000${c.platform}`;
      at.set(key, [...(at.get(key) ?? []), c]);
      has.set(c.product, (has.get(c.product) ?? new Set()).add(c.category));
    }
    const needle = search.trim().toLowerCase();
    const rows = products.filter((p) => {
      const mine = has.get(p) ?? new Set();
      if (gap.have !== "any" && !mine.has(gap.have)) return false;
      if (gap.missing !== "none" && mine.has(gap.missing)) return false;
      return !needle || p.toLowerCase().includes(needle);
    });
    return { at, has, platforms, rows };
  }, [coverage.data, gap, search]);

  // Focus products with SIEM coverage and no SOAR coverage on any platform.
  const gaps = useMemo(() => {
    const cells = focus.data?.cells ?? [];
    const by = new Map<string, { cats: Set<Category | null>; platforms: Set<string> }>();
    for (const c of cells) {
      const e = by.get(c.product) ?? { cats: new Set(), platforms: new Set() };
      e.cats.add(c.category);
      e.platforms.add(c.platform);
      by.set(c.product, e);
    }
    return [...by.entries()].filter(([, e]) => e.cats.has("SIEM") && !e.cats.has("SOAR"));
  }, [focus.data]);

  const s = stats.data;
  const totals = coverage.data?.totals ?? {};
  const most = Math.max(1, ...Object.values(s?.by_platform ?? {}));
  const mappings = s ? Object.values(s.field_mappings).reduce((a, b) => a + b, 0) : 0;
  const categories = (none: string) => [
    { value: none, label: none === "any" ? "Any category" : "No condition" },
    ...CATEGORIES.map((c) => ({ value: c, label: c })),
  ];

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <StatGrid>
        <StatCard label="Integrations indexed" value={s ? count(s.integrations) : "…"} icon={Boxes}>
          {s && (
            <div className="flex flex-wrap gap-1">
              {CATEGORIES.map((c) => (
                <CategoryBadge key={c} category={c} count={s.by_category[c]} />
              ))}
            </div>
          )}
        </StatCard>
        <StatCard
          label="Platforms"
          value={s ? `${s.platforms.filter((p) => s.by_platform[p]).length} of ${s.platforms.length}` : "…"}
          icon={Layers}
        >
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
            {s?.platforms.map((p) => (
              <span key={p} className={s.by_platform[p] ? "" : "text-muted-foreground"}>
                <PlatformChip platform={p} short />
              </span>
            ))}
          </div>
        </StatCard>
        <StatCard label="Distinct products" value={s ? count(s.products) : "…"} icon={Package}>
          {s && <p className="text-xs text-muted-foreground">{s.focus_products} focus products</p>}
        </StatCard>
        <StatCard label="Field mappings" value={s ? count(mappings) : "…"} icon={ArrowLeftRight}>
          {s && (
            <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
              {Object.entries(s.field_mappings).map(([p, n]) => (
                <span key={p} className="inline-flex items-center gap-1.5">
                  <PlatformDot platform={p} />
                  {count(n)}
                </span>
              ))}
            </div>
          )}
        </StatCard>
      </StatGrid>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Integrations by platform</CardTitle>
            <CardDescription>Configured platforms, indexed or not</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {s?.platforms.map((p) => (
              <div key={p}>
                <div className="mb-1.5 flex justify-between text-sm">
                  <PlatformChip platform={p} />
                  <span className="text-muted-foreground tabular-nums">
                    {s.by_platform[p] ? count(s.by_platform[p]) : "Not indexed yet"}
                  </span>
                </div>
                <div className="h-2.5 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${((s.by_platform[p] ?? 0) / most) * 100}%`, background: platformColour(p) }}
                  />
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Coverage gaps</CardTitle>
            <CardDescription>
              {focus.data
                ? `${plural(gaps.length, "focus product")} with SIEM coverage and no SOAR integration on any indexed platform`
                : "Focus products with SIEM coverage and no SOAR integration"}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {gaps.length === 0 && focus.data && <p className="text-muted-foreground">Every focus product has SOAR coverage.</p>}
            <ul className="divide-y">
              {gaps.map(([product, e]) => (
                <li key={product} className="flex items-center justify-between gap-3 py-2.5">
                  <div>
                    <Link to={productPath(product)} className="font-medium hover:underline">
                      {product}
                    </Link>
                    <div className="text-xs text-muted-foreground">SIEM on {[...e.platforms].map(shortName).join(", ")}</div>
                  </div>
                  <span className="flex gap-1">
                    {[...e.platforms].map((p) => (
                      <PlatformDot key={p} platform={p} />
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Products by platform</CardTitle>
          <CardDescription>Use cases per product and platform. Select a cell to list its integrations.</CardDescription>
          <CardAction className="hidden flex-wrap gap-2 md:flex">
            {CATEGORIES.map((c) => (
              <CategoryBadge key={c} category={c} />
            ))}
          </CardAction>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <label htmlFor="product-search" className="sr-only">
                Find a product
              </label>
              <Input
                id="product-search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Find a product"
                className="pl-8"
              />
            </div>
            <Choice
              label="Products"
              value={focusOnly ? "focus" : "all"}
              options={[
                { value: "focus", label: "Focus products" },
                { value: "all", label: "All products" },
              ]}
              onChange={(v) => setFocusOnly(v === "focus")}
            />
            <Choice
              label="With"
              value={gap.have}
              options={categories("any") as { value: Gap["have"]; label: string }[]}
              onChange={(have) => setGap({ ...gap, have })}
            />
            <Choice
              label="Without"
              value={gap.missing}
              options={categories("none") as { value: Gap["missing"]; label: string }[]}
              onChange={(missing) => setGap({ ...gap, missing })}
            />
            <Button variant="outline" size="sm" onClick={() => setGap({ have: "SIEM", missing: "SOAR" })}>
              SIEM but no SOAR
            </Button>
            {(gap.have !== "any" || gap.missing !== "none") && (
              <Button variant="ghost" size="sm" onClick={() => setGap({ have: "any", missing: "none" })}>
                Clear filters
              </Button>
            )}
          </div>

          {coverage.isPending && <p className="text-muted-foreground">Loading coverage…</p>}
          {coverage.isError && <p className="text-destructive">{coverage.error.message}</p>}
          {view && (
            <>
              <p className="text-xs text-muted-foreground">
                {view.rows.length === 0
                  ? "No product matches these filters."
                  : view.rows.length > SHOWN
                    ? `Showing ${SHOWN} of ${count(view.rows.length)} products. Find one by name to narrow the list.`
                    : plural(view.rows.length, "product")}
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b">
                      <th className="sticky left-0 h-10 bg-card px-3 text-left text-xs font-medium whitespace-nowrap text-muted-foreground">
                        Product
                      </th>
                      {view.platforms.map((p) => (
                        <th key={p} className="h-10 px-3 text-center text-xs font-medium whitespace-nowrap text-muted-foreground">
                          <span className="inline-flex items-center gap-1.5">
                            <PlatformDot platform={p} />
                            {shortName(p)}
                          </span>
                          {!totals[p] && <span className="block text-[11px] font-normal text-warning">Not indexed yet</span>}
                        </th>
                      ))}
                      <th className="h-10 px-3 text-left text-xs font-medium text-muted-foreground">Categories</th>
                    </tr>
                  </thead>
                  <tbody>
                    {view.rows.slice(0, SHOWN).map((product) => {
                      const cats = [...(view.has.get(product) ?? [])].filter((c): c is Category => c !== null);
                      return (
                        <tr key={product} className="border-b last:border-0 hover:bg-muted/50">
                          <td className="sticky left-0 bg-card px-3 py-2.5 font-medium whitespace-nowrap">
                            <Link to={productPath(product)} className="hover:underline">
                              {product}
                            </Link>
                          </td>
                          {view.platforms.map((platform) => {
                            const cells = view.at.get(`${product}\u0000${platform}`) ?? [];
                            const n = useCases(cells);
                            const integrations = Math.max(0, ...cells.map((c) => c.integrations));
                            return (
                              <td key={platform} className={`px-3 py-2.5 text-center ${totals[platform] ? "" : "bg-muted/40"}`}>
                                {cells.length ? (
                                  <button
                                    type="button"
                                    onClick={() => setPicked({ product, platform })}
                                    className="inline-flex size-8 items-center justify-center rounded-md text-xs font-semibold tabular-nums hover:ring-2 hover:ring-ring"
                                    style={{ background: `color-mix(in srgb, ${platformColour(platform)} 16%, transparent)` }}
                                    aria-label={`${product} on ${platform}: ${plural(n, "use case")}, ${plural(integrations, "integration")}`}
                                    title={`${plural(n, "use case")}, ${plural(integrations, "integration")}`}
                                  >
                                    {n}
                                  </button>
                                ) : totals[platform] ? (
                                  <Link
                                    to={`/brief?${new URLSearchParams({ product, platform })}`}
                                    className="group inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                                    aria-label={`None. Build a brief for ${product} on ${platform}`}
                                    title={`None yet. Build a brief for ${product} on ${platform}`}
                                  >
                                    <span className="group-hover:hidden group-focus-visible:hidden">·</span>
                                    <Plus className="hidden size-4 group-hover:block group-focus-visible:block" />
                                  </Link>
                                ) : (
                                  <span className="text-muted-foreground" aria-label="none">
                                    ·
                                  </span>
                                )}
                              </td>
                            );
                          })}
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-1">
                              {cats.map((c) => {
                                const Icon = CATEGORY_ICON[c];
                                return (
                                  <span key={c} title={c} role="img" aria-label={c} className="text-muted-foreground">
                                    <Icon className="size-4" />
                                  </span>
                                );
                              })}
                              {!cats.includes("SOAR") && (
                                <Badge variant="outline" className="ml-1 text-muted-foreground">
                                  no SOAR
                                </Badge>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <IntegrationsSheet picked={picked} onClose={() => setPicked(null)} />
    </div>
  );
}
