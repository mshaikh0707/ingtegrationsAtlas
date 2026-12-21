import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getJson, sourceHref } from "../api/client";
import { CATEGORIES, type Category, type CoverageCell, type CoverageResponse, type IntegrationRow } from "../api/types";
import { CategoryMark, Legend } from "../components/CategoryMark";
import { count, listed, plural } from "../format";

const SHOWN = 200; // product rows drawn at once

type Picked = { product: string; platform: string };
type Gap = { have: Category | ""; missing: Category | "" };

function Select<T extends string>(props: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      {props.label}
      <select
        value={props.value}
        onChange={(e) => props.onChange(e.target.value as T)}
        className="rounded-md border border-rule bg-sheet px-2 py-1"
      >
        {props.options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function Integrations({ picked, onClose }: { picked: Picked; onClose: () => void }) {
  const rows = useQuery({
    queryKey: ["integrations", picked],
    queryFn: () => getJson<IntegrationRow[]>("/integrations", picked),
  });
  return (
    <aside className="rounded-md border border-contour bg-sheet p-4" aria-live="polite">
      <div className="flex items-start justify-between gap-2">
        <h2 className="font-semibold">
          {picked.product} on {picked.platform}
        </h2>
        <button type="button" onClick={onClose} className="text-sm text-muted underline">
          Close
        </button>
      </div>
      {rows.isPending && <p className="mt-2 text-muted">Loading…</p>}
      {rows.isError && <p className="mt-2">{rows.error.message}</p>}
      {rows.data?.length === 0 && <p className="mt-2 text-muted">No integration is indexed for this pair.</p>}
      <ul className="mt-3 space-y-3">
        {rows.data?.map((r) => (
          <li key={r.integration_id}>
            <a href={sourceHref(r.url)} target="_blank" rel="noreferrer" className="font-semibold">
              {r.name}
            </a>
            <p className="text-sm text-muted">
              {r.version ? `Version ${r.version}` : "Version unknown"}, {plural(r.use_cases, "use case")},{" "}
              {r.layer === "deep" ? "fully read" : "read from its listing"}
            </p>
            {r.categories.length > 0 && (
              <p className="mt-1 flex gap-1">
                {r.categories.map((c) => (
                  <span key={c} className="flex items-center gap-1 text-xs text-muted">
                    <CategoryMark category={c} /> {c}
                  </span>
                ))}
              </p>
            )}
          </li>
        ))}
      </ul>
      <Link
        to={`/?q=${encodeURIComponent(`What does ${picked.product} do on ${picked.platform}, and which version?`)}`}
        className="mt-4 inline-block text-sm text-contour"
      >
        Ask about {picked.product} on {picked.platform}
      </Link>
    </aside>
  );
}

function Cell({ cells, onPick, picked }: { cells: CoverageCell[]; onPick: () => void; picked: boolean }) {
  if (cells.length === 0)
    return (
      <span className="text-rule" aria-label="none">
        ·
      </span>
    );
  const label = cells
    .map((c) => `${c.category ?? "use cases not read yet"}: ${plural(c.integrations, "integration")}`)
    .join("; ");
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={picked}
      title={label}
      aria-label={label}
      className={`flex gap-1 rounded-md p-1 hover:bg-paper ${picked ? "outline-2 outline-contour" : ""}`}
    >
      {cells.map((c) => (
        <CategoryMark key={c.category ?? "none"} category={c.category} value={c.integrations} />
      ))}
    </button>
  );
}

export function Coverage() {
  const [focusOnly, setFocusOnly] = useState(true);
  const [gap, setGap] = useState<Gap>({ have: "", missing: "" });
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<Picked | null>(null);

  const coverage = useQuery({
    queryKey: ["coverage", focusOnly],
    queryFn: () => getJson<CoverageResponse>("/coverage", { focus_only: focusOnly }),
  });

  const view = useMemo(() => {
    if (!coverage.data) return null;
    const { cells, platforms, products } = coverage.data;
    const at = new Map<string, CoverageCell[]>();
    const has = new Map<string, Set<Category | null>>();
    for (const c of cells) {
      const key = `${c.product}\u0000${c.platform}`;
      at.set(key, [...(at.get(key) ?? []), c]);
      has.set(c.product, (has.get(c.product) ?? new Set()).add(c.category));
    }
    const needle = search.trim().toLowerCase();
    const rows = products.filter((p) => {
      const mine = has.get(p) ?? new Set();
      if (gap.have && !mine.has(gap.have)) return false;
      if (gap.missing && mine.has(gap.missing)) return false;
      return !needle || p.toLowerCase().includes(needle);
    });
    return { at, platforms, rows };
  }, [coverage.data, gap, search]);

  const options = (none: string) => [
    { value: "" as const, label: none },
    ...CATEGORIES.map((c) => ({ value: c, label: c })),
  ];
  const totals = coverage.data?.totals ?? {};
  const unindexed = coverage.data?.platforms.filter((p) => !totals[p]) ?? [];

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
      <h1 className="text-3xl font-semibold tracking-tight">Coverage</h1>
      {coverage.data && (
        <p className="mt-2 max-w-[70ch] text-muted">
          Which platforms have an integration for each product, by category.{" "}
          {unindexed.length > 0 &&
            `${listed(unindexed)} ${unindexed.length === 1 ? "is" : "are"} not indexed yet, so ${unindexed.length === 1 ? "its column is" : "their columns are"} empty for now, not proof of a gap.`}
        </p>
      )}

      <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3">
        <Select
          label="Products"
          value={focusOnly ? "focus" : "all"}
          options={[
            { value: "focus", label: "Focus products" },
            { value: "all", label: "All products" },
          ]}
          onChange={(v) => {
            setFocusOnly(v === "focus");
            setPicked(null);
          }}
        />
        <Select label="With" value={gap.have} options={options("any category")} onChange={(have) => setGap({ ...gap, have })} />
        <Select
          label="Without"
          value={gap.missing}
          options={options("no condition")}
          onChange={(missing) => setGap({ ...gap, missing })}
        />
        <button
          type="button"
          onClick={() => setGap({ have: "SIEM", missing: "SOAR" })}
          className="text-sm text-contour underline"
        >
          SIEM but no SOAR
        </button>
        <label className="flex items-center gap-2 text-sm">
          Find
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Product name"
            className="w-40 rounded-md border border-rule bg-sheet px-2 py-1"
          />
        </label>
      </div>
      <div className="mt-3">
        <Legend />
      </div>

      {coverage.isPending && <p className="mt-6 text-muted">Loading coverage…</p>}
      {coverage.isError && <p className="mt-6">{coverage.error.message}</p>}

      {view && (
        <div className="mt-6 flex flex-col gap-6 lg:flex-row lg:items-start">
          <div className="min-w-0 flex-1">
            <p className="mb-2 text-sm text-muted">
              {view.rows.length === 0
                ? "No product matches these filters."
                : view.rows.length > SHOWN
                  ? `Showing ${SHOWN} of ${count(view.rows.length)} products. Find one by name to narrow the list.`
                  : plural(view.rows.length, "product")}
            </p>
            <div className="overflow-x-auto rounded-md border border-rule bg-sheet">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-rule">
                    <th scope="col" className="sticky left-0 bg-sheet px-3 py-2 text-left font-semibold">
                      Product
                    </th>
                    {view.platforms.map((p) => (
                      <th
                        key={p}
                        scope="col"
                        className={`px-3 py-2 text-left align-bottom font-semibold ${totals[p] ? "" : "bg-gap/10"}`}
                      >
                        {p}
                        <span className={`block text-xs font-normal ${totals[p] ? "text-muted" : "text-gap"}`}>
                          {totals[p] ? `${count(totals[p])} indexed` : "Not indexed yet"}
                        </span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {view.rows.slice(0, SHOWN).map((product) => (
                    <tr key={product} className="border-b border-rule/60 last:border-0">
                      <th scope="row" className="sticky left-0 bg-sheet px-3 py-1.5 text-left font-normal">
                        {product}
                      </th>
                      {view.platforms.map((platform) => (
                        <td key={platform} className={`px-2 py-1 ${totals[platform] ? "" : "bg-gap/10"}`}>
                          <Cell
                            cells={view.at.get(`${product}\u0000${platform}`) ?? []}
                            picked={picked?.product === product && picked.platform === platform}
                            onPick={() => setPicked({ product, platform })}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div className="lg:sticky lg:top-20 lg:w-80">
            {picked ? (
              <Integrations picked={picked} onClose={() => setPicked(null)} />
            ) : (
              <p className="text-sm text-muted">Choose a square to list the integrations behind it.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
