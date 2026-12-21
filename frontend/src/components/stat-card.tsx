import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Card } from "@/components/ui/card";

export function StatCard(props: { label: string; value: ReactNode; icon: LucideIcon; children?: ReactNode }) {
  return (
    <Card className="gap-0 px-4 sm:px-5">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm text-muted-foreground">{props.label}</div>
          <div className="mt-1 text-xl font-semibold tabular-nums sm:text-2xl">{props.value}</div>
        </div>
        <props.icon className="size-5 shrink-0 text-muted-foreground" />
      </div>
      {props.children && <div className="mt-3">{props.children}</div>}
    </Card>
  );
}
