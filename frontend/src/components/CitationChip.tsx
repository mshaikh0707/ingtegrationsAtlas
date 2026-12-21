import { sourceHref } from "../api/client";
import type { Citation } from "../api/types";

/** Where a citation opens: a query's run page in this app, a source at its lines. */
export function citationHref(c: Citation): string {
  return c.kind === "query" ? c.url : sourceHref(c.url);
}

export function citationLabel(c: Citation): string {
  return c.kind === "query" ? `Query result: ${c.title}` : `${c.title}${c.platform ? `, ${c.platform}` : ""}`;
}

export function CitationChip({ citation }: { citation: Citation }) {
  return (
    <a
      href={citationHref(citation)}
      target="_blank"
      rel="noreferrer"
      title={`${citationLabel(citation)}\n${citation.quote}`}
      aria-label={`Source ${citation.id}: ${citationLabel(citation)}`}
      className={
        "mx-0.5 inline-flex min-w-5 items-center justify-center rounded-sm px-1 align-[0.15em] text-[0.72rem] font-semibold leading-4 no-underline " +
        (citation.kind === "query"
          ? "border border-mark text-mark hover:bg-mark hover:text-sheet"
          : "bg-mark text-sheet hover:bg-ink")
      }
    >
      {citation.id}
    </a>
  );
}
