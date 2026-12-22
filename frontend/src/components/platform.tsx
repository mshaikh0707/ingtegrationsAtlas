import { Activity, DatabaseZap, Zap, type LucideIcon } from "lucide-react";
import type { Category } from "@/api/types";
import { cn } from "@/lib/utils";

// One colour per platform, set for each theme in index.css. One without a colour gets the muted grey.
const COLOURS: Record<string, string> = {
  "Microsoft Sentinel": "--platform-sentinel",
  Elastic: "--platform-elastic",
  Splunk: "--platform-splunk",
  "Splunk SOAR": "--platform-splunk-soar",
  Datadog: "--platform-datadog",
};

const SHORT: Record<string, string> = { "Microsoft Sentinel": "Sentinel" };

/** The CSS variable holding a platform's colour, for a canvas to read. */
export const platformVariable = (platform: string) => COLOURS[platform] ?? "--muted-foreground";
export const platformColour = (platform: string) => `var(${platformVariable(platform)})`;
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

/** Categories are told apart by icon: colour on these pages means a platform. */
export const CATEGORY_ICON: Record<Category, LucideIcon> = { SIEM: DatabaseZap, SOAR: Zap, Observability: Activity };

export function CategoryBadge({ category, count }: { category: Category; count?: number }) {
  const Icon = CATEGORY_ICON[category];
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-muted px-1.5 py-0.5 text-xs font-medium">
      <Icon className="size-3 text-muted-foreground" aria-hidden="true" />
      {category}
      {count !== undefined && <span className="text-muted-foreground tabular-nums">{count}</span>}
    </span>
  );
}
