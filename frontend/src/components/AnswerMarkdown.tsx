import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "@/api/types";
import { fromCitation, useOpenSource } from "./evidence";

const MARKER = /\[(\d+)\](?!\()/g;

export function CitationChip({ citation }: { citation: Citation }) {
  const open = useOpenSource();
  const query = citation.kind === "query";
  return (
    <button
      type="button"
      onClick={() => open(fromCitation(citation))}
      title={query ? "What the index returned" : citation.title}
      aria-label={`Open ${query ? "query result" : "source"} ${citation.id}`}
      className={
        "mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded border px-1 align-[2px] font-mono text-xs font-medium hover:border-primary hover:bg-primary hover:text-primary-foreground " +
        (query ? "border-dashed text-muted-foreground" : "bg-muted text-foreground")
      }
    >
      {citation.id}
    </button>
  );
}

/** The answer as markdown, each [n] marker shown as a chip that opens its source. */
export function AnswerMarkdown({ text, citations }: { text: string; citations: Citation[] }) {
  const byId = new Map(citations.map((c) => [c.id, c]));
  const linked = text.replace(MARKER, (whole, n) => (byId.has(Number(n)) ? `[${n}](cite:${n})` : whole));
  return (
    <div className="answer">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={(url) => (url.startsWith("cite:") ? url : defaultUrlTransform(url))}
        components={{
          a({ href, children }) {
            if (href?.startsWith("cite:")) {
              const c = byId.get(Number(href.slice(5)));
              return c ? <CitationChip citation={c} /> : <>{children}</>;
            }
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
        }}
      >
        {linked}
      </ReactMarkdown>
    </div>
  );
}
