import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Boxes,
  Database,
  CircleAlert,
  CircleCheck,
  Compass,
  FileText,
  LayoutGrid,
  LoaderCircle,
  type LucideIcon,
  MessageSquare,
  ScanSearch,
  Settings as SettingsIcon,
  Waypoints,
} from "lucide-react";
import { NavLink, useLocation } from "react-router-dom";
import { getJson } from "@/api/client";
import type { Stats } from "@/api/types";
import { useChat } from "@/components/chat-store";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar";
import { count, moment } from "@/format";

export type Place = { to: string; label: string; icon: LucideIcon; about: string };

export const GROUPS: { label: string; places: Place[] }[] = [
  {
    label: "Explore",
    places: [
      { to: "/", label: "Map", icon: Waypoints, about: "How products, APIs, integrations and platforms connect" },
      { to: "/ask", label: "Ask", icon: MessageSquare, about: "Cited answers from indexed integration files" },
      { to: "/integrations", label: "Integrations", icon: Boxes, about: "Every indexed integration and what it implements" },
      { to: "/coverage", label: "Coverage", icon: LayoutGrid, about: "What is indexed, by product, platform and category" },
      { to: "/brief", label: "Build brief", icon: FileText, about: "What a new integration should cover, from other platforms" },
    ],
  },
  {
    label: "Operate",
    places: [
      { to: "/runs", label: "Runs", icon: Activity, about: "Traces, tokens and cost for every question and ingest" },
      { to: "/sources", label: "Sources", icon: Database, about: "Where integrations are read from, and running an ingest" },
      { to: "/parse", label: "Deep parse", icon: ScanSearch, about: "Choose integrations for the model to read file by file" },
      { to: "/settings", label: "Settings", icon: SettingsIcon, about: "LLM providers, the model per role and limits" },
    ],
  },
];

/** The place a path belongs to: /runs/abc is under Runs. */
export function placeOf(path: string): Place {
  const all = GROUPS.flatMap((g) => g.places);
  return all.find((p) => p.to !== "/" && path.startsWith(p.to)) ?? all[0];
}

/** On the Ask entry: a question being answered, or an answer not seen yet. */
function ChatBadge() {
  const { pending, unseen } = useChat();
  if (pending)
    return (
      <SidebarMenuBadge title="Answering a question">
        <LoaderCircle className="size-3.5 text-primary motion-safe:animate-spin" />
        <span className="sr-only">Answering a question</span>
      </SidebarMenuBadge>
    );
  if (unseen)
    return (
      <SidebarMenuBadge title="A new answer">
        <span className="size-2 rounded-full bg-primary" />
        <span className="sr-only">A new answer</span>
      </SidebarMenuBadge>
    );
  return null;
}

function IndexCard() {
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("/stats") });
  const s = stats.data;
  const indexed = s ? s.platforms.filter((p) => s.by_platform[p]).length : 0;
  return (
    <div className="rounded-lg border bg-background p-3 text-xs group-data-[collapsible=icon]:hidden">
      <div className="mb-2 flex items-center gap-2 font-medium">
        {stats.isError ? (
          <>
            <CircleAlert className="size-3.5 text-destructive" />
            API not reachable
          </>
        ) : (
          <>
            <CircleCheck className="size-3.5 text-success" />
            {s ? "Index ready" : "Checking the index"}
          </>
        )}
      </div>
      {s && (
        <dl className="grid grid-cols-2 gap-y-1 text-muted-foreground">
          <dt>Platforms</dt>
          <dd className="text-right text-foreground">
            {indexed} of {s.platforms.length}
          </dd>
          <dt>Integrations</dt>
          <dd className="text-right text-foreground">{count(s.integrations)}</dd>
          <dt>Last ingest</dt>
          <dd className="text-right text-foreground">{s.last_ingest ? moment(s.last_ingest.started_at) : "Never"}</dd>
        </dl>
      )}
    </div>
  );
}

export function AppSidebar() {
  const { pathname } = useLocation();
  const { isMobile, setOpenMobile } = useSidebar();
  const current = placeOf(pathname);
  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="border-b">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild tooltip="IntegrationAtlas">
              <NavLink to="/" onClick={() => isMobile && setOpenMobile(false)}>
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg brand">
                  <Compass className="size-4" />
                </span>
                <span className="grid leading-tight">
                  <span className="font-semibold">IntegrationAtlas</span>
                  <span className="text-xs text-muted-foreground">Integration ecosystem</span>
                </span>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        {GROUPS.map((g) => (
          <SidebarGroup key={g.label}>
            <SidebarGroupLabel>{g.label}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {g.places.map((p) => (
                  <SidebarMenuItem key={p.to}>
                    <SidebarMenuButton asChild isActive={current.to === p.to} tooltip={p.label}>
                      <NavLink to={p.to} end={p.to === "/"} onClick={() => isMobile && setOpenMobile(false)}>
                        <p.icon />
                        <span>{p.label}</span>
                      </NavLink>
                    </SidebarMenuButton>
                    {p.to === "/ask" && <ChatBadge />}
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}
      </SidebarContent>
      <SidebarFooter>
        <IndexCard />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
