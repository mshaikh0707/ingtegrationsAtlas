import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  CircleCheck,
  CircleDashed,
  CircleX,
  Cloud,
  Cpu,
  HardDrive,
  KeyRound,
  LoaderCircle,
  PlugZap,
  RotateCcw,
  Save,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { getJson, postJson, putJson } from "@/api/client";
import type {
  ProviderTestResult,
  SettingsChange,
  SettingsProvider,
  SettingsResponse,
  SettingsRole,
  SettingsSaved,
} from "@/api/types";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { count } from "@/format";

type Draft = { env: Record<string, string | null>; roles: Record<string, string>; limits: Record<string, number>; agent_role?: string; extract_role?: string };
const EMPTY: Draft = { env: {}, roles: {}, limits: {} };
const OTHER = "__other";

const LIMITS: [string, string, number, number][] = [
  ["agent_max_tool_calls", "Max tool calls per answer", 1, 50],
  ["tool_max_rows", "Rows per tool result", 5, 500],
  ["tool_max_chars", "Characters per tool result", 1000, 100000],
  ["extract_input_chars", "Characters per extraction", 2000, 200000],
];

const FAMILY: Record<string, { label: string; about: string }> = {
  agent: { label: "Chat answers", about: "Which agent role answers questions and writes briefs" },
  extract: { label: "Deep parsing", about: "Which extract role reads chosen integrations" },
};

// Which role of each family a preset turns on, and the providers it needs.
const PRESETS: { id: string; label: string; icon: typeof Cloud; agent: string; extract: string }[] = [
  { id: "hosted", label: "All hosted", icon: Cloud, agent: "agent", extract: "extract" },
  { id: "local", label: "All local", icon: HardDrive, agent: "agent_local", extract: "extract_local" },
  { id: "mixed", label: "Local parsing, hosted chat", icon: Cpu, agent: "agent", extract: "extract_local" },
  { id: "session", label: "This session parses", icon: Bot, agent: "agent", extract: "extract_session" },
];

const isEmpty = (d: Draft) =>
  !Object.keys(d.env).length && !Object.keys(d.roles).length && !Object.keys(d.limits).length && !d.agent_role && !d.extract_role;

function useSettled<T>(value: T, ms = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

const groupIcon = (p: SettingsProvider) => (p.id === "session" ? Bot : p.group === "cloud" ? Cloud : p.group === "local" ? HardDrive : KeyRound);

function Status({ p, test, pending, removing }: { p: SettingsProvider; test?: ProviderTestResult; pending: boolean; removing: boolean }) {
  const [Icon, tone, label] = pending
    ? [LoaderCircle, "text-muted-foreground", "Testing"]
    : removing
      ? [TriangleAlert, "text-warning", "Removed on save"]
      : test
        ? test.ok
          ? [CircleCheck, "text-success", test.checked === "request" ? "Connected" : "Filled in"]
          : [CircleX, "text-destructive", "Not working"]
        : p.configured
          ? [CircleCheck, "text-muted-foreground", "Set up"]
          : [CircleDashed, "text-muted-foreground", "Not set up"];
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 text-xs ${tone}`} role="status">
      <Icon className={`size-3.5 ${pending ? "animate-spin" : ""}`} aria-hidden="true" />
      {label}
    </span>
  );
}

function ProviderCard({
  p,
  draft,
  setEnv,
  test,
  onTest,
  testing,
}: {
  p: SettingsProvider;
  draft: Draft;
  setEnv: (env: string, value: string | null | undefined) => void;
  test?: ProviderTestResult;
  onTest: () => void;
  testing: boolean;
}) {
  const Icon = groupIcon(p);
  const anySaved = p.fields.some((f) => f.is_set);
  const removing = anySaved && p.fields.every((f) => draft.env[f.env] === null);
  return (
    <Card className="gap-0 py-0">
      <CardContent className="flex h-full flex-col gap-3 p-5">
        <div className="flex items-start gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted">
            <Icon className="size-4" aria-hidden="true" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="font-medium">{p.name}</div>
            <div className="text-xs text-muted-foreground">{p.about}</div>
          </div>
          <Status p={p} test={test} pending={testing} removing={removing} />
        </div>
        {p.fields.map((f) => {
          const id = `f-${f.env}`;
          const typed = draft.env[f.env];
          const placeholder = f.secret
            ? f.is_set
              ? f.last4
                ? `Saved, ends in ${f.last4}`
                : "Saved"
              : f.placeholder || "Paste a key"
            : f.placeholder;
          return (
            <div key={f.env} className="space-y-1.5">
              <Label htmlFor={id}>
                {f.label}
                {!f.required && <span className="font-normal text-muted-foreground">(optional)</span>}
              </Label>
              <Input
                id={id}
                type={f.secret ? "password" : "text"}
                autoComplete="off"
                spellCheck={false}
                value={typed ?? (f.secret ? "" : (f.value ?? ""))}
                placeholder={placeholder}
                className={f.secret ? "" : "font-mono text-sm"}
                onChange={(e) => {
                  const v = e.target.value;
                  setEnv(f.env, f.secret ? (v ? v : undefined) : v === (f.value ?? "") ? undefined : v);
                }}
              />
              <p className="font-mono text-[11px] text-muted-foreground">{f.env}</p>
            </div>
          );
        })}
        {p.note && <p className="text-xs text-muted-foreground">{p.note}</p>}
        {test && !test.ok && <p className="text-xs text-destructive">{test.message}</p>}
        {test?.ok && <p className="text-xs text-muted-foreground">{test.message}</p>}
        {p.fields.length > 0 && (
          <div className="mt-auto flex flex-wrap gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={onTest} disabled={testing}>
              <PlugZap />
              {p.testable ? "Test connection" : "Check fields"}
            </Button>
            {anySaved &&
              (removing ? (
                <Button variant="ghost" size="sm" onClick={() => p.fields.forEach((f) => setEnv(f.env, undefined))}>
                  <RotateCcw />
                  Keep
                </Button>
              ) : (
                <Button variant="ghost" size="sm" onClick={() => p.fields.forEach((f) => setEnv(f.env, null))}>
                  <Trash2 />
                  Remove
                </Button>
              ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function ModelPicker({ r, value, providers, onChange }: { r: SettingsRole; value: string; providers: SettingsProvider[]; onChange: (v: string) => void }) {
  const known = providers.some((p) => p.models.some((m) => m.id === value));
  const [custom, setCustom] = useState(!known);
  const id = `r-${r.role}`;
  if (custom)
    return (
      <div className="flex gap-2">
        <Input id={id} aria-label={`Model id for ${r.role}`} value={value} onChange={(e) => onChange(e.target.value.trim())} className="min-w-56 font-mono text-xs" />
        {known || providers.some((p) => p.models.length) ? (
          <Button variant="ghost" size="sm" onClick={() => setCustom(false)}>
            List
          </Button>
        ) : null}
      </div>
    );
  return (
    <Select value={value} onValueChange={(v) => (v === OTHER ? setCustom(true) : onChange(v))}>
      <SelectTrigger id={id} aria-label={`Model for ${r.role}`} className="w-full min-w-56">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {providers
          .filter((p) => p.models.length)
          .map((p) => (
            <SelectGroup key={p.id}>
              <SelectLabel>
                {p.name}
                {!p.configured && " (set up first)"}
              </SelectLabel>
              {p.models.map((m) => (
                <SelectItem key={m.id} value={m.id} disabled={!p.configured && m.id !== value}>
                  {m.label}
                </SelectItem>
              ))}
            </SelectGroup>
          ))}
        <SelectGroup>
          <SelectItem value={OTHER}>Other model id…</SelectItem>
        </SelectGroup>
      </SelectContent>
    </Select>
  );
}

const price = (r: SettingsRole) =>
  r.price_input === null || r.price_output === null ? (
    <span className="text-xs text-muted-foreground">Not in the price table</span>
  ) : r.price_input === 0 && r.price_output === 0 ? (
    <span className="text-xs text-muted-foreground">$0 (placeholder or local)</span>
  ) : (
    <span className="text-xs tabular-nums">
      ${r.price_input} in · ${r.price_output} out
    </span>
  );

export function Settings() {
  const client = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => getJson<SettingsResponse>("/settings") });
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [tests, setTests] = useState<Record<string, ProviderTestResult>>({});
  const [testing, setTesting] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState<string | null>(null);
  const settled = useSettled(draft);

  const preview = useQuery({
    queryKey: ["settings", "preview", settled],
    queryFn: () => putJson<SettingsSaved>("/settings", { ...settled, dry_run: true } satisfies SettingsChange),
    enabled: settings.isSuccess,
    retry: false,
  });

  const save = useMutation({
    mutationFn: () => putJson<SettingsSaved>("/settings", draft satisfies SettingsChange),
    onSuccess: (r) => {
      setDraft(EMPTY);
      setTests({});
      setSavedNote(r.saved ? `Saved ${r.changed.join(", ")}. It applies from the next question or ingest.` : "Nothing to save.");
      void client.invalidateQueries({ queryKey: ["settings"] });
      void client.invalidateQueries({ queryKey: ["selection"] });
    },
  });

  // Models a test found (local models) join the choices before they are saved.
  const providers = useMemo(() => {
    const list = settings.data?.providers ?? [];
    return list.map((p) => {
      const found = tests[p.id]?.models ?? [];
      const ids = new Set(p.models.map((m) => m.id));
      return { ...p, models: [...p.models, ...found.filter((m) => !ids.has(m.id))] };
    });
  }, [settings.data, tests]);

  if (settings.isPending)
    return (
      <div className="mx-auto max-w-6xl space-y-4 p-6">
        <Skeleton className="h-40" />
        <Skeleton className="h-72" />
      </div>
    );
  if (settings.isError)
    return (
      <div className="mx-auto max-w-6xl p-6">
        <Alert variant="destructive">
          <AlertTitle>Settings could not be loaded</AlertTitle>
          <AlertDescription>{settings.error.message}</AlertDescription>
        </Alert>
      </div>
    );
  const s = settings.data;

  const edit = (fn: (d: Draft) => Draft) => {
    setSavedNote(null);
    setDraft((d) => fn(structuredClone(d)));
  };
  const setEnv = (env: string, value: string | null | undefined) =>
    edit((d) => {
      if (value === undefined) delete d.env[env];
      else d.env[env] = value;
      return d;
    });
  const runTest = async (p: SettingsProvider) => {
    setTesting(p.id);
    const values = Object.fromEntries(p.fields.flatMap((f) => (typeof draft.env[f.env] === "string" && draft.env[f.env] ? [[f.env, draft.env[f.env] as string]] : [])));
    try {
      const r = await postJson<ProviderTestResult>("/settings/test", { provider: p.id, values });
      setTests((t) => ({ ...t, [p.id]: r }));
    } catch (e) {
      setTests((t) => ({ ...t, [p.id]: { ok: false, checked: "request", message: (e as Error).message, models: [] } }));
    } finally {
      setTesting(null);
    }
  };

  const roleOf = (family: "agent" | "extract") => (family === "agent" ? (draft.agent_role ?? s.agent_role) : (draft.extract_role ?? s.extract_role));
  const setFamily = (family: "agent" | "extract", role: string) =>
    edit((d) => {
      const saved = family === "agent" ? s.agent_role : s.extract_role;
      const key = family === "agent" ? "agent_role" : "extract_role";
      if (role === saved) delete d[key];
      else d[key] = role;
      return d;
    });
  const inUse = (r: SettingsRole) => (r.family ? roleOf(r.family) === r.role : true);
  const providerOf = (model: string) => providers.find((p) => p.models.some((m) => m.id === model) || model.split("/")[0] === p.models[0]?.id.split("/")[0]);
  const unready = s.roles.filter((r) => inUse(r)).flatMap((r) => {
    const p = providerOf(draft.roles[r.role] ?? r.model);
    return p && !p.configured ? [`${r.role} uses ${p.name}, which is not set up`] : [];
  });
  const dirty = !isEmpty(draft);
  const groups: [string, SettingsProvider[]][] = [
    ["Direct and local", providers.filter((p) => p.group !== "cloud")],
    ["Claude through your cloud account", providers.filter((p) => p.group === "cloud")],
  ];

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-muted-foreground">
          Every model call goes through the atlas.llm gateway (LiteLLM). Set up a provider, then choose a model for each role. Save writes{" "}
          <code className="font-mono text-xs">config/models.yaml</code> and <code className="font-mono text-xs">.env</code> on the server and applies from the next run, with no
          restart.
        </p>
        {dirty && <Badge>Unsaved changes</Badge>}
      </div>

      {groups.map(([label, list]) => (
        <section key={label} className="space-y-2" aria-label={label}>
          <h2 className="text-sm font-medium text-muted-foreground">{label}</h2>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {list.map((p) => (
              <ProviderCard key={p.id} p={p} draft={draft} setEnv={setEnv} test={tests[p.id]} testing={testing === p.id} onTest={() => void runTest(p)} />
            ))}
          </div>
          {label.startsWith("Claude through") && (
            <p className="text-xs text-muted-foreground">Model ids follow LiteLLM's naming. Check the exact id or deployment name in your cloud console before saving.</p>
          )}
        </section>
      ))}

      <Card>
        <CardHeader>
          <CardTitle>Which roles run</CardTitle>
          <CardDescription>Chat and deep parsing each have a hosted and a local role; the one in use is set in .env. The other roles always run as listed below.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {PRESETS.map(({ id, label, icon: Icon, agent, extract }) => (
              <Button
                key={id}
                variant={roleOf("agent") === agent && roleOf("extract") === extract ? "default" : "secondary"}
                size="sm"
                onClick={() => {
                  setFamily("agent", agent);
                  setFamily("extract", extract);
                }}
              >
                <Icon />
                {label}
              </Button>
            ))}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {(["agent", "extract"] as const).map((family) => (
              <div key={family} className="space-y-1.5">
                <Label htmlFor={`fam-${family}`}>{FAMILY[family].label}</Label>
                <Select value={roleOf(family)} onValueChange={(v) => setFamily(family, v)}>
                  <SelectTrigger id={`fam-${family}`} className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(family === "agent" ? s.agent_roles : s.extract_roles).map((role) => {
                      const r = s.roles.find((x) => x.role === role);
                      return (
                        <SelectItem key={role} value={role}>
                          <span className="font-mono text-xs">{role}</span>
                          <span className="text-muted-foreground">{r ? (draft.roles[role] ?? r.model) : ""}</span>
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
                <p className="text-xs text-muted-foreground">{FAMILY[family].about}</p>
              </div>
            ))}
          </div>
          {unready.length > 0 && (
            <Alert>
              <TriangleAlert />
              <AlertTitle>A role in use has no provider set up</AlertTitle>
              <AlertDescription>
                <ul className="list-disc pl-4">
                  {unready.map((u) => (
                    <li key={u}>{u}</li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          )}
        </CardContent>
      </Card>

      <Card className="gap-0 pb-0">
        <CardHeader className="pb-4">
          <CardTitle>Model per role</CardTitle>
          <CardDescription>Models are grouped by provider; a provider that is not set up cannot be chosen. "Other model id" takes any LiteLLM model string.</CardDescription>
        </CardHeader>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-6">Role</TableHead>
              <TableHead>Used for</TableHead>
              <TableHead>Model</TableHead>
              <TableHead>Tools</TableHead>
              <TableHead className="pr-6">Price per 1M tokens</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {s.roles.map((r) => (
              <TableRow key={r.role}>
                <TableCell className="pl-6 align-top">
                  <code className="font-mono text-xs">{r.role}</code>
                  {r.family && (
                    <div className="mt-1">
                      {inUse(r) ? (
                        <Badge variant="outline" className="border-success/40 text-success">
                          In use
                        </Badge>
                      ) : (
                        <Badge variant="outline" className="text-muted-foreground">
                          Not in use
                        </Badge>
                      )}
                    </div>
                  )}
                </TableCell>
                <TableCell className="align-top text-sm whitespace-normal">{r.about}</TableCell>
                <TableCell className="align-top">
                  <ModelPicker
                    r={r}
                    value={draft.roles[r.role] ?? r.model}
                    providers={providers}
                    onChange={(v) =>
                      edit((d) => {
                        if (v === r.model) delete d.roles[r.role];
                        else d.roles[r.role] = v;
                        return d;
                      })
                    }
                  />
                  <div className="mt-1 font-mono text-[11px] text-muted-foreground">{draft.roles[r.role] ?? r.model}</div>
                </TableCell>
                <TableCell className="align-top">
                  {r.family === "agent" ? <Badge variant="outline">{r.tool_mode}</Badge> : <span className="text-xs text-muted-foreground">{r.output === "json_schema" ? "JSON" : "Text"}</span>}
                </TableCell>
                <TableCell className="pr-6 align-top">{price(r)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Embeddings and limits</CardTitle>
            <CardDescription>Embeddings always run on this machine.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2">
              <div className="text-sm font-medium">Embeddings</div>
              <div className="flex items-center gap-2 rounded-md border px-3 py-2">
                <Cpu className="size-4 text-muted-foreground" aria-hidden="true" />
                <span className="font-mono text-xs">{s.embeddings}</span>
              </div>
            </div>
            {LIMITS.map(([key, label, min, max]) => {
              const value = draft.limits[key] ?? s.limits[key];
              const bad = !Number.isInteger(value) || value < min || value > max;
              return (
                <div key={key} className="space-y-1.5">
                  <Label htmlFor={`l-${key}`}>{label}</Label>
                  <Input
                    id={`l-${key}`}
                    type="number"
                    min={min}
                    max={max}
                    value={Number.isNaN(value) ? "" : value}
                    aria-invalid={bad}
                    onChange={(e) =>
                      edit((d) => {
                        const n = e.target.valueAsNumber;
                        if (n === s.limits[key]) delete d.limits[key];
                        else d.limits[key] = n;
                        return d;
                      })
                    }
                  />
                  <p className={`text-xs ${bad ? "text-destructive" : "text-muted-foreground"}`}>
                    {count(min)} to {count(max)}
                  </p>
                </div>
              );
            })}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Preview</CardTitle>
            <CardDescription>
              {preview.data?.changed.length ? `Save changes ${preview.data.changed.join(", ")}.` : "What Save writes. Nothing has changed yet."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {preview.isError ? (
              <Alert variant="destructive">
                <AlertTitle>This change cannot be saved</AlertTitle>
                <AlertDescription>{preview.error.message}</AlertDescription>
              </Alert>
            ) : (
              <>
                <pre className="max-h-80 overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-5">{preview.data?.models_yaml ?? "…"}</pre>
                <pre className="overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-5">{preview.data?.env_preview ?? "…"}</pre>
              </>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-3">
        {savedNote && (
          <span className="text-sm text-success" role="status">
            {savedNote}
          </span>
        )}
        {save.isError && <span className="text-sm text-destructive">{save.error.message}</span>}
        <Button
          variant="outline"
          onClick={() => {
            setDraft(EMPTY);
            setTests({});
            setSavedNote(null);
          }}
          disabled={!dirty}
        >
          Discard
        </Button>
        <Button onClick={() => save.mutate()} disabled={!dirty || save.isPending || preview.isError}>
          {save.isPending ? <LoaderCircle className="animate-spin" /> : <Save />}
          Save settings
        </Button>
      </div>
    </div>
  );
}
