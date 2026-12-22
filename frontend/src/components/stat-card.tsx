import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Figures that belong together, as one ruled strip rather than separate cards. */
export function StatGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("grid grid-cols-2 gap-px overflow-hidden rounded-xl border bg-border shadow-xs lg:grid-cols-4", className)}>
      {children}
    </div>
  );
}

/** One figure in a StatGrid. */
export function StatCard(props: { label: string; value: ReactNode; icon?: LucideIcon; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="min-w-0 bg-card px-4 py-4 sm:px-5">
      <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
        {props.icon && <props.icon className="size-3.5 shrink-0" aria-hidden="true" />}
        {props.label}
      </div>
      <div className="mt-1.5 text-2xl leading-none font-semibold tracking-tight tabular-nums sm:text-[28px]">{props.value}</div>
      {props.note && <div className="mt-2 text-xs text-muted-foreground">{props.note}</div>}
      {props.children && <div className="mt-3">{props.children}</div>}
    </div>
  );
}
