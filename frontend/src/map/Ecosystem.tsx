import { Maximize, Minus, Plus } from "lucide-react";
import { type KeyboardEvent, type Ref, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { platformVariable, shortName } from "@/components/platform";
import { Button } from "@/components/ui/button";
import { count, listed, plural } from "@/format";
import type { Dot, Hub, Layout } from "@/map/layout";
import { integrationsOf } from "@/map/model";

type View = { x: number; y: number; k: number }; // screen = world * k + (x, y)
type Hit = { kind: "product"; dot: Dot } | { kind: "platform"; hub: Hub };
export type EcosystemHandle = { reveal: (product: string) => void };

const MIN = 0.35;
const MAX = 9;
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** The theme's colours as the canvas needs them: resolved, not as variables. */
function readTheme(platforms: string[]) {
  const css = getComputedStyle(document.documentElement);
  const get = (name: string) => css.getPropertyValue(name).trim();
  return {
    ink: get("--foreground"),
    soft: get("--muted-foreground"),
    paper: get("--background"),
    card: get("--card"),
    line: get("--border"),
    primary: get("--primary"),
    font: css.getPropertyValue("--font-sans") || "Archivo Variable, sans-serif",
    platform: Object.fromEntries(platforms.map((p) => [p, get(platformVariable(p))])) as Record<string, string>,
  };
}

/**
 * Every product and platform, drawn on a canvas: drag to move, wheel or pinch to zoom.
 * The product list beside it reaches the same products without a pointer.
 */
export function Ecosystem({
  layout,
  matched,
  selected,
  selectedPlatform,
  onProduct,
  onPlatform,
  onOpen,
  onClear,
  ref,
}: {
  layout: Layout;
  matched: Set<string> | null; // null: no filter
  selected: string | null;
  selectedPlatform: string | null;
  onProduct: (product: string) => void;
  onPlatform: (platform: string) => void;
  onOpen: (product: string) => void;
  onClear: () => void;
  ref?: Ref<EcosystemHandle>;
}) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<View>({ x: 0, y: 0, k: 1 });
  const size = useRef({ w: 0, h: 0 });
  const theme = useRef<ReturnType<typeof readTheme> | null>(null);
  const frame = useRef(0);
  const flight = useRef(0);
  const touched = useRef(false); // once moved by hand, a resize no longer refits
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const dragged = useRef(0);
  const [hover, setHover] = useState<{ hit: Hit; x: number; y: number } | null>(null);
  const hovered = hover?.hit ?? null;

  const draw = useCallback(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    const t = (theme.current ??= readTheme(layout.hubs.map((h) => h.platform.platform)));
    const { x, y, k } = view.current;
    const { w, h } = size.current;
    const ratio = devicePixelRatio || 1;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const sx = (n: number) => n * k + x;
    const sy = (n: number) => n * k + y;
    const colour = (p: string) => t.platform[p] || t.soft;
    const hubs = new Map(layout.hubs.map((hub) => [hub.platform.platform, hub]));
    const active = (hovered?.kind === "product" ? hovered.dot : null) ?? (selected ? layout.byName.get(selected) : null) ?? null;
    const platform = hovered?.kind === "platform" ? hovered.hub.platform.platform : selectedPlatform;
    const lit = (d: Dot) => (!matched || matched.has(d.product.product)) && (!platform || d.group.platforms.includes(platform));
    const quiet = active !== null || platform !== null;

    // Ribbons from each platform to the groups it shares, as wide as what is shared.
    for (const g of layout.groups) {
      if (g.platforms.length < 2) continue;
      for (const p of g.platforms) {
        const hub = hubs.get(p);
        if (!hub) continue;
        const on = !quiet || p === platform;
        const angle = Math.atan2(g.y - hub.y, g.x - hub.x);
        const from = { x: hub.x + Math.cos(angle) * hub.r, y: hub.y + Math.sin(angle) * hub.r };
        const to = { x: g.x - Math.cos(angle) * (g.r + 7), y: g.y - Math.sin(angle) * (g.r + 7) };
        ctx.beginPath();
        ctx.moveTo(sx(from.x), sy(from.y));
        ctx.lineTo(sx(to.x), sy(to.y));
        ctx.strokeStyle = colour(p);
        ctx.lineCap = "round";
        ctx.lineWidth = Math.max(1.2, Math.sqrt(g.count) * 1.1 * k);
        ctx.globalAlpha = on ? 0.34 : 0.1;
        ctx.stroke();
      }
    }

    // Ground: a tint under each platform's own products; shared groups cover the ribbons that pass.
    for (const g of layout.groups) {
      const alone = g.platforms.length === 1;
      ctx.beginPath();
      ctx.arc(sx(g.x), sy(g.y), (g.r + (alone ? 9 : 7)) * k, 0, 7);
      ctx.globalAlpha = alone ? 0.075 : 1;
      ctx.fillStyle = alone ? colour(g.platforms[0]) : t.card;
      ctx.fill();
      ctx.globalAlpha = alone ? 0.28 : 1;
      ctx.strokeStyle = alone ? colour(g.platforms[0]) : t.line;
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    // The product in question, tied to each of its platforms.
    if (active) {
      for (const link of active.product.links) {
        const hub = hubs.get(link.platform);
        if (!hub) continue;
        ctx.beginPath();
        ctx.moveTo(sx(hub.x), sy(hub.y));
        ctx.lineTo(sx(active.x), sy(active.y));
        ctx.strokeStyle = colour(link.platform);
        ctx.lineWidth = 1.5 + Math.min(4, Math.sqrt(link.integrations) * 1.1);
        ctx.globalAlpha = 1;
        ctx.stroke();
      }
    }

    // Products: a disc on one platform; a ring in every platform's colour when shared.
    for (const d of layout.dots) {
      const px = sx(d.x);
      const py = sy(d.y);
      const r = Math.max(1.1, d.r * k);
      if (px + r < 0 || py + r < 0 || px - r > w || py - r > h) continue;
      const on = lit(d);
      ctx.globalAlpha = on ? (active && active !== d ? 0.5 : 0.95) : 0.1;
      const names = d.group.platforms;
      if (names.length === 1) {
        ctx.beginPath();
        ctx.arc(px, py, r, 0, 7);
        ctx.fillStyle = colour(names[0]);
        ctx.fill();
      } else {
        const thick = Math.max(1, r * 0.42);
        const gap = names.length > 1 && r > 4 ? 0.16 : 0;
        const slice = (Math.PI * 2) / names.length;
        ctx.lineCap = "butt";
        ctx.lineWidth = thick;
        names.forEach((p, i) => {
          ctx.beginPath();
          ctx.arc(px, py, r - thick / 2, i * slice - Math.PI / 2 + gap / 2, (i + 1) * slice - Math.PI / 2 - gap / 2);
          ctx.strokeStyle = colour(p);
          ctx.stroke();
        });
      }
    }
    ctx.globalAlpha = 1;
    if (active) {
      ctx.beginPath();
      ctx.arc(sx(active.x), sy(active.y), active.r * k + 4, 0, 7);
      ctx.strokeStyle = t.primary;
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // Labels, most important first; one that would cover another is left out.
    const taken: [number, number, number, number][] = [];
    const label = (words: string, cx: number, top: number, px: number, weight: number, ink: string, must = false) => {
      ctx.font = `${weight} ${px}px ${t.font}`;
      const half = ctx.measureText(words).width / 2 + 3;
      if (must && cx > 0 && cx < w) cx = clamp(cx, half + 4, Math.max(half + 4, w - half - 4));
      const area: [number, number, number, number] = [cx - half, top - 1, cx + half, top + px + 3];
      if (cx + half < 0 || cx - half > w || top > h || top + px < 0) return;
      if (!must && taken.some((b) => area[0] < b[2] && area[2] > b[0] && area[1] < b[3] && area[3] > b[1])) return;
      taken.push(area);
      ctx.lineWidth = 3.5;
      ctx.lineJoin = "round";
      ctx.strokeStyle = t.paper;
      ctx.strokeText(words, cx, top);
      ctx.fillStyle = ink;
      ctx.fillText(words, cx, top);
    };
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fontStretch = "normal";

    for (const hub of layout.hubs) {
      const name = hub.platform.platform;
      const px = sx(hub.x);
      const py = sy(hub.y);
      const r = Math.max(9, hub.r * k);
      ctx.beginPath();
      ctx.arc(px, py, r, 0, 7);
      ctx.fillStyle = t.card;
      ctx.fill();
      ctx.lineWidth = name === selectedPlatform ? 5 : 3;
      ctx.strokeStyle = colour(name);
      ctx.setLineDash(hub.platform.indexed ? [] : [4, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      if (hub.platform.indexed && r > 17) {
        ctx.font = `650 ${clamp(r * 0.55, 10, 22)}px ${t.font}`;
        ctx.textBaseline = "middle";
        ctx.fillStyle = t.ink;
        ctx.fillText(count(hub.platform.integrations), px, py + 1);
        ctx.textBaseline = "top";
      }
      taken.push([px - r, py - r, px + r, py + r]);
    }
    // Pointed at, its tip names it.
    if (active && hovered?.kind !== "product")
      label(active.product.product, sx(active.x), sy(active.y) + active.r * k + 8, 13, 650, t.ink, true);
    for (const hub of layout.hubs) {
      const own = layout.groups.find((g) => g.key === hub.platform.platform);
      // Outside the picture: above the platforms at the top, below those at the bottom.
      const reach = own ? (own.r + 9) * k : Math.max(9, hub.r * k);
      const top = own && hub.y < 0 ? Math.max(4, sy(own.y) - reach - 21) : sy(hub.y) + reach + 6;
      label(hub.platform.platform, sx(hub.x), own && hub.y > 0 ? Math.min(top, h - 20) : top, 15, 650, t.ink, true);
      if (!hub.platform.indexed) label("Not indexed yet", sx(hub.x), top + 18, 12, 450, t.soft, true);
    }
    ctx.fontStretch = "condensed";
    const discs = layout.groups.map((g): [number, number, number, number] => {
      const r = (g.r + 5) * k * 0.85;
      return [sx(g.x) - r, sy(g.y) - r, sx(g.x) + r, sy(g.y) + r];
    });
    taken.push(...discs);
    if (!quiet)
      for (const g of [...layout.groups].sort((a, b) => b.count - a.count)) {
        if (g.platforms.length < 2 || g.count < 2 || g.r * k < 12) continue;
        const words = g.platforms.length === 2 ? g.platforms.map(shortName).join(" + ") : `On ${g.platforms.length} platforms`;
        label(`${words}, ${count(g.count)}`, sx(g.x), sy(g.y) - (g.r + 7) * k - 17, 12, 550, t.soft);
      }
    for (const d of discs) taken.splice(taken.indexOf(d), 1);
    for (const d of layout.dots) {
      if (d === active || !lit(d)) continue;
      const named = d.r * k > 9 || (d.product.is_focus && k > 1.05);
      const few = matched !== null && matched.size <= 40;
      if (!named && !few) continue;
      label(d.product.product, sx(d.x), sy(d.y) + d.r * k + 2, d.product.is_focus ? 12 : 11, d.product.is_focus ? 600 : 450, t.ink);
    }
  }, [layout, matched, selected, selectedPlatform, hovered]);

  const latest = useRef(draw);
  latest.current = draw;
  const redraw = useCallback(() => {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => latest.current());
  }, []);
  useEffect(redraw, [draw, redraw]);

  const fitted = useCallback((): View => {
    const { w, h } = size.current;
    const b = layout.bounds;
    const pad = { x: w > 640 ? 56 : 24, top: 40, bottom: 40 };
    const k = clamp(Math.min((w - pad.x * 2) / b.w, (h - pad.top - pad.bottom) / b.h), MIN, 2);
    return { k, x: w / 2 - (b.x + b.w / 2) * k, y: pad.top + (h - pad.top - pad.bottom) / 2 - (b.y + b.h / 2) * k };
  }, [layout]);

  /** Glide to a view; without motion, go there at once. */
  const fly = useCallback(
    (to: View) => {
      cancelAnimationFrame(flight.current);
      if (calm()) {
        view.current = to;
        redraw();
        return;
      }
      const from = { ...view.current };
      const began = performance.now();
      const step = (now: number) => {
        const p = Math.min(1, (now - began) / 480);
        const e = 1 - (1 - p) ** 3;
        view.current = { x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e, k: from.k + (to.k - from.k) * e };
        latest.current();
        if (p < 1) flight.current = requestAnimationFrame(step);
      };
      flight.current = requestAnimationFrame(step);
    },
    [redraw],
  );

  const zoomAt = useCallback((factor: number, px: number, py: number): View => {
    const v = view.current;
    const k = clamp(v.k * factor, MIN, MAX);
    return { k, x: px - ((px - v.x) / v.k) * k, y: py - ((py - v.y) / v.k) * k };
  }, []);
  const zoom = (factor: number) => {
    touched.current = true;
    fly(zoomAt(factor, size.current.w / 2, size.current.h / 2));
  };

  useImperativeHandle(ref, () => ({
    reveal: (product) => {
      const d = layout.byName.get(product);
      if (!d) return;
      if (!size.current.w) {
        // Asked for before the first measurement: start from the whole map.
        size.current = { w: box.current!.clientWidth, h: box.current!.clientHeight };
        view.current = fitted();
      }
      touched.current = true;
      const k = Math.max(view.current.k, 2.4);
      fly({ k, x: size.current.w / 2 - d.x * k, y: size.current.h / 2 - d.y * k });
    },
  }));

  // Size, theme and fonts change outside React.
  useEffect(() => {
    const el = box.current!;
    const watch = new ResizeObserver(() => {
      const c = canvas.current!;
      size.current = { w: el.clientWidth, h: el.clientHeight };
      c.width = el.clientWidth * (devicePixelRatio || 1);
      c.height = el.clientHeight * (devicePixelRatio || 1);
      if (!touched.current) view.current = fitted();
      latest.current();
    });
    watch.observe(el);
    const themed = new MutationObserver(() => {
      theme.current = null;
      redraw();
    });
    themed.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    void document.fonts.ready.then(redraw);
    return () => {
      watch.disconnect();
      themed.disconnect();
      cancelAnimationFrame(frame.current);
      cancelAnimationFrame(flight.current);
    };
  }, [fitted, redraw]);

  // Attached by hand: React's wheel listener is passive, so the page would scroll too.
  useEffect(() => {
    const el = canvas.current!;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      cancelAnimationFrame(flight.current);
      touched.current = true;
      const at = el.getBoundingClientRect();
      const step = e.deltaY * (e.deltaMode === 1 ? 18 : 1);
      view.current = zoomAt(Math.exp(-step * (e.ctrlKey ? 0.01 : 0.0016)), e.clientX - at.left, e.clientY - at.top);
      setHover(null);
      redraw();
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [redraw, zoomAt]);

  const hitAt = (px: number, py: number): Hit | null => {
    const v = view.current;
    const [wx, wy] = [(px - v.x) / v.k, (py - v.y) / v.k];
    const hub = layout.hubs.find((h) => Math.hypot(h.x - wx, h.y - wy) <= Math.max(h.r, 12 / v.k));
    if (hub) return { kind: "platform", hub };
    let best: Dot | null = null;
    let near = Infinity;
    for (const d of layout.dots) {
      if (matched && !matched.has(d.product.product)) continue;
      const gap = Math.hypot(d.x - wx, d.y - wy) - d.r;
      if (gap < 5 / v.k && gap < near) [best, near] = [d, gap];
    }
    return best ? { kind: "product", dot: best } : null;
  };
  const place = (e: { clientX: number; clientY: number }) => {
    const at = canvas.current!.getBoundingClientRect();
    return { x: e.clientX - at.left, y: e.clientY - at.top };
  };

  const onKey = (e: KeyboardEvent) => {
    const step = 60;
    const moves: Record<string, () => View> = {
      ArrowLeft: () => ({ ...view.current, x: view.current.x + step }),
      ArrowRight: () => ({ ...view.current, x: view.current.x - step }),
      ArrowUp: () => ({ ...view.current, y: view.current.y + step }),
      ArrowDown: () => ({ ...view.current, y: view.current.y - step }),
      "+": () => zoomAt(1.4, size.current.w / 2, size.current.h / 2),
      "=": () => zoomAt(1.4, size.current.w / 2, size.current.h / 2),
      "-": () => zoomAt(1 / 1.4, size.current.w / 2, size.current.h / 2),
      "0": fitted,
    };
    if (e.key === "Escape") onClear();
    if (e.ctrlKey || e.metaKey || !moves[e.key]) return;
    e.preventDefault();
    touched.current = e.key !== "0";
    fly(moves[e.key]());
  };

  return (
    <div ref={box} className="map-paper relative size-full overflow-hidden">
      <canvas
        ref={canvas}
        tabIndex={0}
        role="application"
        aria-label={`Map of ${plural(layout.dots.length, "product")} and ${plural(layout.hubs.length, "platform")}. Arrow keys move it, plus and minus zoom, 0 fits it. The product list has the same products.`}
        className="absolute inset-0 size-full touch-none outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        style={{ cursor: hovered ? "pointer" : "grab" }}
        onKeyDown={onKey}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          if (!pointers.current.size) dragged.current = 0;
          pointers.current.set(e.pointerId, place(e));
          cancelAnimationFrame(flight.current);
        }}
        onPointerMove={(e) => {
          const now = place(e);
          const before = pointers.current.get(e.pointerId);
          if (!before) {
            const hit = hitAt(now.x, now.y);
            setHover((h) => (hit ? { hit, ...now } : h ? null : h));
            return;
          }
          const other = [...pointers.current].find(([id]) => id !== e.pointerId)?.[1];
          dragged.current += Math.hypot(now.x - before.x, now.y - before.y);
          if (dragged.current > 4) {
            touched.current = true;
            if (other) {
              const factor = Math.hypot(now.x - other.x, now.y - other.y) / Math.max(1, Math.hypot(before.x - other.x, before.y - other.y));
              view.current = zoomAt(factor, (now.x + other.x) / 2, (now.y + other.y) / 2);
            } else view.current = { ...view.current, x: view.current.x + now.x - before.x, y: view.current.y + now.y - before.y };
            if (hover) setHover(null);
            redraw();
          }
          pointers.current.set(e.pointerId, now);
        }}
        onPointerUp={(e) => {
          pointers.current.delete(e.pointerId);
          if (dragged.current > 4) return;
          const at = place(e);
          const hit = hitAt(at.x, at.y);
          if (hit?.kind === "product") onProduct(hit.dot.product.product);
          else if (hit) onPlatform(hit.hub.platform.platform);
          else onClear();
        }}
        onPointerCancel={(e) => pointers.current.delete(e.pointerId)}
        onPointerLeave={() => setHover(null)}
        onDoubleClick={(e) => {
          const at = place(e);
          const hit = hitAt(at.x, at.y);
          if (hit?.kind === "product") onOpen(hit.dot.product.product);
        }}
      />
      {hover && <Tip hit={hover.hit} x={hover.x} y={hover.y} width={size.current.w} />}
      <div className="absolute bottom-4 left-4 flex flex-col rounded-lg border bg-card p-0.5 shadow-sm">
        <Button variant="ghost" size="icon-sm" onClick={() => zoom(1.5)} aria-label="Zoom in" title="Zoom in">
          <Plus />
        </Button>
        <Button variant="ghost" size="icon-sm" onClick={() => zoom(1 / 1.5)} aria-label="Zoom out" title="Zoom out">
          <Minus />
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Fit the whole map"
          title="Fit the whole map"
          onClick={() => {
            touched.current = false;
            fly(fitted());
          }}
        >
          <Maximize />
        </Button>
      </div>
    </div>
  );
}

function Tip({ hit, x, y, width }: { hit: Hit; x: number; y: number; width: number }) {
  const left = x > width - 260;
  return (
    <div
      className="pointer-events-none absolute z-10 max-w-60 rounded-lg border bg-popover px-3 py-2 text-xs shadow-md"
      style={{ top: y + 14, ...(left ? { right: width - x + 12 } : { left: x + 14 }) }}
    >
      {hit.kind === "product" ? (
        <>
          <div className="text-sm font-semibold">{hit.dot.product.product}</div>
          <div className="mt-0.5 text-muted-foreground">
            {plural(integrationsOf(hit.dot.product), "integration")} on {listed(hit.dot.group.platforms.map(shortName))}
            {hit.dot.weight ? `, ${plural(hit.dot.weight, "use case")}` : ", use cases unknown"}
          </div>
        </>
      ) : (
        <>
          <div className="text-sm font-semibold">{hit.hub.platform.platform}</div>
          <div className="mt-0.5 text-muted-foreground">
            {hit.hub.platform.indexed
              ? `${plural(hit.hub.platform.integrations, "integration")} indexed`
              : "Configured, but nothing is indexed yet"}
          </div>
        </>
      )}
    </div>
  );
}
