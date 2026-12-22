/** What the map's two levels share: filters, and plain names for types and schemas. */
import { CATEGORIES, type Category, type Graph, type GraphProduct } from "@/api/types";

export type Filters = {
  on: string[]; // on every one of these platforms
  missing: string | null; // and not on this one
  category: Category | null;
  type: string | null;
  shared: boolean; // on two or more platforms
  focus: boolean;
};

export function readFilters(params: URLSearchParams): Filters {
  const category = params.get("category") as Category | null;
  return {
    on: params.get("on")?.split(",").filter(Boolean) ?? [],
    missing: params.get("missing"),
    category: category && CATEGORIES.includes(category) ? category : null,
    type: params.get("type"),
    shared: params.has("shared"),
    focus: params.has("focus"),
  };
}

export const isFiltered = (f: Filters) => f.on.length > 0 || !!f.missing || !!f.category || !!f.type || f.shared || f.focus;

/** Whether a product fits. A category or type must be found on the chosen platforms, if any are. */
export function fits(p: GraphProduct, f: Filters): boolean {
  if (f.focus && !p.is_focus) return false;
  if (f.shared && p.links.length < 2) return false;
  if (f.missing && p.links.some((l) => l.platform === f.missing)) return false;
  if (!f.on.every((name) => p.links.some((l) => l.platform === name))) return false;
  if (!f.category && !f.type) return true;
  const does = (l: GraphProduct["links"][number]) =>
    l.capabilities.some((c) => (!f.category || c.category === f.category) && (!f.type || c.type === f.type));
  const links = f.on.length ? p.links.filter((l) => f.on.includes(l.platform)) : p.links;
  return f.on.length ? links.every(does) : links.some(does);
}

export const useCases = (p: GraphProduct) => p.links.reduce((n, l) => n + l.capabilities.reduce((m, c) => m + c.use_cases, 0), 0);
export const integrationsOf = (p: GraphProduct) => p.links.reduce((n, l) => n + l.integrations, 0);

/** Every use-case type in the graph, most used first. */
export function typesIn(graph: Graph): string[] {
  const seen = new Map<string, number>();
  for (const p of graph.products)
    for (const l of p.links) for (const c of l.capabilities) seen.set(c.type, (seen.get(c.type) ?? 0) + c.use_cases);
  return [...seen].sort((a, b) => b[1] - a[1]).map(([t]) => t);
}

/** "log_ingestion" as "Log ingestion". */
export const readable = (type: string) => {
  const words = type.replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
};

export const schemaName = (schema: string) =>
  schema === "custom" ? "Its own field names" : schema === "unknown" ? "Schema not stated" : schema;
