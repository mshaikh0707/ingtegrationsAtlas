import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Boxes,
  CircleCheck,
  Copy,
  FileCode,
  FolderGit2,
  Globe,
  ListChecks,
  LoaderCircle,
  Package,
  Play,
  Plus,
  ScanSearch,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getJson, postJson } from "@/api/client";
import { CATEGORIES, type Category, type ProfileCheck, type RunSummary, type SourceRow, type SourcesResponse } from "@/api/types";
import { PlatformDot } from "@/components/platform";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { count, listed, moment, plural } from "@/format";

type Mode = SourceRow["fetch_mode"];

const MODES: Record<Mode, { label: string; icon: typeof Globe }> = {
  git: { label: "Git repository", icon: FolderGit2 },
  git_org: { label: "Git repositories", icon: FolderGit2 },
  archive_dir: { label: "Package folder", icon: Package },
  http_docs: { label: "Web pages", icon: Globe },
};

/** A length of time in words: "45 s", "7 min", "1 h 5 min". */
function duration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** Re-renders every second while active, for elapsed times. */
function useTick(active: boolean) {
  const [, setNow] = useState(0);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
}

function copy(textToCopy: string) {
  void navigator.clipboard?.writeText(textToCopy);
}

const isWeb = (s: string) => /^https?:\/\//.test(s);

function Location({ value }: { value: string }) {
  return isWeb(value) ? (
    <a
      href={value}
      target="_blank"
      rel="noreferrer"
      className="block truncate font-mono text-xs text-muted-foreground hover:underline"
      title={value}
    >
      {value.replace(/^https?:\/\//, "")}
    </a>
  ) : (
    <span className="block truncate font-mono text-xs text-muted-foreground" title={value}>
      {value}
    </span>
  );
}

/** What a source points at when its location is not a list of URLs to show. */
function Version({ s }: { s: SourceRow }) {
  if (s.fetch_mode === "git") {
    if (!s.last_commit) return <span className="text-muted-foreground">Not fetched</span>;
    const repo = s.locations[0];
    const short = s.last_commit.slice(0, 7);
    return repo?.startsWith("https://github.com/") ? (
      <a href={`${repo}/commit/${s.last_commit}`} target="_blank" rel="noreferrer" className="font-mono hover:underline">
        {short}
      </a>
    ) : (
      <span className="font-mono">{short}</span>
    );
  }
  if (s.fetch_mode === "git_org") return <span>{s.locations.length > 1 ? plural(s.locations.length, "repo") : "Organisation"}</span>;
  if (s.fetch_mode === "archive_dir") return <span>{plural(s.packages ?? 0, "package")}</span>;
  return <span>{plural(s.locations.length, "page")}</span>;
}

/** The one thing to know about a source before running it, if anything. */
function Note({ s }: { s: SourceRow }) {
  let note: ReactNode = null;
  if (s.fetch_mode === "archive_dir" && !s.packages)
    note = (
      <>
        No packages in <code className="font-mono">{s.locations[0]}</code> yet. Put the <code className="font-mono">.tgz</code> or{" "}
        <code className="font-mono">.spl</code> files there, then run ingest.
      </>
    );
  else if (s.fetch_mode === "http_docs" && s.locations.length === 0) note = "No pages are listed in its profile yet.";
  else if (s.profile_changed) note = "Its profile changed since the last ingest. Run ingest to read it again with the new rules.";
  else if (s.last_run?.status && s.last_run.status !== "ok") note = s.last_run.error ?? `The last ingest ended as ${s.last_run.status}.`;
  if (!note) return null;
  return (
    <p className="flex gap-2 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
      <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warning" />
      <span>{note}</span>
    </p>
  );
}

function StatusIcon({ s }: { s: SourceRow }) {
  if (!s.last_run) return <Badge variant="outline">Not read yet</Badge>;
  if (s.profile_changed) return <Badge variant="outline">Profile changed</Badge>;
  if (s.last_run.status === "ok" && s.integrations === 0 && !s.last_run.counts.pages) return <Badge variant="outline">Nothing read</Badge>;
  if (s.last_run.status === "ok")
    return (
      <span className="text-success" title={`Last ingest OK, ${moment(s.last_run.started_at)}`}>
        <CircleCheck className="size-4" />
      </span>
    );
  return (
    <span className="text-warning" title={s.last_run.error ?? s.last_run.status}>
      <TriangleAlert className="size-4" />
    </span>
  );
}

function SourceCard({ s, onOpen, onIngest, busy }: { s: SourceRow; onOpen: () => void; onIngest: () => void; busy: boolean }) {
  const { icon: Icon, label } = MODES[s.fetch_mode];
  return (
    <Card className="gap-3 px-5">
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted">
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 font-medium">
            <PlatformDot platform={s.platform} />
            <span className="truncate">{s.platform}</span>
          </div>
          {s.locations.length > 0 ? <Location value={s.locations[0]} /> : <span className="text-xs text-muted-foreground">{label}</span>}
          {s.locations.length > 1 && <span className="text-xs text-muted-foreground">and {plural(s.locations.length - 1, "more")}</span>}
        </div>
        <StatusIcon s={s} />
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Badge variant="secondary" className="font-mono">
          {s.id}
        </Badge>
        <Badge variant="outline">{label}</Badge>
        {s.ref !== "HEAD" && <Badge variant="outline">{s.ref}</Badge>}
        {s.categories.map((c) => (
          <Badge key={c} variant="outline">
            {c}
          </Badge>
        ))}
      </div>
      <div className="grid grid-cols-3 gap-2 border-t pt-3 text-xs">
        <div>
          <div className="text-muted-foreground">Integrations</div>
          <div className="text-base font-semibold tabular-nums">{count(s.integrations)}</div>
        </div>
        <div className="min-w-0">
          <div className="text-muted-foreground">{s.fetch_mode === "git" ? "Commit" : "Holds"}</div>
          <div className="truncate pt-0.5 text-sm">
            <Version s={s} />
          </div>
        </div>
        <div>
          <div className="text-muted-foreground">Last ingest</div>
          <div className="pt-0.5 text-sm">{s.last_run ? moment(s.last_run.started_at) : "Never"}</div>
        </div>
      </div>
      <Note s={s} />
      <div className="mt-auto flex flex-wrap gap-1">
        {s.integrations > 0 && (
          <Button variant="outline" size="sm" asChild>
            <Link to={`/sources/${encodeURIComponent(s.id)}`}>
              <Boxes />
              Browse products
            </Link>
          </Button>
        )}
        {s.fetch_mode !== "http_docs" && (
          <Button variant="outline" size="sm" asChild>
            <Link to={`/sources/${encodeURIComponent(s.id)}?tab=available`}>
              <ListChecks />
              Choose integrations
            </Link>
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={onOpen}>
          <FileCode />
          Profile
        </Button>
        <Button variant="ghost" size="sm" onClick={onIngest} disabled={busy}>
          <Play />
          Ingest
        </Button>
      </div>
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] items-baseline gap-3 py-1.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

const COUNT_LABELS: [string, string][] = [
  ["available", "Available"],
  ["new", "New"],
  ["changed", "Changed"],
  ["skipped", "Unchanged"],
  ["failed", "Failed"],
  ["removed", "Removed"],
  ["pages", "Pages"],
];

function Counts({ counts }: { counts: Record<string, unknown> }) {
  const shown = COUNT_LABELS.filter(([k]) => typeof counts[k] === "number");
  if (shown.length === 0) return <p className="text-muted-foreground">No counts recorded.</p>;
  return (
    <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
      {shown.map(([k, label]) => (
        <div key={k} className="rounded-lg border px-3 py-2">
          <div className="text-xs text-muted-foreground">{label}</div>
          <div className={`text-lg font-semibold tabular-nums ${k === "failed" && Number(counts[k]) > 0 ? "text-destructive" : ""}`}>
            {count(Number(counts[k]))}
          </div>
        </div>
      ))}
    </div>
  );
}

function SourceSheet({ s, onClose }: { s: SourceRow | null; onClose: () => void }) {
  return (
    <Sheet open={s !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full gap-0 overflow-y-auto sm:max-w-2xl">
        {s && (
          <>
            <SheetHeader className="border-b">
              <SheetTitle>
                {s.platform} <span className="font-mono text-sm font-normal text-muted-foreground">{s.id}</span>
              </SheetTitle>
              <SheetDescription>
                <code className="font-mono">config/sources/{s.id}.yaml</code>
              </SheetDescription>
            </SheetHeader>
            <div className="space-y-6 p-4">
              <dl className="divide-y">
                <Fact label="Fetch">
                  {MODES[s.fetch_mode].label}
                  {s.ref !== "HEAD" && `, ${s.ref}`}
                </Fact>
                <Fact label={s.fetch_mode === "http_docs" ? "Pages" : "Location"}>
                  {s.locations.length ? (
                    s.locations.map((l) => <Location key={l} value={l} />)
                  ) : (
                    <span className="text-muted-foreground">None listed</span>
                  )}
                </Fact>
                {s.fetch_mode !== "http_docs" && (
                  <Fact label="One integration">
                    <code className="font-mono text-xs">{s.unit_glob}</code>
                    {s.unit_require.length > 0 && (
                      <span className="text-muted-foreground">, with {listed(s.unit_require.map((r) => `${r}`))}</span>
                    )}
                  </Fact>
                )}
                <Fact label="File roles">{s.roles.length ? s.roles.join(", ") : <span className="text-muted-foreground">None</span>}</Fact>
                <Fact label="Rules for">{s.rules.length ? s.rules.join(", ") : <span className="text-muted-foreground">None</span>}</Fact>
                <Fact label="Read in full">
                  {s.deep_if === "focus_product"
                    ? "Integrations of focus products"
                    : s.deep_if === "all"
                      ? "Every integration"
                      : s.deep_if === "none"
                        ? "None"
                        : listed(s.deep_if as string[])}
                  {s.deep > 0 && <span className="text-muted-foreground">, {count(s.deep)} so far</span>}
                </Fact>
                {s.llm_hint && <Fact label="Model hint">{s.llm_hint}</Fact>}
                <Fact label="In the index">
                  {plural(s.integrations, "integration")}
                  {s.removed > 0 && <span className="text-muted-foreground">, {count(s.removed)} removed upstream</span>}
                  {s.failed > 0 && <span className="text-destructive">, {count(s.failed)} failed</span>}
                </Fact>
              </dl>

              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="font-medium">Last ingest</h3>
                  {s.last_run && (
                    <Button variant="ghost" size="sm" asChild>
                      <Link to={`/runs/${s.last_run.run_id}`}>
                        <ScanSearch />
                        View trace
                      </Link>
                    </Button>
                  )}
                </div>
                {s.last_run ? (
                  <>
                    <p className="text-muted-foreground">
                      {moment(s.last_run.started_at)}
                      {s.last_run.ended_at &&
                        `, ${duration(Date.parse(s.last_run.ended_at) - Date.parse(s.last_run.started_at))} for the whole run`}
                      {typeof s.last_run.counts.fetch_s === "number" &&
                        `; fetching this source took ${duration(s.last_run.counts.fetch_s * 1000)}`}
                      .
                    </p>
                    <Counts counts={s.last_run.counts} />
                  </>
                ) : (
                  <p className="text-muted-foreground">Never ingested.</p>
                )}
              </section>

              <section className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="font-medium">Profile</h3>
                  <Button variant="outline" size="sm" onClick={() => copy(s.profile)}>
                    <Copy />
                    Copy
                  </Button>
                </div>
                <pre className="max-h-112 overflow-auto rounded-lg bg-muted p-4 font-mono text-xs leading-5">{s.profile}</pre>
              </section>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

const LIMIT = 20; // integrations per source the dialog suggests

function IngestDialog({
  open,
  sources,
  preset,
  lastFull,
  onClose,
  onStarted,
}: {
  open: boolean;
  sources: SourceRow[];
  preset: string[];
  lastFull: RunSummary | null;
  onClose: () => void;
  onStarted: (runId: string) => void;
}) {
  const [picked, setPicked] = useState<string[]>(preset);
  const [again, setAgain] = useState(false);
  const [limited, setLimited] = useState(true);
  const [typed, setTyped] = useState(String(LIMIT));
  const limit = /^\d+$/.test(typed.trim()) ? Number(typed) : 0;
  const bad = limited && limit < 1;
  // A limit never removes: say so when more than that is already indexed.
  const above = limited && !bad ? sources.filter((s) => picked.includes(s.id) && s.integrations > limit) : [];
  useEffect(() => {
    if (open) {
      setPicked(preset);
      setAgain(false);
      setLimited(true);
      setTyped(String(LIMIT));
    }
  }, [open, preset]);
  const start = useMutation({
    mutationFn: () =>
      postJson<{ run_id: string }>("/ingest", {
        source_ids: picked.length === sources.length ? [] : picked,
        reextract: again,
        limit: limited ? limit : null,
      }),
    onSuccess: (r) => onStarted(r.run_id),
  });
  const toggle = (id: string, on: boolean) => setPicked((p) => (on ? [...p, id] : p.filter((x) => x !== id)));
  const took = lastFull?.latency_ms ?? (lastFull?.ended_at ? Date.parse(lastFull.ended_at) - Date.parse(lastFull.started_at) : null);

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Run ingest</DialogTitle>
          <DialogDescription>
            Fetches each source picked here over the network, then reads only integrations whose files changed since the last run.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="mb-2 text-sm font-medium">Sources</legend>
            {sources.map((s) => (
              <div key={s.id} className="flex items-center gap-2">
                <Checkbox id={`ing-${s.id}`} checked={picked.includes(s.id)} onCheckedChange={(v) => toggle(s.id, v === true)} />
                <Label htmlFor={`ing-${s.id}`} className="font-normal">
                  <PlatformDot platform={s.platform} />
                  {s.platform}
                  <span className="font-mono text-xs text-muted-foreground">{s.id}</span>
                </Label>
              </div>
            ))}
          </fieldset>
          <fieldset className="space-y-2">
            <legend className="mb-2 text-sm font-medium">How many integrations?</legend>
            <div className="flex items-center gap-2">
              <input
                type="radio"
                id="ing-some"
                name="ing-limit"
                className="size-4 accent-primary"
                checked={limited}
                onChange={() => setLimited(true)}
              />
              <Label htmlFor="ing-some" className="font-normal">
                Up to
              </Label>
              <Input
                type="number"
                min={1}
                inputMode="numeric"
                value={typed}
                onChange={(e) => {
                  setTyped(e.target.value);
                  setLimited(true);
                }}
                aria-label="Integrations per source"
                aria-invalid={bad}
                aria-describedby="ing-limit-note"
                className="h-8 w-20"
              />
              <span className="text-sm">per source</span>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="radio"
                id="ing-all"
                name="ing-limit"
                className="size-4 accent-primary"
                checked={!limited}
                onChange={() => setLimited(false)}
              />
              <Label htmlFor="ing-all" className="font-normal">
                Every integration
              </Label>
            </div>
            <p id="ing-limit-note" className={`text-xs ${bad ? "text-destructive" : "text-muted-foreground"}`}>
              {bad
                ? "Enter a whole number, 1 or more."
                : !limited
                  ? "Reads everything a source has, which can be hundreds of integrations each."
                  : above.length
                    ? `More than ${limit} are already indexed for ${listed(above.map((s) => s.platform))}. Only ${limit} of them are read, and none are removed.`
                    : "Those already indexed count towards it. New ones are added in this order: Deep parse choices, focus products, then by folder name."}
            </p>
          </fieldset>
          <div className="flex items-start gap-2">
            <Checkbox id="ing-again" checked={again} onCheckedChange={(v) => setAgain(v === true)} className="mt-0.5" />
            <Label htmlFor="ing-again" className="block font-normal leading-snug">
              Read unchanged integrations again
              <span className="block text-xs text-muted-foreground">Needed after a change in how files are read.</span>
            </Label>
          </div>
          {took !== null && <p className="text-xs text-muted-foreground">The last ingest of every source took {duration(took)}.</p>}
          {start.isError && (
            <Alert variant="destructive">
              <TriangleAlert />
              <AlertTitle>The ingest did not start</AlertTitle>
              <AlertDescription>{start.error.message}</AlertDescription>
            </Alert>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => start.mutate()} disabled={picked.length === 0 || bad || start.isPending}>
            {start.isPending ? <LoaderCircle className="motion-safe:animate-spin" /> : <Play />}
            {picked.length === sources.length ? "Ingest every source" : `Ingest ${plural(picked.length, "source")}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

type Draft = {
  id: string;
  platform: string;
  categories: Category[];
  mode: Mode;
  location: string;
  ref: string;
  unit: string;
  manifest: string;
  name: string;
  version: string;
};

const BLANK: Draft = {
  id: "",
  platform: "",
  categories: ["SIEM"],
  mode: "git",
  location: "",
  ref: "main",
  unit: "*",
  manifest: "manifest.json",
  name: "name",
  version: "version",
};

const q = (s: string) => JSON.stringify(s);

/** A starting profile from the form; roles and rules can be added in the text. */
function draftYaml(d: Draft): string {
  const lines = [
    `id: ${d.id || "new_source"}`,
    `platform: ${q(d.platform || "New platform")}`,
    `default_categories: [${d.categories.join(", ")}]`,
  ];
  const many = d.location
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);
  if (d.mode === "git") lines.push(`fetch: {mode: git, repo: ${q(many[0] ?? "")}, ref: ${q(d.ref || "HEAD")}}`);
  if (d.mode === "git_org") lines.push(`fetch: {mode: git_org, repos: [${many.map(q).join(", ")}], ref: ${q(d.ref || "HEAD")}}`);
  if (d.mode === "archive_dir") lines.push(`fetch: {mode: archive_dir, path: ${q(many[0] ?? "")}}`);
  if (d.mode === "http_docs") {
    lines.push("fetch:", "  mode: http_docs", "  urls:", ...many.map((u) => `    - {url: ${q(u)}}`));
    if (many.length === 0) lines[lines.length - 1] = "  urls: []";
    lines.push("depth: {deep_if: none}");
    return `${lines.join("\n")}\n`;
  }
  const manifest = d.manifest || "manifest.json";
  lines.push(
    `unit: {glob: ${q(d.unit || ".")}, require: [${q(manifest)}]}`,
    "roles:",
    `  manifest: [${q(manifest)}]`,
    "rules:",
    `  name: [{role: manifest, jmespath: ${q(d.name || "name")}}]`,
  );
  if (d.version) lines.push(`  version: [{role: manifest, jmespath: ${q(d.version)}}]`);
  return `${lines.join("\n")}\n`;
}

const LOCATION_HELP: Record<Mode, [string, string]> = {
  git: ["Repository URL", "https://github.com/org/integrations"],
  git_org: ["Repository URLs, one per line", "https://github.com/org/connector-a\nhttps://github.com/org/connector-b"],
  archive_dir: ["Folder under the data folder", "vendor_packages"],
  http_docs: ["Page URLs, one per line", "https://docs.example.com/integrations/okta"],
};

function AddSourceDialog({ open, onClose, sources }: { open: boolean; onClose: () => void; sources: SourceRow[] }) {
  const [d, setD] = useState<Draft>(BLANK);
  const [text, setText] = useState(draftYaml(BLANK));
  const [edited, setEdited] = useState(false);
  const set = (patch: Partial<Draft>) => {
    const next = { ...d, ...patch };
    setD(next);
    setText(draftYaml(next));
    setEdited(false);
    check.reset();
  };
  const check = useMutation({ mutationFn: (profile: string) => postJson<ProfileCheck>("/sources/check", { profile }) });
  const result = check.data;
  const fileId = result?.id ?? (d.id || "new_source");
  const [label, placeholder] = LOCATION_HELP[d.mode];
  const from = (id: string) => {
    const s = sources.find((x) => x.id === id);
    if (!s) return;
    setText(s.profile);
    setEdited(true);
    check.reset();
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Add a source</DialogTitle>
          <DialogDescription>
            A source is one profile file in <code className="font-mono">config/sources/</code>. Fill in the form for a starting profile,
            check it, then save it in the repository. Nothing is saved from here.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-5 md:grid-cols-2">
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="src-id">Source id</Label>
                <Input
                  id="src-id"
                  value={d.id}
                  onChange={(e) => set({ id: e.target.value })}
                  placeholder="vendor_connectors"
                  className="font-mono"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="src-platform">Platform</Label>
                <Input
                  id="src-platform"
                  value={d.platform}
                  onChange={(e) => set({ platform: e.target.value })}
                  placeholder="Platform name"
                />
              </div>
            </div>
            <fieldset className="space-y-1.5">
              <legend className="text-sm font-medium">Default categories</legend>
              <div className="flex gap-4 pt-1">
                {CATEGORIES.map((c) => (
                  <div key={c} className="flex items-center gap-2">
                    <Checkbox
                      id={`src-cat-${c}`}
                      checked={d.categories.includes(c)}
                      onCheckedChange={(v) => set({ categories: v === true ? [...d.categories, c] : d.categories.filter((x) => x !== c) })}
                    />
                    <Label htmlFor={`src-cat-${c}`} className="font-normal">
                      {c}
                    </Label>
                  </div>
                ))}
              </div>
            </fieldset>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="src-mode">Fetched from</Label>
                <Select value={d.mode} onValueChange={(v) => set({ mode: v as Mode })}>
                  <SelectTrigger id="src-mode" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(Object.keys(MODES) as Mode[]).map((m) => (
                      <SelectItem key={m} value={m}>
                        {MODES[m].label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              {(d.mode === "git" || d.mode === "git_org") && (
                <div className="space-y-1.5">
                  <Label htmlFor="src-ref">Branch or tag</Label>
                  <Input
                    id="src-ref"
                    value={d.ref}
                    onChange={(e) => set({ ref: e.target.value })}
                    placeholder="main"
                    className="font-mono"
                  />
                </div>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="src-location">{label}</Label>
              {d.mode === "git_org" || d.mode === "http_docs" ? (
                <Textarea
                  id="src-location"
                  rows={3}
                  value={d.location}
                  onChange={(e) => set({ location: e.target.value })}
                  placeholder={placeholder}
                  className="font-mono text-xs"
                />
              ) : (
                <Input
                  id="src-location"
                  value={d.location}
                  onChange={(e) => set({ location: e.target.value })}
                  placeholder={placeholder}
                  className="font-mono"
                />
              )}
            </div>
            {d.mode !== "http_docs" && (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="src-unit">One integration per folder</Label>
                    <Input
                      id="src-unit"
                      value={d.unit}
                      onChange={(e) => set({ unit: e.target.value })}
                      placeholder="packages/*"
                      className="font-mono"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="src-manifest">Its manifest file</Label>
                    <Input
                      id="src-manifest"
                      value={d.manifest}
                      onChange={(e) => set({ manifest: e.target.value })}
                      placeholder="manifest.json"
                      className="font-mono"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="src-name">Name key in it</Label>
                    <Input
                      id="src-name"
                      value={d.name}
                      onChange={(e) => set({ name: e.target.value })}
                      placeholder="title"
                      className="font-mono"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="src-version">Version key in it</Label>
                    <Input
                      id="src-version"
                      value={d.version}
                      onChange={(e) => set({ version: e.target.value })}
                      placeholder="version"
                      className="font-mono"
                    />
                  </div>
                </div>
              </>
            )}
          </div>
          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <Label htmlFor="src-yaml">Profile</Label>
              <Select value="" onValueChange={from}>
                <SelectTrigger size="sm" className="w-auto" aria-label="Start from a configured profile">
                  <SelectValue placeholder="Start from a configured profile" />
                </SelectTrigger>
                <SelectContent>
                  {sources.map((s) => (
                    <SelectItem key={s.id} value={s.id}>
                      {s.platform} ({s.id})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Textarea
              id="src-yaml"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setEdited(true);
                check.reset();
              }}
              spellCheck={false}
              wrap="off"
              className="min-h-72 flex-1 font-mono text-xs leading-5"
            />
            <p className="text-xs text-muted-foreground">
              {edited
                ? "Edited by hand: changing the form replaces it."
                : "Add roles and rules for use cases, endpoints and field mappings by hand."}
            </p>
            {check.isError && <p className="text-sm text-destructive">{check.error.message}</p>}
            {result && (
              <Alert variant={result.ok ? "default" : "destructive"}>
                {result.ok ? <ShieldCheck /> : <TriangleAlert />}
                <AlertTitle>{result.ok ? "The profile is valid" : `${plural(result.problems.length, "problem")} to fix`}</AlertTitle>
                <AlertDescription>
                  {result.ok ? (
                    <span>
                      Save it as <code className="font-mono">config/sources/{fileId}.yaml</code>
                      {result.exists && ", replacing the profile of that name"}, restart the API, then run ingest for it.
                    </span>
                  ) : (
                    <ul className="list-disc space-y-0.5 pl-4">
                      {result.problems.map((p) => (
                        <li key={p} className="wrap-break-word">
                          {p}
                        </li>
                      ))}
                    </ul>
                  )}
                </AlertDescription>
              </Alert>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => copy(text)}>
            <Copy />
            Copy profile
          </Button>
          <Button onClick={() => check.mutate(text)} disabled={check.isPending}>
            {check.isPending ? <LoaderCircle className="motion-safe:animate-spin" /> : <ShieldCheck />}
            Check profile
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function IngestCard({ running, last }: { running: RunSummary | null; last: RunSummary | null }) {
  useTick(running !== null);
  if (running) {
    const ids = running.input?.source_ids;
    const what = Array.isArray(ids) && ids.length ? listed(ids as string[]) : "every source";
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <LoaderCircle className="size-4 text-primary motion-safe:animate-spin" />
            Ingest running
          </CardTitle>
          <CardDescription>
            Reading {what} for {duration(Date.now() - Date.parse(running.started_at))}. Its counts appear here when it finishes.
          </CardDescription>
          <CardAction>
            <Button variant="outline" size="sm" asChild>
              <Link to={`/runs/${running.id}`}>
                <ScanSearch />
                Follow the run
              </Link>
            </Button>
          </CardAction>
        </CardHeader>
      </Card>
    );
  }
  if (!last) return null;
  const took = last.ended_at ? Date.parse(last.ended_at) - Date.parse(last.started_at) : null;
  const ids = last.input?.source_ids;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {last.status === "ok" ? <CircleCheck className="size-4 text-success" /> : <TriangleAlert className="size-4 text-warning" />}
          Last ingest {last.status === "ok" ? "finished" : last.status}
        </CardTitle>
        <CardDescription>
          {moment(last.started_at)}
          {took !== null && `, ${duration(took)}`}, {Array.isArray(ids) && ids.length ? listed(ids as string[]) : "every source"}
          {Array.isArray(last.input?.units) ? `, ${plural(last.input.units.length, "chosen integration")}` : ""}
          {last.input?.list_only ? ", list updated only" : ""}
          {typeof last.input?.limit === "number" ? `, up to ${count(last.input.limit)} per source` : ""}
          {last.input?.reextract ? ", every integration read again" : ""}.{last.error && ` ${last.error}`}
        </CardDescription>
        <CardAction>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/runs/${last.id}`}>
              <ScanSearch />
              View trace
            </Link>
          </Button>
        </CardAction>
      </CardHeader>
      {last.counts && (
        <CardContent>
          <Counts counts={last.counts} />
        </CardContent>
      )}
    </Card>
  );
}

export function Sources() {
  const client = useQueryClient();
  const [opened, setOpened] = useState<string | null>(null);
  const [ingest, setIngest] = useState<string[] | null>(null);
  const [adding, setAdding] = useState(false);

  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: () => getJson<SourcesResponse>("/sources"),
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const running = sources.data?.running ?? null;
  const last = useQuery({
    queryKey: ["runs", "ingest", "last", running?.id ?? null],
    queryFn: () => getJson<RunSummary[]>("/runs", { kind: "ingest", limit: 20 }),
  });
  const finished = (last.data ?? []).filter((r) => r.status !== "running");
  const lastFull = finished.find((r) => !(r.input?.source_ids as string[] | null)?.length) ?? null;

  // When a run ends, refresh what depends on the index.
  const [wasRunning, setWasRunning] = useState<string | null>(null);
  useEffect(() => {
    if (running && wasRunning !== running.id) setWasRunning(running.id);
    if (!running && wasRunning) {
      setWasRunning(null);
      void client.invalidateQueries({ queryKey: ["stats"] });
      void client.invalidateQueries({ queryKey: ["runs"] });
    }
  }, [running, wasRunning, client]);

  const list = sources.data?.sources ?? [];
  const all = useMemo(() => list.map((s) => s.id), [list]);
  const shown = list.find((s) => s.id === opened) ?? null;
  const total = list.reduce((n, s) => n + s.integrations, 0);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-muted-foreground">
          {sources.data ? `${plural(list.length, "source")} configured, ${count(total)} integrations indexed. ` : ""}
          Each source is one profile in <code className="font-mono text-xs">config/sources/</code>. An ingest fetches it and reads only the
          integrations whose files changed.
        </p>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setAdding(true)}>
            <Plus />
            Add source
          </Button>
          <Button onClick={() => setIngest(all)} disabled={!sources.data || running !== null}>
            {running ? <LoaderCircle className="motion-safe:animate-spin" /> : <Play />}
            {running ? "Ingest running" : "Run ingest"}
          </Button>
        </div>
      </div>

      {sources.isPending && <p className="text-muted-foreground">Loading sources…</p>}
      {sources.isError && <p className="text-destructive">{sources.error.message}</p>}
      <IngestCard running={running} last={finished[0] ?? null} />

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {list.map((s) => (
          <SourceCard key={s.id} s={s} busy={running !== null} onOpen={() => setOpened(s.id)} onIngest={() => setIngest([s.id])} />
        ))}
      </div>

      <SourceSheet s={shown} onClose={() => setOpened(null)} />
      <IngestDialog
        open={ingest !== null}
        sources={list}
        preset={ingest ?? []}
        lastFull={lastFull}
        onClose={() => setIngest(null)}
        onStarted={() => {
          setIngest(null);
          void client.invalidateQueries({ queryKey: ["sources"] });
        }}
      />
      <AddSourceDialog open={adding} onClose={() => setAdding(false)} sources={list} />
    </div>
  );
}
