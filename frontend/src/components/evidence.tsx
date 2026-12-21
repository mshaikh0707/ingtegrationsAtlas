import { Copy, ExternalLink, FileSearch } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useState } from "react";
import { Link } from "react-router-dom";
import { sourceHref } from "@/api/client";
import type { Citation, Evidence } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { PlatformChip } from "./platform";

/** One quoted source, from an answer's citation or a run step's evidence row. */
export type Source = {
  label: string;
  title: string;
  platform: string | null;
  sourceId: string | null;
  path: string;
  lineStart: number | null;
  lineEnd: number | null;
  quote: string;
  href: string;
  runLink: string | null;
  stored: boolean; // served from this API's copy, not a public URL
};

export function fromCitation(c: Citation): Source {
  const isQuery = c.kind === "query";
  return {
    label: isQuery ? `Query result ${c.id}` : `Source ${c.id}`,
    title: isQuery ? "What the index returned for this question" : c.title,
    platform: c.platform,
    sourceId: null,
    path: c.path,
    lineStart: c.line_start,
    lineEnd: c.line_end,
    quote: c.quote,
    href: isQuery ? c.url : sourceHref(c.url),
    runLink: isQuery ? c.url : null,
    stored: c.url.startsWith("/files/"),
  };
}

export function fromEvidence(e: Evidence): Source {
  return {
    label: `Evidence E${e.id}`,
    title: e.path.split("/").pop() ?? e.path,
    platform: null,
    sourceId: e.source_id,
    path: e.path,
    lineStart: e.line_start,
    lineEnd: e.line_end,
    quote: e.quote,
    href: sourceHref(e.link),
    runLink: null,
    stored: e.link.startsWith("/files/"),
  };
}

export function lines(s: Pick<Source, "lineStart" | "lineEnd">): string {
  if (s.lineStart === null) return "";
  return s.lineEnd && s.lineEnd !== s.lineStart ? `lines ${s.lineStart}–${s.lineEnd}` : `line ${s.lineStart}`;
}

const Open = createContext<(s: Source) => void>(() => {});

/** Opens a source in the evidence panel. */
export const useOpenSource = () => useContext(Open);

export function EvidenceProvider({ children }: { children: ReactNode }) {
  const [source, setSource] = useState<Source | null>(null);
  const open = useCallback((s: Source) => setSource(s), []);
  const s = source;
  const quoted = s?.quote.split("\n") ?? [];
  return (
    <Open.Provider value={open}>
      {children}
      <Sheet open={s !== null} onOpenChange={(o) => !o && setSource(null)}>
        <SheetContent side="right" className="w-full gap-0 overflow-y-auto sm:max-w-xl">
          {s && (
            <>
              <SheetHeader className="border-b">
                <SheetTitle>{s.label}</SheetTitle>
                <SheetDescription>
                  {s.runLink ? "The rows the tools returned, as the model saw them." : "Quoted lines are checked against the file at ingest."}
                </SheetDescription>
              </SheetHeader>
              <div className="space-y-4 p-4">
                <dl className="grid grid-cols-[6.5rem_1fr] gap-x-4 gap-y-2 text-sm">
                  {s.platform && (
                    <>
                      <dt className="text-muted-foreground">Platform</dt>
                      <dd>
                        <PlatformChip platform={s.platform} />
                      </dd>
                    </>
                  )}
                  {s.sourceId && (
                    <>
                      <dt className="text-muted-foreground">Source</dt>
                      <dd className="font-mono text-xs">{s.sourceId}</dd>
                    </>
                  )}
                  <dt className="text-muted-foreground">{s.runLink ? "Result" : "File"}</dt>
                  <dd className={s.runLink ? "" : "font-mono text-xs break-all"}>{s.runLink ? s.title : s.path}</dd>
                </dl>
                {quoted.length > 0 && quoted.some(Boolean) && (
                  <div className="overflow-hidden rounded-lg border">
                    <div className="flex items-center justify-between border-b bg-muted/60 px-3 py-2 text-xs">
                      <span className="truncate font-mono">{s.runLink ? "tool result" : s.path.split("/").pop()}</span>
                      <span className="text-muted-foreground">{lines(s)}</span>
                    </div>
                    <pre className="max-h-[50vh] overflow-auto py-2 font-mono text-xs leading-6">
                      {quoted.map((l, k) => (
                        <span key={k} className="flex bg-primary/10">
                          <span className="w-12 shrink-0 pr-3 text-right text-muted-foreground select-none">
                            {s.lineStart !== null ? s.lineStart + k : ""}
                          </span>
                          <span className="pr-3 whitespace-pre-wrap">{l}</span>
                        </span>
                      ))}
                    </pre>
                  </div>
                )}
                <div className="flex flex-wrap gap-2">
                  {s.runLink ? (
                    <Button asChild>
                      <Link to={s.runLink} onClick={() => setSource(null)}>
                        <FileSearch />
                        See the run
                      </Link>
                    </Button>
                  ) : (
                    <Button asChild>
                      <a href={s.href} target="_blank" rel="noreferrer">
                        <ExternalLink />
                        {s.stored ? "Open the stored file" : "Open the source"}
                      </a>
                    </Button>
                  )}
                  {!s.runLink && (
                    <Button variant="outline" onClick={() => navigator.clipboard?.writeText(s.path)}>
                      <Copy />
                      Copy path
                    </Button>
                  )}
                </div>
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>
    </Open.Provider>
  );
}
