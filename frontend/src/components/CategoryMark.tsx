import type { Category } from "../api/types";

export const CATEGORY_STYLE: Record<Category, string> = {
  SIEM: "bg-siem text-sheet",
  SOAR: "bg-soar text-sheet",
  Observability: "bg-obs text-sheet",
};

/** A map-legend square: a category, with a count inside when there is one. */
export function CategoryMark({ category, value }: { category: Category | null; value?: number }) {
  const style = category ? CATEGORY_STYLE[category] : "border border-muted text-muted";
  return (
    <span
      className={`inline-flex h-5 min-w-5 items-center justify-center rounded-[3px] px-1 text-[0.7rem] leading-none font-semibold ${style}`}
    >
      {value ?? ""}
    </span>
  );
}

export function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
      {(["SIEM", "SOAR", "Observability"] as Category[]).map((c) => (
        <li key={c} className="flex items-center gap-1.5">
          <CategoryMark category={c} /> {c}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <CategoryMark category={null} /> Use cases not read yet
      </li>
      <li>The number in a square counts integrations.</li>
    </ul>
  );
}
