import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, List, LoaderCircle, Search, X } from "lucide-react";
import { lazy, type ReactNode, Suspense, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getJson } from "@/api/client";
import { CATEGORIES, type Graph, type ProductGraph } from "@/api/types";
import { CATEGORY_ICON, PlatformDot, shortName } from "@/components/platform";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { count, listed, plural } from "@/format";
import { cn } from "@/lib/utils";
import { buildArchitecture } from "@/map/connect";
import { Ecosystem, type EcosystemHandle } from "@/map/Ecosystem";
import { layoutGraph } from "@/map/layout";
import { type Filters, fits, isFiltered, readable, readFilters, typesIn, useCases } from "@/map/model";
import { BoxPanel, PlatformPanel, ProductButton, ProductPanel } from "@/map/panels";
import { productMapPath } from "@/paths";

// The flow library loads only when an architecture is opened.
const Architecture = lazy(() => import("@/map/Architecture").then((m) => ({ default: m.Architecture })));

const LISTED = 60; // products in the side list before "Show more"

function Toggle({ on, onClick, title, children }: { on: boolean; onClick: () => void; title?: string; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      title={title}
      onClick={onClick}
      className={cn(
        "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2 text-sm font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
        on ? "bg-foreground text-background" : "text-foreground hover:bg-accent",
      )}
    >
      {children}
    </button>
  );
}

const Divider = () => <span aria-hidden="true" className="mx-0.5 h-5 w-px shrink-0 bg-border max-sm:hidden" />;

/** Type to find a product; choosing one goes to it. */
function Finder({ graph, onPick }: { graph: Graph; onPick: (product: string) => void }) {
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const words = useDeferredValue(typed.trim().toLowerCase());
  const found = useMemo(() => {
    if (!words) return [];
    return graph.products
      .filter((p) => p.product.toLowerCase().includes(words))
      .sort(
        (a, b) =>
          Number(b.product.toLowerCase().startsWith(words)) - Number(a.product.toLowerCase().startsWith(words)) ||
          Number(b.is_focus) - Number(a.is_focus) ||
          useCases(b) - useCases(a),
      )
      .slice(0, 8);
  }, [graph, words]);
  const pick = (name: string) => {
    onPick(name);
    setTyped("");
    setOpen(false);
  };
  return (
    <div className="relative w-full sm:w-40">
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
      <input
        value={typed}
        role="combobox"
        aria-expanded={open && found.length > 0}
        aria-controls="map-found"
        aria-activedescendant={open && found[at] ? `map-found-${at}` : undefined}
        aria-label="Find a product"
        placeholder="Find a product"
        className="h-8 w-full rounded-md bg-muted pr-2 pl-8 text-sm outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring"
        onChange={(e) => {
          setTyped(e.target.value);
          setAt(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
          if (!found.length) return;
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setAt((i) => (i + (e.key === "ArrowDown" ? 1 : -1) + found.length) % found.length);
          }
          if (e.key === "Enter") pick(found[at].product);
        }}
      />
      {open && words && (
        <div id="map-found" role="listbox" className="absolute top-10 left-0 z-30 w-72 rounded-lg border bg-popover p-1 shadow-lg">
          {found.map((p, i) => (
            <div
              key={p.product}
              id={`map-found-${i}`}
              role="option"
              aria-selected={i === at}
              // Before blur closes the list.
              onPointerDown={(e) => (e.preventDefault(), pick(p.product))}
              onPointerMove={() => setAt(i)}
              className={cn("flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-sm", i === at && "bg-accent")}
            >
              <span className="min-w-0 flex-1 truncate">{p.product}</span>
              {p.links.map((l) => (
                <PlatformDot key={l.platform} platform={l.platform} />
              ))}
            </div>
          ))}
          {!found.length && <div className="px-2.5 py-2 text-sm text-muted-foreground">No indexed product has that name.</div>}
        </div>
      )}
    </div>
  );
}

type Change = (key: string, value: string | null) => void;

function Toolbar({
  graph,
  filters,
  change,
  clear,
  onPick,
  product,
}: {
  graph: Graph;
  filters: Filters;
  change: Change;
  clear: () => void;
  onPick: (p: string) => void;
  product: boolean;
}) {
  const types = useMemo(() => typesIn(graph), [graph]);
  const indexed = graph.platforms.filter((p) => p.indexed).map((p) => p.platform);
  const flip = (platform: string) => {
    const next = filters.on.includes(platform) ? filters.on.filter((p) => p !== platform) : [...filters.on, platform];
    change("on", next.join(",") || null);
  };
  return (
    <div className="flex flex-wrap items-center gap-1 border-b bg-card px-3 py-2">
      <Finder graph={graph} onPick={onPick} />
      <Divider />
      {indexed.map((p) => (
        <Toggle key={p} on={filters.on.includes(p)} onClick={() => flip(p)} title={product ? `Show ${p}` : `Only products on ${p}`}>
          <PlatformDot platform={p} />
          {shortName(p)}
        </Toggle>
      ))}
      <Divider />
      <Select value={filters.category ?? "any"} onValueChange={(v) => change("category", v === "any" ? null : v)}>
        <SelectTrigger size="sm" className="h-8 w-[132px]" aria-label="Category">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="any">Any category</SelectItem>
          {CATEGORIES.map((c) => {
            const Icon = CATEGORY_ICON[c];
            return (
              <SelectItem key={c} value={c}>
                <Icon className="size-3.5" aria-hidden="true" />
                {c}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
      <Select value={filters.type ?? "any"} onValueChange={(v) => change("type", v === "any" ? null : v)}>
        <SelectTrigger size="sm" className="h-8 w-36" aria-label="Capability">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="any">Any capability</SelectItem>
          {types.map((t) => (
            <SelectItem key={t} value={t}>
              {readable(t)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {!product && (
        <>
          <Select value={filters.missing ?? "none"} onValueChange={(v) => change("missing", v === "none" ? null : v)}>
            <SelectTrigger size="sm" className="h-8 w-40" aria-label="Not on">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">Not on…</SelectItem>
              {indexed.map((p) => (
                <SelectItem key={p} value={p}>
                  Not on {shortName(p)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Toggle on={filters.shared} onClick={() => change("shared", filters.shared ? null : "1")} title="On two or more platforms">
            Shared
          </Toggle>
          <Toggle
            on={filters.focus}
            onClick={() => change("focus", filters.focus ? null : "1")}
            title="The focus products in config/products.yaml"
          >
            Focus
          </Toggle>
        </>
      )}
      {isFiltered(filters) && (
        <Button variant="ghost" size="icon-sm" onClick={clear} aria-label="Clear filters" title="Clear filters">
          <X />
        </Button>
      )}
    </div>
  );
}

/** The filters in words, so what the map shows is never a guess. */
function said(f: Filters): string {
  const parts = [];
  if (f.shared) parts.push("on two or more platforms");
  if (f.on.length) parts.push(`on ${f.on.length === 2 ? "both " : f.on.length > 2 ? "all of " : ""}${listed(f.on.map(shortName))}`);
  if (f.missing) parts.push(`not on ${shortName(f.missing)}`);
  const what = [f.category, f.type && readable(f.type).toLowerCase()].filter(Boolean).join(" ");
  if (what) parts.push(`with ${what} use cases`);
  return parts.join(", ");
}

function SidePanel({ children, label }: { children: ReactNode; label: string }) {
  return (
    <aside
      aria-label={label}
      className="flex min-h-0 shrink-0 flex-col overflow-y-auto border-l bg-card max-lg:h-[42%] max-lg:border-t max-lg:border-l-0 lg:w-[340px]"
    >
      {children}
    </aside>
  );
}

const Message = ({ children }: { children: ReactNode }) => (
  <div className="map-paper flex size-full items-center justify-center p-6 text-center text-muted-foreground">{children}</div>
);
const Busy = ({ children }: { children: ReactNode }) => (
  <Message>
    <span className="flex items-center gap-2" role="status">
      <LoaderCircle className="size-4 motion-safe:animate-spin" />
      {children}
    </span>
  </Message>
);

function EcosystemView({ graph, filters, params, change }: { graph: Graph; filters: Filters; params: URLSearchParams; change: Change }) {
  const navigate = useNavigate();
  const map = useRef<EcosystemHandle>(null);
  const [list, setList] = useState(() => matchMedia("(min-width: 1024px)").matches);
  const [shown, setShown] = useState(LISTED);
  const layout = useMemo(() => layoutGraph(graph), [graph]);
  const key = JSON.stringify(filters);
  const found = useMemo(
    () =>
      graph.products
        .filter((p) => fits(p, filters))
        .sort((a, b) => b.links.length - a.links.length || useCases(b) - useCases(a) || a.product.localeCompare(b.product)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [graph, key],
  );
  const filtered = isFiltered(filters);
  const matched = useMemo(() => (filtered ? new Set(found.map((p) => p.product)) : null), [filtered, found]);
  useEffect(() => setShown(LISTED), [key]);

  const picked = params.get("select");
  const product = picked ? layout.byName.get(picked)?.product : undefined;
  const platform = params.get("platform");
  const reveal = params.get("reveal");
  useEffect(() => {
    if (reveal) map.current?.reveal(reveal);
  }, [reveal]);

  const words = said(filters);
  return (
    <div className="flex min-h-0 flex-1 max-lg:flex-col">
      <div className="relative min-h-0 min-w-0 flex-1">
        <Ecosystem
          ref={map}
          layout={layout}
          matched={matched}
          selected={product ? picked : null}
          selectedPlatform={product ? null : platform}
          onProduct={(p) => change("select", p)}
          onPlatform={(p) => change("platform", p)}
          onOpen={(p) => navigate(productMapPath(p))}
          onClear={() => change("select", null)}
        />
        {!list && !product && !platform && (
          <Button variant="outline" size="sm" className="absolute top-3 right-3 bg-card" onClick={() => setList(true)}>
            <List />
            List products
          </Button>
        )}
      </div>
      {product ? (
        <SidePanel label="Product details">
          <ProductPanel p={product} graph={graph} onPlatform={(p) => change("platform", p)} onClose={() => change("select", null)} />
        </SidePanel>
      ) : platform ? (
        <SidePanel label="Platform details">
          <PlatformPanel name={platform} graph={graph} onProduct={(p) => change("reveal", p)} onClose={() => change("select", null)} />
        </SidePanel>
      ) : list ? (
        <SidePanel label="Products on the map">
          <div className="border-b px-5 pt-4 pb-3">
            <div className="flex items-start justify-between gap-2">
              <h2 className="text-lg leading-snug font-semibold" role="status">
                {filtered ? `${count(found.length)} of ${plural(graph.products.length, "product")}` : plural(found.length, "product")}
              </h2>
              <Button
                variant="ghost"
                size="icon-sm"
                className="-mr-2"
                onClick={() => setList(false)}
                aria-label="Hide the list"
                title="Hide the list"
              >
                <X />
              </Button>
            </div>
            <p className="mt-0.5 text-sm text-muted-foreground">
              {words
                ? `${words[0].toUpperCase()}${words.slice(1)}.`
                : filters.focus
                  ? "The focus products."
                  : `${count(graph.products.filter((p) => p.links.length > 1).length)} are shared by two or more platforms: the rings between them on the map.`}
            </p>
          </div>
          <div className="px-5 py-3">
            {found.length > 0 && (
              <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                <span>Most connected first</span>
                <span>Use cases</span>
              </div>
            )}
            <ul>
              {found.slice(0, shown).map((p) => (
                <li key={p.product}>
                  <ProductButton p={p} onClick={() => change("reveal", p.product)} />
                </li>
              ))}
            </ul>
            {found.length > shown && (
              <Button variant="outline" size="sm" className="mt-2 w-full" onClick={() => setShown((n) => n + LISTED * 2)}>
                Show more
              </Button>
            )}
            {!found.length && (
              <p className="text-sm text-muted-foreground">No product fits these filters. Remove one to widen the search.</p>
            )}
          </div>
        </SidePanel>
      ) : null}
    </div>
  );
}

function ProductView({ name, filters }: { name: string; filters: Filters }) {
  const navigate = useNavigate();
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => setPicked(null), [name]);
  const data = useQuery({ queryKey: ["graph", name], queryFn: () => getJson<ProductGraph>(`/graph/products/${encodeURIComponent(name)}`) });
  const g = data.data;
  const key = JSON.stringify(filters);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const steady = useMemo(() => filters, [key]);
  const boxes = useMemo(() => (g ? buildArchitecture(g, steady).boxes : []), [g, steady]);
  const box = boxes.find((b) => b.id === picked);
  const shown = boxes.filter((b) => b.kind === "integration");
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b bg-background px-3 py-2">
        <Button variant="ghost" size="sm" onClick={() => navigate(`/?${new URLSearchParams({ reveal: g?.product ?? name })}`)}>
          <ArrowLeft />
          Whole map
        </Button>
        <h2 className="text-lg font-semibold">{g?.product ?? name}</h2>
        {g && (
          <>
            <p className="text-sm text-muted-foreground">
              {shown.length < g.integrations.length ? `${count(shown.length)} of ` : ""}
              {plural(g.integrations.length, "integration")}
            </p>
            <div className="ml-auto flex flex-wrap items-center gap-4 text-xs text-muted-foreground max-md:hidden">
              <span className="flex items-center gap-1.5">
                Data in <ArrowRight className="size-3.5" aria-hidden="true" />
              </span>
              <span className="flex items-center gap-1.5">
                <ArrowLeft className="size-3.5" aria-hidden="true" /> Actions out
              </span>
              <span className="flex items-center gap-1.5">
                <span className="w-6 border-t-2 border-dotted border-muted-foreground" aria-hidden="true" /> Direction unknown
              </span>
            </div>
          </>
        )}
      </div>
      <div className="flex min-h-0 flex-1 max-lg:flex-col">
        <div className="min-h-0 min-w-0 flex-1">
          {data.isPending && <Busy>Loading {name}…</Busy>}
          {data.isError && <Message>{data.error.message}</Message>}
          {g && !shown.length && <Message>None of its integrations fit these filters. Clear them to see everything.</Message>}
          {g && shown.length > 0 && (
            <Suspense fallback={<Busy>Drawing the architecture…</Busy>}>
              <Architecture graph={g} filters={steady} selected={picked} onSelect={setPicked} />
            </Suspense>
          )}
        </div>
        {g && box && (
          <SidePanel label="Details">
            <BoxPanel b={box} g={g} onClose={() => setPicked(null)} />
          </SidePanel>
        )}
      </div>
    </div>
  );
}

/** The home page: every product and platform (/), or one product's architecture (/map/:product). */
export function MapPage() {
  const { product } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const graph = useQuery({ queryKey: ["graph"], queryFn: () => getJson<Graph>("/graph") });
  const filters = readFilters(params);

  const change: Change = (key, value) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        // A product or a platform is selected, never both. "reveal" also moves the map to it.
        if (key === "select" || key === "platform" || key === "reveal") for (const k of ["select", "platform", "reveal"]) next.delete(k);
        if (value === null) next.delete(key);
        else next.set(key, value);
        if (key === "reveal" && value) next.set("select", value);
        return next;
      },
      { replace: true },
    );
  const clear = () =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        for (const k of ["on", "missing", "category", "type", "shared", "focus"]) next.delete(k);
        return next;
      },
      { replace: true },
    );

  // A link may only say what to reveal.
  const selected = params.get("select") ?? params.get("reveal");
  const seen = new URLSearchParams(params);
  if (selected) seen.set("select", selected);

  if (graph.isPending) return <Busy>Loading the map…</Busy>;
  if (graph.isError) return <Message>{graph.error.message}</Message>;
  if (!graph.data.products.length)
    return (
      <Message>
        <div>
          <p className="text-lg font-semibold text-foreground">Nothing is indexed yet.</p>
          <p className="mt-1">Read a source to fill the map.</p>
          <Button className="mt-4" onClick={() => navigate("/sources")}>
            Open Sources
          </Button>
        </div>
      </Message>
    );
  return (
    <div className="flex h-full min-h-0 flex-col">
      <Toolbar
        graph={graph.data}
        filters={filters}
        change={change}
        clear={clear}
        product={product !== undefined}
        onPick={(p) => (product === undefined ? change("reveal", p) : navigate(`${productMapPath(p)}?${params}`))}
      />
      {product === undefined ? (
        <EcosystemView graph={graph.data} filters={filters} params={seen} change={change} />
      ) : (
        <ProductView name={product} filters={filters} />
      )}
    </div>
  );
}
