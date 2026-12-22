/** One product's architecture: which boxes there are, what joins them, and where they stand. */
import type { Category, ProductGraph } from "@/api/types";
import type { Filters } from "@/map/model";

export type Kind = "product" | "api" | "integration" | "capability" | "schema" | "platform";
/** Which way things move: records in to the platform, actions out to the product, or both. */
export type Flow = "in" | "out" | "both" | "unknown";

type At = { id: string; x: number; y: number; w: number; h: number; lane: number; members: number[] };
export type Box = At &
  (
    | { kind: "product"; product: string }
    | { kind: "api"; host: string | null; endpoints: ProductGraph["endpoints"] }
    | { kind: "integration"; integration: ProductGraph["integrations"][number]; useCases: number }
    | { kind: "capability"; type: string; category: Category | null; useCases: number }
    | { kind: "schema"; schema: string; platform: string; mappings: number }
    | { kind: "platform"; platform: string }
  );
export type Join = { id: string; from: string; to: string; flow: Flow; members: number[]; platform: string | null; label: string | null };

export const LANES = [
  { title: "Product", x: 0, w: 188 },
  { title: "APIs called", x: 240, w: 206 },
  { title: "Integrations", x: 498, w: 240 },
  { title: "Capabilities and schemas", x: 800, w: 222 },
  { title: "Platforms", x: 1084, w: 180 },
];
const HEIGHT: Record<Kind, number> = { product: 76, api: 60, integration: 74, capability: 46, schema: 46, platform: 60 };

const flowOf = (categories: (Category | null)[]): Flow => {
  const into = categories.some((c) => c === "SIEM" || c === "Observability");
  const out = categories.includes("SOAR");
  return into && out ? "both" : into ? "in" : out ? "out" : "unknown";
};
const merge = (flows: Flow[]): Flow => {
  const known = new Set(flows.filter((f) => f !== "unknown"));
  return known.size === 0 ? "unknown" : known.size === 1 ? [...known][0] : "both";
};

/** Stacks boxes near the height they want, in that order, without overlap. */
function settle(boxes: Box[], wants: Map<string, number>, gap: number) {
  boxes.sort((a, b) => wants.get(a.id)! - wants.get(b.id)!);
  let y = -Infinity;
  for (const b of boxes) {
    b.y = Math.max(wants.get(b.id)! - b.h / 2, y);
    y = b.y + b.h + gap;
  }
  // Pushing only down shifts the stack; move it back to where its boxes wanted to be.
  const drift = boxes.reduce((n, b) => n + b.y + b.h / 2 - wants.get(b.id)!, 0) / Math.max(1, boxes.length);
  for (const b of boxes) b.y -= drift;
}

export function buildArchitecture(g: ProductGraph, f: Filters): { boxes: Box[]; joins: Join[] } {
  const capabilities = g.capabilities.filter((c) => (!f.category || c.category === f.category) && (!f.type || c.type === f.type));
  const doing = new Set(capabilities.map((c) => c.integration_id));
  const integrations = g.integrations.filter(
    (i) => (!f.on.length || f.on.includes(i.platform)) && ((!f.category && !f.type) || doing.has(i.integration_id)),
  );
  const shown = new Set(integrations.map((i) => i.integration_id));
  const platformOf = new Map(integrations.map((i) => [i.integration_id, i.platform]));
  const caps = capabilities.filter((c) => shown.has(c.integration_id));
  const flows = new Map(
    integrations.map((i) => [i.integration_id, flowOf(caps.filter((c) => c.integration_id === i.integration_id).map((c) => c.category))]),
  );

  const boxes: Box[] = [];
  const joins: Join[] = [];
  const at = (kind: Kind, lane: number, members: number[], id: string): At => ({
    id,
    lane,
    members,
    x: LANES[lane].x,
    y: 0,
    w: LANES[lane].w,
    h: HEIGHT[kind],
  });
  const join = (from: string, to: string, flow: Flow, members: number[], platform: string | null, label: string | null = null) =>
    joins.push({ id: `${from}>${to}`, from, to, flow, members, platform, label });
  const middle = new Map<number, number>();
  const wants = new Map<string, number>();
  const mean = (ids: number[]) => ids.reduce((n, i) => n + (middle.get(i) ?? 0), 0) / Math.max(1, ids.length);

  // Integrations set the rhythm: stacked by platform, everything else lines up with them.
  let y = 0;
  let before = "";
  for (const i of integrations) {
    if (before && before !== i.platform) y += 22;
    before = i.platform;
    const box = at("integration", 2, [i.integration_id], `i${i.integration_id}`);
    const useCases = caps.filter((c) => c.integration_id === i.integration_id).reduce((n, c) => n + c.use_cases, 0);
    boxes.push({ ...box, y, kind: "integration", integration: i, useCases });
    middle.set(i.integration_id, y + HEIGHT.integration / 2);
    y += HEIGHT.integration + 16;
  }

  const all = [...shown];
  boxes.push({ ...at("product", 0, all, "product"), y: mean(all) - HEIGHT.product / 2, kind: "product", product: g.product });

  // An API host the files name is one service, whoever calls it. Unnamed ones stay per integration.
  const apis = new Map<string, ProductGraph["endpoints"]>();
  for (const e of g.endpoints)
    if (shown.has(e.integration_id)) {
      const key = e.host ? `a:${e.host}` : `a#${e.integration_id}`;
      apis.set(key, [...(apis.get(key) ?? []), e]);
    }
  const calling = new Set<number>();
  const apiBoxes: Box[] = [...apis].map(([id, endpoints]) => {
    const members = [...new Set(endpoints.map((e) => e.integration_id))];
    members.forEach((m) => calling.add(m));
    const flow = merge(members.map((m) => flows.get(m)!));
    const only = new Set(members.map((m) => platformOf.get(m)!));
    join("product", id, flow, members, only.size === 1 ? [...only][0] : null);
    for (const m of members) join(id, `i${m}`, flows.get(m)!, [m], platformOf.get(m)!);
    wants.set(id, mean(members));
    return { ...at("api", 1, members, id), kind: "api", host: endpoints[0].host, endpoints };
  });
  // The rest pass through one box that says so, unless no integration names a call at all.
  const silent = integrations.filter((i) => !calling.has(i.integration_id));
  const quiet = silent.map((i) => i.integration_id);
  if (apis.size && quiet.length) {
    const only = new Set(silent.map((i) => i.platform));
    join("product", "a?", merge(quiet.map((m) => flows.get(m)!)), quiet, only.size === 1 ? [...only][0] : null);
    wants.set("a?", mean(quiet));
    apiBoxes.push({ ...at("api", 1, quiet, "a?"), kind: "api", host: null, endpoints: [] });
  }
  for (const i of silent)
    join(apis.size ? "a?" : "product", `i${i.integration_id}`, flows.get(i.integration_id)!, [i.integration_id], i.platform);
  settle(apiBoxes, wants, 14);
  // No API lane: the product moves up to where it would be.
  if (!apiBoxes.length) boxes.find((b) => b.kind === "product")!.x = LANES[1].x;

  const byType = new Map<string, typeof caps>();
  for (const c of caps) {
    const key = `c:${c.type}:${c.category}`;
    byType.set(key, [...(byType.get(key) ?? []), c]);
  }
  const middleBoxes: Box[] = [...byType].map(([id, found]) => {
    const members = [...new Set(found.map((c) => c.integration_id))];
    const flow = flowOf([found[0].category]);
    for (const c of found)
      join(`i${c.integration_id}`, id, flow, [c.integration_id], platformOf.get(c.integration_id)!, String(c.use_cases));
    for (const p of new Set(members.map((m) => platformOf.get(m)!)))
      join(
        id,
        `p:${p}`,
        flow,
        members.filter((m) => platformOf.get(m) === p),
        p,
      );
    wants.set(id, mean(members));
    return {
      ...at("capability", 3, members, id),
      kind: "capability",
      type: found[0].type,
      category: found[0].category,
      useCases: found.reduce((n, c) => n + c.use_cases, 0),
    };
  });

  const bySchema = new Map<string, ProductGraph["schemas"]>();
  for (const s of g.schemas)
    if (shown.has(s.integration_id)) {
      const key = `s:${platformOf.get(s.integration_id)}:${s.schema}`;
      bySchema.set(key, [...(bySchema.get(key) ?? []), s]);
    }
  for (const [id, found] of bySchema) {
    const members = found.map((s) => s.integration_id);
    const platform = platformOf.get(members[0])!;
    for (const s of found) join(`i${s.integration_id}`, id, "in", [s.integration_id], platform, String(s.mappings));
    join(id, `p:${platform}`, "in", members, platform);
    wants.set(id, mean(members) + 1);
    middleBoxes.push({
      ...at("schema", 3, members, id),
      kind: "schema",
      schema: found[0].schema,
      platform,
      mappings: found.reduce((n, s) => n + s.mappings, 0),
    });
  }
  settle(middleBoxes, wants, 12);

  const platformBoxes: Box[] = [...new Set(integrations.map((i) => i.platform))].map((platform) => {
    const members = integrations.filter((i) => i.platform === platform).map((i) => i.integration_id);
    // With nothing known in between, the integration still belongs to its platform.
    for (const m of members)
      if (!caps.some((c) => c.integration_id === m) && !g.schemas.some((s) => s.integration_id === m))
        join(`i${m}`, `p:${platform}`, "unknown", [m], platform);
    wants.set(`p:${platform}`, mean(members));
    return { ...at("platform", 4, members, `p:${platform}`), kind: "platform", platform };
  });
  settle(platformBoxes, wants, 18);
  boxes.push(...apiBoxes, ...middleBoxes, ...platformBoxes);
  return { boxes, joins };
}

/** What lights up with a box: everything on a path through its integrations, and of its own column only itself. */
export function traced(focus: Box, boxes: Box[], joins: Join[]): { boxes: Set<string>; joins: Set<string> } {
  const members = new Set(focus.members);
  const lit = new Set(
    boxes.filter((b) => b.id === focus.id || (b.lane !== focus.lane && b.members.some((m) => members.has(m)))).map((b) => b.id),
  );
  return {
    boxes: lit,
    joins: new Set(joins.filter((j) => lit.has(j.from) && lit.has(j.to) && j.members.some((m) => members.has(m))).map((j) => j.id)),
  };
}
