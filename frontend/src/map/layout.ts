/**
 * Where everything sits on the ecosystem map. The same index always gives the same picture:
 * platforms stand on a ring, products found on one platform pack around it, and products that
 * several platforms share gather in a group between them.
 */
import type { Graph, GraphPlatform, GraphProduct } from "@/api/types";
import { useCases } from "@/map/model";

export type Hub = { platform: GraphPlatform; x: number; y: number; r: number };
export type Dot = { product: GraphProduct; x: number; y: number; r: number; group: Group; weight: number };
export type Group = { key: string; platforms: string[]; x: number; y: number; r: number; count: number };
export type Layout = {
  hubs: Hub[];
  dots: Dot[];
  groups: Group[];
  byName: Map<string, Dot>;
  bounds: { x: number; y: number; w: number; h: number };
};

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const RING = { x: 400, y: 275 };

const dotSize = (weight: number) => 2.6 + Math.sqrt(weight) * 0.95;

export function layoutGraph(graph: Graph): Layout {
  // A small index gets larger marks, so its products can carry their names from the start.
  const scale = Math.min(2.4, Math.max(1, Math.sqrt(400 / Math.max(1, graph.products.length))));
  const HUB = 25 * Math.sqrt(scale);
  const live = graph.platforms.filter((p) => p.indexed);
  const hubs = new Map<string, Hub>();
  live.forEach((platform, i) => {
    const angle = -Math.PI / 2 - Math.PI / live.length + (i * 2 * Math.PI) / live.length;
    // Four corners need the full width and height; the scale undoes the 45 degrees.
    const k = live.length > 2 ? 1 / Math.cos(Math.PI / live.length) : 1;
    hubs.set(platform.platform, { platform, x: Math.cos(angle) * RING.x * k, y: Math.sin(angle) * RING.y * k, r: HUB });
  });

  const groups = new Map<string, { group: Group; dots: Dot[] }>();
  for (const product of graph.products) {
    const platforms = product.links.map((l) => l.platform);
    const key = platforms.join("+");
    let entry = groups.get(key);
    if (!entry) {
      const at = platforms.map((p) => hubs.get(p)).filter((h) => h !== undefined);
      const mean = (pick: (h: Hub) => number) => at.reduce((n, h) => n + pick(h), 0) / Math.max(1, at.length);
      entry = { group: { key, platforms, x: mean((h) => h.x), y: mean((h) => h.y), r: 0, count: 0 }, dots: [] };
      groups.set(key, entry);
    }
    const weight = useCases(product);
    entry.dots.push({
      product,
      x: 0,
      y: 0,
      r: (dotSize(weight) + (platforms.length > 1 ? 2 : 0)) * (1 + (scale - 1) * 0.6),
      group: entry.group,
      weight,
    });
  }

  // Pack each group as a sunflower, largest first, so its size follows what it holds.
  for (const { group, dots } of groups.values()) {
    dots.sort(
      (a, b) =>
        Number(b.product.is_focus) - Number(a.product.is_focus) ||
        b.weight - a.weight ||
        a.product.product.localeCompare(b.product.product),
    );
    const alone = group.platforms.length === 1;
    const gap = (alone ? 1.5 : 3.5) + (scale - 1) * (alone ? 5 : 13);
    let area = alone ? (HUB + 9) ** 2 : 0;
    dots.forEach((d, i) => {
      const cell = (d.r + gap) ** 2 * 1.12;
      const distance = i === 0 && !alone ? 0 : Math.sqrt(area + cell / 2);
      area += cell;
      d.x = Math.cos(i * GOLDEN) * distance;
      d.y = Math.sin(i * GOLDEN) * distance;
      group.r = Math.max(group.r, distance + d.r);
    });
    group.count = dots.length;
  }

  // Groups that would overlap push each other apart; the platforms' own groups stay put.
  const all = [...groups.values()].map((g) => g.group);
  for (let step = 0; step < 300; step++) {
    let moved = false;
    for (let i = 0; i < all.length; i++)
      for (let j = i + 1; j < all.length; j++) {
        const a = all[i];
        const b = all[j];
        const fixedA = a.platforms.length === 1;
        const fixedB = b.platforms.length === 1;
        if (fixedA && fixedB) continue;
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        if (Math.abs(dx) + Math.abs(dy) < 0.01) [dx, dy] = [Math.cos(j * GOLDEN), Math.sin(j * GOLDEN)];
        const distance = Math.hypot(dx, dy);
        const over = a.r + b.r + 26 - distance;
        if (over <= 0.05) continue;
        moved = true;
        const push = (over / distance) * (fixedA || fixedB ? 1 : 0.5);
        if (!fixedA) ((a.x -= dx * push), (a.y -= dy * push));
        if (!fixedB) ((b.x += dx * push), (b.y += dy * push));
      }
    if (!moved) break;
  }

  const dots: Dot[] = [];
  for (const g of groups.values()) for (const d of g.dots) dots.push(Object.assign(d, { x: d.x + g.group.x, y: d.y + g.group.y }));

  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const c of [...all, ...hubs.values()]) {
    x0 = Math.min(x0, c.x - c.r);
    y0 = Math.min(y0, c.y - c.r);
    x1 = Math.max(x1, c.x + c.r);
    y1 = Math.max(y1, c.y + c.r);
  }
  // Configured platforms with nothing read stand apart, below the rest.
  graph.platforms
    .filter((p) => !p.indexed)
    .forEach((platform, i) => {
      const x = (x0 + x1) / 2 + i * 120;
      const r = HUB * 0.7;
      const under = all.filter((g) => Math.abs(g.x - x) < g.r + r).map((g) => g.y + g.r + r + 14);
      const y = Math.max(y1 - HUB, ...under);
      hubs.set(platform.platform, { platform, x, y, r });
      y1 = Math.max(y1, y + r);
    });
  return {
    hubs: [...hubs.values()],
    dots,
    groups: all,
    byName: new Map(dots.map((d) => [d.product.product, d])),
    bounds: { x: x0, y: y0, w: x1 - x0, h: y1 - y0 },
  };
}
