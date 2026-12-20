import { useQuery } from "@tanstack/react-query";
import { getJson } from "./api/client";

type Health = { status: string; db: boolean };

// Placeholder shell; the four screens arrive in T28-T31.
export function App() {
  const health = useQuery({ queryKey: ["health"], queryFn: () => getJson<Health>("/health") });
  const status = health.isPending
    ? "Checking the API…"
    : health.isError
      ? "The API is not reachable."
      : health.data.db
        ? "API and database are up."
        : "The API is up, but the database is not reachable.";
  return (
    <main className="mx-auto max-w-3xl p-8">
      <h1 className="text-2xl font-semibold">IntegrationAtlas</h1>
      <p className="mt-2 text-slate-600">{status}</p>
    </main>
  );
}
