import type { Citation } from "../api/types";
import { CitationChip, citationHref } from "./CitationChip";

function lines(c: Citation): string {
  if (c.line_start === null) return "";
  return c.line_end && c.line_end !== c.line_start ? `lines ${c.line_start}–${c.line_end}` : `line ${c.line_start}`;
}

function Where({ parts }: { parts: (string | null)[] }) {
  const shown = parts.filter(Boolean);
  return shown.length ? <span className="text-muted"> ({shown.join(", ")})</span> : null;
}

export function CitationList({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) return null;
  return (
    <details className="mt-4 border-t border-rule pt-3 text-sm" open={citations.length <= 4}>
      <summary className="cursor-pointer text-muted select-none">
        {citations.length === 1 ? "1 source" : `${citations.length} sources`}
      </summary>
      <ol className="mt-2 space-y-2">
        {citations.map((c) => (
          <li key={c.id} className="flex gap-2">
            <span className="shrink-0">
              <CitationChip citation={c} />
            </span>
            <div className="min-w-0">
              <a href={citationHref(c)} target="_blank" rel="noreferrer" className="wrap-break-word">
                {c.kind === "query" ? "What the index returned for this question" : c.title}
              </a>
              <Where parts={[c.platform, lines(c)]} />
              <p className="mt-0.5 line-clamp-2 wrap-break-word text-muted">{c.quote}</p>
            </div>
          </li>
        ))}
      </ol>
    </details>
  );
}
