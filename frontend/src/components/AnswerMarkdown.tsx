import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "../api/types";
import { CitationChip } from "./CitationChip";

const MARKER = /\[(\d+)\](?!\()/g;

/** The answer as markdown, each [n] marker shown as a chip linking to its source. */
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
