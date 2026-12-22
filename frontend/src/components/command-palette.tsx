import { useQuery } from "@tanstack/react-query";
import { Boxes, CornerDownLeft, MessageSquare, Waypoints, Search, Sparkles, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getJson } from "@/api/client";
import type { Graph, IntegrationList } from "@/api/types";
import { GROUPS } from "@/components/app-sidebar";
import { shortName } from "@/components/platform";
import { Button } from "@/components/ui/button";
import { listed } from "@/format";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EXAMPLES } from "@/pages/Chat";
import { productMapPath } from "@/paths";

type Item = { group: string; label: string; detail?: string; icon: LucideIcon; to: string };

function useSettled<T>(value: T, ms = 200): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

/** Ctrl K (or /) anywhere: jump to a page or an integration, or ask a question. */
export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const navigate = useNavigate();
  const list = useRef<HTMLDivElement>(null);
  const term = useSettled(q.trim());

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = /INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName) || (e.target as HTMLElement).isContentEditable;
      if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  const found = useQuery({
    queryKey: ["integrations", "palette", term],
    queryFn: () => getJson<IntegrationList>("/integrations", { q: term, limit: 8 }),
    enabled: open && term.length >= 2,
  });

  const graph = useQuery({ queryKey: ["graph"], queryFn: () => getJson<Graph>("/graph"), enabled: open });

  const items = useMemo<Item[]>(() => {
    const t = q.trim().toLowerCase();
    const match = (s: string) => !t || s.toLowerCase().includes(t);
    const pages = GROUPS.flatMap((g) => g.places)
      .filter((p) => match(`${p.label} ${p.about}`))
      .map((p) => ({ group: "Pages", label: p.label, detail: p.about, icon: p.icon, to: p.to }));
    const starts = (name: string) => Number(name.toLowerCase().startsWith(t));
    const products =
      t.length >= 2
        ? (graph.data?.products ?? [])
            .filter((p) => match(p.product))
            .sort((a, b) => starts(b.product) - starts(a.product) || b.links.length - a.links.length)
            .slice(0, 5)
            .map((p) => ({
              group: "Products on the map",
              label: p.product,
              detail: `On ${listed(p.links.map((l) => shortName(l.platform)))}`,
              icon: Waypoints,
              to: productMapPath(p.product),
            }))
        : [];
    const ints =
      t.length >= 2
        ? (found.data?.rows ?? []).map((r) => ({
            group: "Integrations",
            label: r.name,
            detail: `${shortName(r.platform)}${r.products.length ? ` for ${r.products.join(", ")}` : ""}`,
            icon: Boxes,
            to: `/integrations?open=${r.integration_id}`,
          }))
        : [];
    const questions = EXAMPLES.filter(match)
      .slice(0, t ? 4 : 3)
      .map((x) => ({ group: "Questions", label: x, icon: MessageSquare, to: `/ask?q=${encodeURIComponent(x)}` }));
    const ask = t
      ? [
          {
            group: "Ask",
            label: `Ask “${q.trim()}”`,
            detail: "Get a cited answer",
            icon: Sparkles,
            to: `/ask?q=${encodeURIComponent(q.trim())}`,
          },
        ]
      : [];
    return [...pages, ...products, ...ints, ...questions, ...ask];
  }, [q, found.data, graph.data]);

  useEffect(() => setAt(0), [q]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${at}"]`)?.scrollIntoView({ block: "nearest" });
  }, [at]);

  const go = (item: Item | undefined) => {
    if (!item) return;
    setOpen(false);
    setQ("");
    navigate(item.to);
  };

  let lastGroup = "";
  return (
    <>
      <Button
        variant="outline"
        className="hidden h-9 w-64 justify-start gap-2 bg-muted/50 text-muted-foreground md:inline-flex"
        onClick={() => setOpen(true)}
        aria-label="Search (Ctrl+K)"
      >
        <Search />
        <span className="flex-1 text-left font-normal">Search or jump to…</span>
        <kbd className="rounded border bg-background px-1.5 font-mono text-[11px]">Ctrl K</kbd>
      </Button>
      <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setOpen(true)} aria-label="Search">
        <Search />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          showCloseButton={false}
          className="top-[8vh] flex max-h-[80vh] translate-y-0 flex-col gap-0 overflow-hidden p-0 sm:max-w-xl"
        >
          <DialogTitle className="sr-only">Search</DialogTitle>
          <DialogDescription className="sr-only">Pages, integrations and questions</DialogDescription>
          <div className="flex items-center gap-2 border-b px-3">
            <Search className="size-4 text-muted-foreground" aria-hidden="true" />
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  const n = items.length;
                  if (n) setAt((i) => (i + (e.key === "ArrowDown" ? 1 : -1) + n) % n);
                }
                if (e.key === "Enter") {
                  e.preventDefault();
                  go(items[at]);
                }
              }}
              aria-label="Search"
              aria-controls="palette-list"
              aria-activedescendant={items[at] ? `palette-${at}` : undefined}
              className="h-12 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground"
              placeholder="Search pages, products and integrations, or ask a question"
            />
            <kbd className="hidden rounded border px-1.5 font-mono text-[11px] text-muted-foreground sm:inline">Esc</kbd>
          </div>
          <div id="palette-list" ref={list} role="listbox" className="overflow-y-auto p-2">
            {items.length === 0 && <div className="px-3 py-8 text-center text-sm text-muted-foreground">No matches</div>}
            {items.map((item, i) => {
              const head =
                item.group !== lastGroup ? (
                  <div className="px-3 pt-3 pb-1 text-xs font-medium text-muted-foreground">{item.group}</div>
                ) : null;
              lastGroup = item.group;
              const Icon = item.icon;
              return (
                <div key={`${item.group}-${item.to}`}>
                  {head}
                  <button
                    id={`palette-${i}`}
                    data-index={i}
                    role="option"
                    aria-selected={i === at}
                    onMouseMove={() => setAt(i)}
                    onClick={() => go(item)}
                    className={`flex w-full items-center gap-3 rounded-md px-3 py-2 text-left ${i === at ? "bg-accent text-accent-foreground" : ""}`}
                  >
                    <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm">{item.label}</span>
                      {item.detail && <span className="block truncate text-xs text-muted-foreground">{item.detail}</span>}
                    </span>
                    {i === at && <CornerDownLeft className="size-3.5 text-muted-foreground" aria-hidden="true" />}
                  </button>
                </div>
              );
            })}
            {term.length >= 2 && found.isFetching && <div className="px-3 py-2 text-xs text-muted-foreground">Searching integrations…</div>}
          </div>
          <div className="hidden gap-4 border-t px-3 py-2 text-xs text-muted-foreground sm:flex">
            <span>↑ ↓ to move</span>
            <span>Enter to open</span>
            <span>Esc to close</span>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
