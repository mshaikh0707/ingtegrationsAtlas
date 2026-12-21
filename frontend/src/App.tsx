import { useQuery } from "@tanstack/react-query";
import { NavLink, Route, Routes } from "react-router-dom";
import { getJson } from "./api/client";
import type { Health } from "./api/types";
import { Chat } from "./pages/Chat";
import { Coverage } from "./pages/Coverage";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";

const PLACES = [
  { to: "/", label: "Ask", end: true },
  { to: "/coverage", label: "Coverage", end: false },
  { to: "/runs", label: "Runs", end: false },
];

function ApiStatus() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => getJson<Health>("/health"),
    refetchInterval: 30_000,
    retry: false,
  });
  const [tone, label] = health.isPending
    ? ["bg-rule", "Checking the API"]
    : health.isError
      ? ["bg-gap", "The API is not reachable"]
      : health.data.db
        ? ["bg-soar", "API and database are up"]
        : ["bg-gap", "The database is not reachable"];
  return (
    <span className="flex items-center gap-2 text-sm text-muted" role="status" title={label}>
      <span className={`h-2.5 w-2.5 rounded-full ${tone}`} aria-hidden="true" />
      <span className="hidden sm:inline">{label}</span>
    </span>
  );
}

function NotFound() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <h1 className="text-2xl font-semibold">There is no page here.</h1>
      <p className="mt-2 text-muted">
        Use the links above to ask a question, see coverage or look through runs.
      </p>
    </div>
  );
}

export function App() {
  return (
    <>
      <header className="sticky top-0 z-10 border-b border-rule bg-paper/95 backdrop-blur">
        <nav className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4 sm:px-6" aria-label="Main">
          <span className="text-lg font-bold tracking-tight">IntegrationAtlas</span>
          <ul className="flex gap-1">
            {PLACES.map((p) => (
              <li key={p.to}>
                <NavLink
                  to={p.to}
                  end={p.end}
                  className={({ isActive }) =>
                    `rounded-md px-3 py-1.5 no-underline ${isActive ? "bg-contour text-sheet" : "hover:bg-sheet"}`
                  }
                >
                  {p.label}
                </NavLink>
              </li>
            ))}
          </ul>
          <span className="ml-auto">
            <ApiStatus />
          </span>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Chat />} />
          <Route path="/coverage" element={<Coverage />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:id" element={<RunDetail />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </>
  );
}
