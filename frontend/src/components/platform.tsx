import type { Category } from "@/api/types";
import { cn } from "@/lib/utils";

// One colour per platform, as in the UI mockup. A platform without one gets the muted grey.
const COLOURS: Record<string, string> = {
  "Microsoft Sentinel": "#2b88d8",
  Elastic: "#00a89d",
  Splunk: "#5c9a2e",
  "Splunk SOAR": "#d6337a",
  Datadog: "#7b4fc9",
  "Cortex XSOAR": "#f0642d",
};

const SHORT: Record<string, string> = { "Microsoft Sentinel": "Sentinel" };

export const platformColour = (platform: string) => COLOURS[platform] ?? "var(--muted-foreground)";
export const shortName = (platform: string) => SHORT[platform] ?? platform;

export function PlatformDot({ platform, className }: { platform: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn("inline-block size-2 shrink-0 rounded-full", className)}
      style={{ background: platformColour(platform) }}
    />
  );
}

export function PlatformChip({ platform, short = false }: { platform: string; short?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <PlatformDot platform={platform} />
      {short ? shortName(platform) : platform}
    </span>
  );
}

const CATEGORY_CHART: Record<Category, string> = {
  SIEM: "var(--chart-2)",
  SOAR: "var(--chart-1)",
  Observability: "var(--chart-4)",
};

export const categoryColour = (c: Category) => CATEGORY_CHART[c];

export function CategoryBadge({ category, count }: { category: Category; count?: number }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium">
      <span className="size-1.5 rounded-full" style={{ background: categoryColour(category) }} />
      {category}
      {count !== undefined && <span className="text-muted-foreground tabular-nums">{count}</span>}
    </span>
  );
}
