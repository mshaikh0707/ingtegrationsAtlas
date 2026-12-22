import "@xyflow/react/dist/base.css";
import {
  BaseEdge,
  type Edge,
  EdgeLabelRenderer,
  type EdgeProps,
  getBezierPath,
  Handle,
  MarkerType,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import { Braces, Cable, CircleHelp, Maximize, Minus, Plus } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ProductGraph } from "@/api/types";
import { CATEGORY_ICON, PlatformDot, platformColour, shortName } from "@/components/platform";
import { Button } from "@/components/ui/button";
import { count, plural } from "@/format";
import { cn } from "@/lib/utils";
import { type Box, buildArchitecture, type Join, LANES, traced } from "@/map/connect";
import { type Filters, readable, schemaName } from "@/map/model";

type BoxNode = Node<{ box: Box }, "box">;
type LaneNode = Node<{ title: string; count: number }, "lane">;
type JoinEdge = Edge<{ join: Join }, "join">;

/** The boxes and joins to stress: null when nothing is pointed at or selected. */
const Lit = createContext<{ boxes: Set<string>; joins: Set<string>; counts: boolean } | null>(null);

function Face({ b }: { b: Box }) {
  switch (b.kind) {
    case "product":
      return (
        <div className="flex h-full flex-col justify-center rounded-xl bg-foreground px-4 text-background shadow-md">
          <div className="truncate text-base font-semibold">{b.product}</div>
          <div className="text-[13px] opacity-75">{plural(b.members.length, "integration")}</div>
        </div>
      );
    case "api":
      return (
        <div className="flex h-full items-center gap-2.5 rounded-lg border border-dashed border-input bg-card px-3">
          <Cable className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <div className="min-w-0">
            <div className="truncate text-[15px] font-medium" title={b.host ?? undefined}>
              {b.host ?? (b.endpoints.length ? plural(b.endpoints.length, "API call") : "No calls found")}
            </div>
            <div className="truncate text-[13px] text-muted-foreground">
              {b.host ? plural(b.endpoints.length, "API call") : b.endpoints.length ? "Host not stated" : "In the files read"}
            </div>
          </div>
        </div>
      );
    case "integration":
      return (
        <div className="flex h-full flex-col justify-center rounded-lg border bg-card px-3 shadow-xs">
          <div className="flex items-center gap-2">
            <PlatformDot platform={b.integration.platform} className="size-2.5" />
            <span className="truncate text-[15px] font-semibold" title={b.integration.name}>
              {b.integration.name}
            </span>
          </div>
          <div className="mt-1 truncate pl-[18px] text-[13px] text-muted-foreground">
            {b.integration.version ? `Version ${b.integration.version}` : "Version unknown"}
          </div>
          <div className="truncate pl-[18px] text-[13px] text-muted-foreground">
            {b.useCases ? plural(b.useCases, "use case") : "Use cases unknown"}
          </div>
        </div>
      );
    case "capability": {
      const Icon = b.category ? CATEGORY_ICON[b.category] : CircleHelp;
      return (
        <div className="flex h-full items-center gap-2.5 rounded-lg border bg-card px-3" title={b.category ?? undefined}>
          <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate text-[15px] font-medium">{readable(b.type)}</span>
          <span className="text-[13px] text-muted-foreground tabular-nums">{count(b.useCases)}</span>
        </div>
      );
    }
    case "schema":
      return (
        <div
          className="flex h-full items-center gap-2.5 rounded-lg border bg-muted px-3"
          title={`${shortName(b.platform)}: ${plural(b.mappings, "field mapping")}`}
        >
          <Braces className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate text-[15px] font-medium">{schemaName(b.schema)}</span>
          <span className="text-[13px] text-muted-foreground tabular-nums">{count(b.mappings)}</span>
        </div>
      );
    case "platform":
      return (
        <div
          className="flex h-full flex-col justify-center rounded-xl border-2 px-3.5"
          style={{
            borderColor: platformColour(b.platform),
            background: `color-mix(in srgb, ${platformColour(b.platform)} 11%, var(--card))`,
          }}
        >
          <div className="truncate text-[15px] font-semibold">{b.platform}</div>
          <div className="text-[13px] text-muted-foreground">{plural(b.members.length, "integration")}</div>
        </div>
      );
  }
}

function BoxView({ data, selected }: NodeProps<BoxNode>) {
  const lit = useContext(Lit);
  const b = data.box;
  return (
    <div
      className={cn(
        "map-label cursor-pointer rounded-xl transition-opacity",
        lit && !lit.boxes.has(b.id) && "opacity-25",
        selected && "outline-2 outline-offset-2 outline-primary",
      )}
      style={{ width: b.w, height: b.h }}
    >
      <Handle type="target" position={Position.Left} />
      <Face b={b} />
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

function LaneView({ data }: NodeProps<LaneNode>) {
  return (
    <div className="map-label text-[15px] font-medium text-muted-foreground">
      {data.title} <span className="tabular-nums">{data.count > 0 && count(data.count)}</span>
    </div>
  );
}

function JoinView({
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  markerStart,
  data,
}: EdgeProps<JoinEdge>) {
  const lit = useContext(Lit);
  const join = data!.join;
  const on = lit?.joins.has(join.id) ?? false;
  const [path, x, y] = getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, curvature: 0.32 });
  const colour = join.platform ? platformColour(join.platform) : "var(--muted-foreground)";
  return (
    <>
      <BaseEdge
        path={path}
        markerEnd={markerEnd}
        markerStart={markerStart}
        style={{
          stroke: colour,
          strokeWidth: on ? 2 : 1.4,
          opacity: lit ? (on ? 0.45 : 0.07) : 0.5,
          strokeDasharray: join.flow === "unknown" ? "2 5" : undefined,
        }}
      />
      {on && join.flow !== "unknown" && (
        <path d={path} fill="none" stroke={colour} strokeWidth={2.5} className={join.flow === "out" ? "flow-out" : "flow-in"} />
      )}
      {on && lit?.counts && join.label && (
        <EdgeLabelRenderer>
          <span
            className="map-label pointer-events-none absolute rounded bg-background px-1 text-[11px] font-medium tabular-nums"
            style={{ transform: `translate(-50%,-50%) translate(${x}px,${y}px)` }}
          >
            {count(Number(join.label))}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const NODE_TYPES = { box: BoxView, lane: LaneView };
const EDGE_TYPES = { join: JoinView };
const FIT = { padding: { top: "24px", bottom: "36px", left: "20px", right: "20px" }, minZoom: 0.55, maxZoom: 1.15 } as const;

function describe(b: Box): string {
  switch (b.kind) {
    case "product":
      return `Product ${b.product}`;
    case "api":
      if (!b.endpoints.length) return "No API calls found in the files read";
      return `${b.host ?? "API, host not stated"}, ${plural(b.endpoints.length, "call")}`;
    case "integration":
      return `Integration ${b.integration.name} on ${b.integration.platform}`;
    case "capability":
      return `Capability ${readable(b.type)}, ${plural(b.useCases, "use case")}`;
    case "schema":
      return `${schemaName(b.schema)} on ${b.platform}, ${plural(b.mappings, "field mapping")}`;
    case "platform":
      return `Platform ${b.platform}`;
  }
}

function Flow({ graph, filters, selected, onSelect }: Props) {
  const { boxes, joins } = useMemo(() => buildArchitecture(graph, filters), [graph, filters]);
  const [nodes, setNodes, onNodesChange] = useNodesState<BoxNode | LaneNode>([]);
  const [pointed, setPointed] = useState<string | null>(null);
  const flow = useReactFlow();
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0); // its width: the panel beside it opens and closes
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => setRoom(Math.round(e.contentRect.width)));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);

  useEffect(() => {
    const top = Math.min(...boxes.map((b) => b.y)) - 40;
    const lanes = LANES.map((l, i) => ({
      ...l,
      n: boxes.filter((b) => b.lane === i).length,
      known: boxes.filter((b) => b.lane === i && b.id !== "a?").length,
      i,
    })).filter((l) => l.n);
    setNodes([
      ...lanes.map((l): LaneNode => ({
        id: `lane${l.i}`,
        type: "lane",
        position: { x: boxes.find((b) => b.lane === l.i)!.x, y: top },
        data: { title: l.title, count: l.i ? l.known : 0 },
        draggable: false,
        selectable: false,
        focusable: false,
      })),
      ...boxes.map((b): BoxNode => ({
        id: b.id,
        type: "box",
        position: { x: b.x, y: b.y },
        data: { box: b },
        width: b.w,
        height: b.h,
        ariaLabel: describe(b),
      })),
    ]);
    setPointed(null);
  }, [boxes, setNodes]);

  // The page owns the selection: closing the panel clears it here too.
  useEffect(() => {
    setNodes((all) => all.map((n) => (Boolean(n.selected) === (n.id === selected) ? n : { ...n, selected: n.id === selected })));
  }, [selected, setNodes, boxes]);

  // Fit when the picture or the room for it changes.
  useEffect(() => {
    const t = setTimeout(
      () => void flow.fitView({ ...FIT, duration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 300 }),
      60,
    );
    return () => clearTimeout(t);
  }, [flow, boxes, room]);

  const edges = useMemo(
    () =>
      joins.map((j): JoinEdge => {
        const marker = {
          type: MarkerType.ArrowClosed,
          color: j.platform ? platformColour(j.platform) : "var(--muted-foreground)",
          width: 14,
          height: 14,
        };
        return {
          id: j.id,
          source: j.from,
          target: j.to,
          type: "join",
          data: { join: j },
          focusable: false,
          markerEnd: j.flow === "in" || j.flow === "both" ? marker : undefined,
          markerStart: j.flow === "out" || j.flow === "both" ? marker : undefined,
        };
      }),
    [joins],
  );

  const lit = useMemo(() => {
    const focus = boxes.find((b) => b.id === (pointed ?? selected));
    if (!focus || focus.kind === "product") return null;
    // Counts per integration help where joins meet in one box; fanning out, the boxes have them.
    return { ...traced(focus, boxes, joins), counts: focus.kind === "capability" || focus.kind === "schema" };
  }, [boxes, joins, pointed, selected]);

  const onKeys = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Escape") onSelect(null);
      const id = (e.target as HTMLElement).closest?.(".react-flow__node")?.getAttribute("data-id");
      if ((e.key === "Enter" || e.key === " ") && id) {
        e.preventDefault();
        onSelect(id);
      }
    },
    [onSelect],
  );

  return (
    <Lit.Provider value={lit}>
      <div ref={box} className="map-paper relative size-full" onKeyDown={onKeys}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          onNodeClick={(_, n) => n.type === "box" && onSelect(n.id)}
          onNodeMouseEnter={(_, n) => n.type === "box" && setPointed(n.id)}
          onNodeMouseLeave={() => setPointed(null)}
          onPaneClick={() => onSelect(null)}
          minZoom={0.25}
          maxZoom={2.5}
          nodesConnectable={false}
          deleteKeyCode={null}
          multiSelectionKeyCode={null}
          selectionKeyCode={null}
        />
        <div className="absolute bottom-4 left-4 flex flex-col rounded-lg border bg-card p-0.5 shadow-sm">
          <Button variant="ghost" size="icon-sm" onClick={() => void flow.zoomIn({ duration: 200 })} aria-label="Zoom in" title="Zoom in">
            <Plus />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => void flow.zoomOut({ duration: 200 })}
            aria-label="Zoom out"
            title="Zoom out"
          >
            <Minus />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => void flow.fitView({ ...FIT, duration: 300 })}
            aria-label="Fit everything"
            title="Fit everything"
          >
            <Maximize />
          </Button>
        </div>
      </div>
    </Lit.Provider>
  );
}

type Props = { graph: ProductGraph; filters: Filters; selected: string | null; onSelect: (id: string | null) => void };

/** One product, left to right: its APIs, integrations, what they do and where the data lands. */
export function Architecture(props: Props) {
  return (
    <ReactFlowProvider>
      <Flow {...props} />
    </ReactFlowProvider>
  );
}
