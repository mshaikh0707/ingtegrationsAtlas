import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { getJson } from "../api/client";
import type { RunSummary } from "../api/types";
import { count, dollars, moment, seconds } from "../format";

const KINDS = [
  { value: "", label: "All runs" },
  { value: "ask", label: "Questions" },
  { value: "ingest", label: "Ingests" },
  { value: "brief", label: "Briefs" },
  { value: "eval", label: "Evaluations" },
];

/** What a run was for, in a line. */
export function describe(run: RunSummary): string {
  const input = run.input ?? {};
  if (typeof input.question === "string") return input.question;
  if (run.kind === "ingest") {
    const ids = Array.isArray(input.source_ids) && input.source_ids.length ? input.source_ids.join(", ") : "every source";
    return `Ingest of ${ids}${input.reextract ? ", read again" : ""}`;
  }
  return run.kind;
}

export function Status({ run }: { run: RunSummary }) {
  const style =
    run.status === "ok" ? "text-soar" : run.status === "running" ? "text-contour" : "text-gap font-semibold";
  const label = run.status === "ok" ? "Done" : run.status === "running" ? "Running" : "Failed";
  return (
    <span className={style} title={run.error ?? undefined}>
      {label}
    </span>
  );
}

export function Runs() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") ?? "";
  const runs = useQuery({
    queryKey: ["runs", kind],
    queryFn: () => getJson<RunSummary[]>("/runs", { kind, limit: 100 }),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "running") ? 3000 : false),
  });

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <h1 className="text-3xl font-semibold tracking-tight">Runs</h1>
      <p className="mt-2 max-w-[70ch] text-muted">
        Every question and ingest is recorded with each model call and query it made. Open one to see why an answer
        says what it says.
      </p>
      <label className="mt-6 flex items-center gap-2 text-sm">
        Show
        <select
          value={kind}
          onChange={(e) => setParams(e.target.value ? { kind: e.target.value } : {})}
          className="rounded-md border border-rule bg-sheet px-2 py-1"
        >
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </label>

      {runs.isPending && <p className="mt-6 text-muted">Loading runs…</p>}
      {runs.isError && <p className="mt-6">{runs.error.message}</p>}
      {runs.data?.length === 0 && (
        <p className="mt-6 text-muted">
          No runs yet. <Link to="/">Ask a question</Link> and it appears here.
        </p>
      )}
      {runs.data && runs.data.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-md border border-rule bg-sheet">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-rule text-left">
                <th scope="col" className="px-3 py-2 font-semibold">Started</th>
                <th scope="col" className="px-3 py-2 font-semibold">What</th>
                <th scope="col" className="px-3 py-2 font-semibold">Status</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">Tokens in</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">Tokens out</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">Cost</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">Time</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id} className="border-b border-rule/60 last:border-0 hover:bg-paper">
                  <td className="px-3 py-2 whitespace-nowrap text-muted">{moment(r.started_at)}</td>
                  <td className="max-w-[48ch] px-3 py-2">
                    <Link to={`/runs/${r.id}`} className="line-clamp-2">
                      {describe(r)}
                    </Link>
                  </td>
                  <td className="px-3 py-2">
                    <Status run={r} />
                  </td>
                  <td className="px-3 py-2 text-right">{count(r.input_tokens)}</td>
                  <td className="px-3 py-2 text-right">{count(r.output_tokens)}</td>
                  <td className="px-3 py-2 text-right">{dollars(r.cost_usd)}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">{seconds(r.latency_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
