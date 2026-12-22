import { useQuery } from "@tanstack/react-query";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { productPath } from "@/paths";
import { getJson } from "@/api/client";
import type { Health } from "@/api/types";
import { AppSidebar, placeOf } from "@/components/app-sidebar";
import { ChatProvider } from "@/components/chat-store";
import { CommandPalette } from "@/components/command-palette";
import { EvidenceProvider } from "@/components/evidence";
import { ThemeToggle } from "@/components/theme";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Chat } from "@/pages/Chat";
import { Brief } from "@/pages/Brief";
import { Coverage } from "@/pages/Coverage";
import { MapPage } from "@/pages/Map";
import { Product } from "@/pages/Product";
import { DeepParse } from "@/pages/DeepParse";
import { Integrations } from "@/pages/Integrations";
import { RunDetail } from "@/pages/RunDetail";
import { Runs } from "@/pages/Runs";
import { Settings } from "@/pages/Settings";
import { SourceProductsPage } from "@/pages/SourceBrowse";
import { Sources } from "@/pages/Sources";

function ApiStatus() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => getJson<Health>("/health"),
    refetchInterval: 30_000,
    retry: false,
  });
  const [tone, label] = health.isPending
    ? ["bg-muted-foreground", "Checking the API"]
    : health.isError
      ? ["bg-destructive", "API not reachable"]
      : health.data.db
        ? ["bg-success", "Live data"]
        : ["bg-warning", "Database not reachable"];
  return (
    <Badge variant="outline" className="gap-1.5 text-muted-foreground" role="status">
      <span className={`size-1.5 rounded-full ${tone}`} aria-hidden="true" />
      {label}
    </Badge>
  );
}

function NotFound() {
  return (
    <div className="mx-auto max-w-3xl p-6">
      <h2 className="text-lg font-semibold">There is no page here.</h2>
      <p className="mt-1 text-muted-foreground">Choose a page in the sidebar.</p>
    </div>
  );
}

/** A source's product had a page of its own; the product page took its place. */
function ToProduct() {
  const { product = "" } = useParams();
  return <Navigate to={productPath(product)} replace />;
}

export function App() {
  const { pathname, search } = useLocation();
  const place = placeOf(pathname);
  // The chat and the map fill the window; other pages scroll.
  const fills = place.to === "/ask" || place.to === "/";
  return (
    <TooltipProvider delayDuration={300}>
      <ChatProvider>
        <EvidenceProvider>
          <SidebarProvider>
            <AppSidebar />
            <SidebarInset className={fills ? "h-svh overflow-hidden" : "min-h-svh"}>
              <header className="sticky top-0 z-10 flex h-14 shrink-0 items-center gap-3 border-b bg-background px-4">
                <SidebarTrigger className="-ml-1" />
                <Separator orientation="vertical" className="h-5! self-center!" />
                <div className="min-w-0 flex-1">
                  <h1 className="truncate text-base leading-tight font-semibold">{place.label}</h1>
                  <p className="hidden truncate text-xs text-muted-foreground sm:block">{place.about}</p>
                </div>
                <CommandPalette />
                <ThemeToggle />
                <ApiStatus />
              </header>
              <main className={fills ? "min-h-0 flex-1" : "flex-1"}>
                <Routes>
                  {/* The chat used to live here: links with a question still reach it. */}
                  <Route
                    path="/"
                    element={new URLSearchParams(search).has("q") ? <Navigate to={`/ask${search}`} replace /> : <MapPage />}
                  />
                  <Route path="/map/:product" element={<MapPage />} />
                  <Route path="/ask" element={<Chat />} />
                  <Route path="/integrations" element={<Integrations />} />
                  <Route path="/coverage" element={<Coverage />} />
                  <Route path="/coverage/products/:name" element={<Product />} />
                  <Route path="/brief" element={<Brief />} />
                  <Route path="/runs" element={<Runs />} />
                  <Route path="/sources" element={<Sources />} />
                  <Route path="/sources/:id" element={<SourceProductsPage />} />
                  <Route path="/sources/:id/products/:product" element={<ToProduct />} />
                  <Route path="/parse" element={<DeepParse />} />
                  <Route path="/settings" element={<Settings />} />
                  <Route path="/runs/:id" element={<RunDetail />} />
                  <Route path="*" element={<NotFound />} />
                </Routes>
              </main>
            </SidebarInset>
          </SidebarProvider>
        </EvidenceProvider>
      </ChatProvider>
    </TooltipProvider>
  );
}
