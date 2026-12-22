/** What the map's side panel says about the thing that is selected. */
import { ArrowRight, Boxes, ExternalLink, FileSearch, FileText, MessageSquare, Package, X } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Evidence, Graph, GraphProduct, ProductGraph } from "@/api/types";
import { fromEvidence, useOpenSource } from "@/components/evidence";
import { CategoryBadge, PlatformDot, shortName } from "@/components/platform";
import { Button } from "@/components/ui/button";
import { count, listed, plural } from "@/format";
import type { Box } from "@/map/connect";
import { integrationsOf, readable, schemaName, useCases } from "@/map/model";
import { productMapPath, productPath } from "@/paths";

export function Head({ kind, title, onClose, children }: { kind: ReactNode; title: string; onClose: () => void; children?: ReactNode }) {
  return (
    <div className="border-b px-5 pt-4 pb-4">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-lg leading-snug font-semibold break-words">{title}</h2>
          <div className="mt-0.5 text-sm text-muted-foreground">{kind}</div>
        </div>
        <Button variant="ghost" size="icon-sm" className="-mr-2" onClick={onClose} aria-label="Close details" title="Close details">
          <X />
        </Button>
      </div>
      {children && <div className="mt-3 flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="px-5 py-4 not-last:border-b">
      <h3 className="text-sm font-semibold">{title}</h3>
      {note && <p className="mt-0.5 text-xs text-muted-foreground">{note}</p>}
      <div className="mt-2.5">{children}</div>
    </section>
  );
}

function Proof({ evidence, what }: { evidence: Evidence | undefined; what: string }) {
  const open = useOpenSource();
  if (!evidence) return null;
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      onClick={() => open(fromEvidence(evidence))}
      aria-label={`Evidence for ${what}`}
      title="See the source lines"
    >
      <FileSearch className="text-muted-foreground" />
    </Button>
  );
}

function Row({ children, proof }: { children: ReactNode; proof?: ReactNode }) {
  return (
    <li className="flex min-h-9 items-center gap-2 py-1 text-sm">
      <div className="min-w-0 flex-1">{children}</div>
      {proof}
    </li>
  );
}

function AskAbout({ question }: { question: string }) {
  return (
    <Button variant="outline" size="sm" asChild>
      <Link to={`/ask?q=${encodeURIComponent(question)}`}>
        <MessageSquare />
        Ask about it
      </Link>
    </Button>
  );
}

/** A product picked on the ecosystem map. */
export function ProductPanel({
  p,
  graph,
  onPlatform,
  onClose,
}: {
  p: GraphProduct;
  graph: Graph;
  onPlatform: (p: string) => void;
  onClose: () => void;
}) {
  const absent = graph.platforms.filter((x) => !p.links.some((l) => l.platform === x.platform));
  const gaps = absent.filter((x) => x.indexed).map((x) => x.platform);
  const unread = absent.filter((x) => !x.indexed).map((x) => x.platform);
  const total = useCases(p);
  return (
    <>
      <Head
        kind={`${plural(integrationsOf(p), "integration")} on ${plural(p.links.length, "platform")}, ${total ? plural(total, "use case") : "use cases unknown"}`}
        title={p.product}
        onClose={onClose}
      >
        <Button size="sm" asChild>
          <Link to={productMapPath(p.product)}>
            Open architecture
            <ArrowRight />
          </Link>
        </Button>
        <Button variant="outline" size="sm" asChild>
          <Link to={productPath(p.product)}>
            <Package />
            Product page
          </Link>
        </Button>
      </Head>
      <Section title="Platforms">
        <ul className="space-y-3">
          {p.links.map((l) => (
            <li key={l.platform}>
              <button
                type="button"
                onClick={() => onPlatform(l.platform)}
                className="flex w-full items-center gap-2 text-left text-sm font-medium hover:underline"
              >
                <PlatformDot platform={l.platform} className="size-2.5" />
                <span className="flex-1">{l.platform}</span>
                <span className="font-normal text-muted-foreground">{plural(l.integrations, "integration")}</span>
              </button>
              <ul className="mt-1 pl-[18px] text-sm text-muted-foreground">
                {l.capabilities.map((c) => (
                  <li key={`${c.type}${c.category}`} className="flex justify-between gap-3">
                    <span>{readable(c.type)}</span>
                    <span className="tabular-nums">{count(c.use_cases)}</span>
                  </li>
                ))}
                {!l.capabilities.length && <li>Use cases unknown</li>}
              </ul>
            </li>
          ))}
        </ul>
      </Section>
      {absent.length > 0 && (
        <Section title="Not connected">
          <ul>
            {gaps.map((g) => (
              <Row
                key={g}
                proof={
                  <Button variant="outline" size="sm" asChild>
                    <Link to={`/brief?${new URLSearchParams({ product: p.product, platform: g })}`}>
                      <FileText />
                      Build brief
                    </Link>
                  </Button>
                }
              >
                No integration found on {shortName(g)}
              </Row>
            ))}
            {unread.map((g) => (
              <Row key={g}>
                <span className="text-muted-foreground">{shortName(g)} is not indexed yet, so this is unknown</span>
              </Row>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

/** A platform picked on the ecosystem map. */
export function PlatformPanel({
  name,
  graph,
  onProduct,
  onClose,
}: {
  name: string;
  graph: Graph;
  onProduct: (p: string) => void;
  onClose: () => void;
}) {
  const platform = graph.platforms.find((p) => p.platform === name);
  if (!platform) return null;
  const here = graph.products.filter((p) => p.links.some((l) => l.platform === name));
  const shared = here.filter((p) => p.links.length > 1).sort((a, b) => b.links.length - a.links.length || useCases(b) - useCases(a));
  const mappings = Object.entries(platform.schemas);
  const most = Math.max(1, ...mappings.map(([, n]) => n));
  const others = graph.platforms
    .filter((o) => o.indexed && o.platform !== name)
    .map((o) => ({ name: o.platform, n: shared.filter((p) => p.links.some((l) => l.platform === o.platform)).length }))
    .sort((a, b) => b.n - a.n);
  if (!platform.indexed)
    return (
      <>
        <Head kind="Platform, configured but not indexed yet" title={name} onClose={onClose} />
        <Section title="Nothing read so far" note="What it covers is unknown until its source is read.">
          <Button size="sm" asChild>
            <Link to="/sources">Open Sources</Link>
          </Button>
        </Section>
      </>
    );
  return (
    <>
      <Head kind={`${plural(platform.integrations, "integration")} for ${plural(here.length, "product")}`} title={name} onClose={onClose}>
        <Button variant="outline" size="sm" asChild>
          <Link to={`/integrations?platform=${encodeURIComponent(name)}`}>
            <Boxes />
            See its integrations
          </Link>
        </Button>
      </Head>
      <Section title="Products in common" note={`${count(here.length - shared.length)} of its products are on no other indexed platform.`}>
        <ul>
          {others.map((o) => (
            <li key={o.name} className="flex items-center gap-2 py-1 text-sm">
              <PlatformDot platform={o.name} className="size-2.5" />
              <span className="flex-1">{o.name}</span>
              <span className="text-muted-foreground tabular-nums">{count(o.n)}</span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Where fields are mapped" note={mappings.length ? "Field mappings per target schema." : undefined}>
        {mappings.length ? (
          <ul className="space-y-2">
            {mappings.map(([schema, n]) => (
              <li key={schema} className="text-sm">
                <div className="flex justify-between gap-3">
                  <span>{schemaName(schema)}</span>
                  <span className="text-muted-foreground tabular-nums">{count(n)}</span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-muted">
                  <div className="h-full min-w-1 rounded-full bg-foreground/60" style={{ width: `${(n / most) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No field mappings found.</p>
        )}
      </Section>
      <Section title="Most widely shared">
        <ul>
          {shared.slice(0, 12).map((p) => (
            <li key={p.product}>
              <ProductButton p={p} onClick={() => onProduct(p.product)} />
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}

export function ProductButton({ p, onClick }: { p: GraphProduct; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="-mx-2 flex w-[calc(100%+1rem)] items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent"
    >
      <span className="min-w-0 flex-1 truncate">{p.product}</span>
      <span className="flex gap-1" title={listed(p.links.map((l) => l.platform))}>
        {p.links.map((l) => (
          <PlatformDot key={l.platform} platform={l.platform} />
        ))}
        <span className="sr-only">on {listed(p.links.map((l) => l.platform))}</span>
      </span>
      <span className="w-9 text-right text-xs text-muted-foreground tabular-nums" title="Use cases">
        {count(useCases(p))}
      </span>
    </button>
  );
}

/** A box picked on a product's architecture. */
export function BoxPanel({ b, g, onClose }: { b: Box; g: ProductGraph; onClose: () => void }) {
  const proof = (id: number | null, what: string) => <Proof evidence={id === null ? undefined : g.evidence[id]} what={what} />;
  const members = g.integrations.filter((i) => b.members.includes(i.integration_id));
  const nameOf = new Map(g.integrations.map((i) => [i.integration_id, i]));
  const through = (id: number) => {
    const i = nameOf.get(id);
    return i ? (
      <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <PlatformDot platform={i.platform} />
        <span className="truncate">{i.name}</span>
      </span>
    ) : null;
  };
  const endpointRows = (endpoints: ProductGraph["endpoints"], showWho: boolean) => (
    <ul className="divide-y">
      {endpoints.map((e) => (
        <Row key={e.endpoint_id} proof={proof(e.evidence_id, e.path_template)}>
          <div className="font-mono text-xs break-all">
            {e.method && <span className="font-semibold">{e.method} </span>}
            {e.path_template}
          </div>
          {showWho && through(e.integration_id)}
        </Row>
      ))}
    </ul>
  );
  const auths = (endpoints: ProductGraph["endpoints"]) => {
    const known = [...new Set(endpoints.map((e) => e.auth).filter((a) => a && a !== "unknown"))] as string[];
    return known.length ? listed(known.map(readable)) : "Unknown";
  };
  const memberRows = (
    <ul>
      {members.map((i) => (
        <Row key={i.integration_id} proof={proof(i.evidence_id, i.name)}>
          <Link to={`/integrations?open=${i.integration_id}`} className="flex items-center gap-2 hover:underline">
            <PlatformDot platform={i.platform} className="size-2.5" />
            <span className="truncate">{i.name}</span>
          </Link>
        </Row>
      ))}
    </ul>
  );

  switch (b.kind) {
    case "integration": {
      const i = b.integration;
      const own = <T extends { integration_id: number }>(rows: T[]) => rows.filter((r) => r.integration_id === i.integration_id);
      const endpoints = own(g.endpoints);
      const capabilities = own(g.capabilities);
      const schemas = own(g.schemas);
      const scopes = own(g.scopes);
      return (
        <>
          <Head
            title={i.name}
            kind={`Integration on ${i.platform}, ${i.version ? `version ${i.version}` : "version unknown"}. ${i.layer === "deep" ? "Its code was read." : "Only its listing was read."}`}
            onClose={onClose}
          >
            <Button size="sm" asChild>
              <Link to={`/integrations?open=${i.integration_id}`}>
                <ExternalLink />
                Full details
              </Link>
            </Button>
            <AskAbout question={`What does the ${i.name} integration on ${i.platform} do, and which version is it?`} />
          </Head>
          <Section title="What it does">
            {capabilities.length ? (
              <ul className="divide-y">
                {capabilities.map((c) => (
                  <Row key={`${c.type}${c.category}`} proof={proof(c.evidence_id, readable(c.type))}>
                    <div className="flex items-center gap-2 font-medium">
                      {readable(c.type)}
                      {c.category && <CategoryBadge category={c.category} />}
                    </div>
                    <div className="text-xs text-muted-foreground" title={c.names.join("\n")}>
                      {c.names.slice(0, 4).join(", ")}
                      {c.names.length > 4 && ` and ${count(c.names.length - 4)} more`}
                    </div>
                  </Row>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">Unknown: no use case could be read.</p>
            )}
          </Section>
          <Section title="APIs it calls" note={endpoints.length ? `Sign-in: ${auths(endpoints)}` : undefined}>
            {endpoints.length ? (
              endpointRows(endpoints, false)
            ) : (
              <p className="text-sm text-muted-foreground">Unknown: no API call could be read.</p>
            )}
            {scopes.length > 0 && (
              <ul className="mt-2 border-t pt-2">
                {scopes.map((s) => (
                  <Row key={s.scope} proof={proof(s.evidence_id, s.scope)}>
                    Needs <span className="font-mono text-xs">{s.scope}</span>
                  </Row>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Where its fields land">
            {schemas.length ? (
              <ul>
                {schemas.map((s) => (
                  <Row key={s.schema} proof={proof(s.evidence_id, schemaName(s.schema))}>
                    {schemaName(s.schema)} <span className="text-muted-foreground">{plural(s.mappings, "field mapping")}</span>
                  </Row>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">No field mappings found.</p>
            )}
          </Section>
          {i.other_products.length > 0 && (
            <Section title="Also covers">
              {i.other_products.map((o) => (
                <Link key={o} to={productMapPath(o)} className="block py-1 text-sm text-primary hover:underline">
                  {o}
                </Link>
              ))}
            </Section>
          )}
        </>
      );
    }
    case "api":
      return (
        <>
          <Head
            title={b.host ?? (b.endpoints.length ? "API, host not stated" : "No API calls found")}
            kind={
              b.host
                ? "API service"
                : b.endpoints.length
                  ? "The files give paths but not the host, which is often set by each customer."
                  : "The files read so far name no API path. The integration may still call one: a deep parse reads its code."
            }
            onClose={onClose}
          />
          {b.endpoints.length > 0 && (
            <Section title={plural(b.endpoints.length, "call")} note={`Sign-in: ${auths(b.endpoints)}`}>
              {endpointRows(b.endpoints, members.length > 1)}
            </Section>
          )}
          <Section title={b.endpoints.length ? "Called by" : "Integrations"}>{memberRows}</Section>
        </>
      );
    case "capability": {
      const rows = g.capabilities.filter((c) => c.type === b.type && c.category === b.category && b.members.includes(c.integration_id));
      return (
        <>
          <Head
            title={readable(b.type)}
            kind={`${plural(b.useCases, "use case")}. ${b.category === "SOAR" ? "The platform acts on the product." : "Data moves from the product to the platform."}`}
            onClose={onClose}
          >
            {b.category && <CategoryBadge category={b.category} />}
          </Head>
          {rows.map((c) => (
            <section key={c.integration_id} className="border-b px-5 py-3 last:border-0">
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1">{through(c.integration_id)}</div>
                {proof(c.evidence_id, readable(c.type))}
              </div>
              <ul className="text-sm">
                {c.names.map((n) => (
                  <li key={n} className="py-0.5 break-words">
                    {n}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </>
      );
    }
    case "schema":
      return (
        <>
          <Head title={schemaName(b.schema)} kind={`${plural(b.mappings, "field mapping")} on ${b.platform}`} onClose={onClose}>
            <AskAbout question={`How are ${g.product} fields mapped on ${b.platform}?`} />
          </Head>
          <Section title="Mapped by">
            <ul>
              {g.schemas
                .filter((s) => s.schema === b.schema && b.members.includes(s.integration_id))
                .map((s) => (
                  <Row key={s.integration_id} proof={proof(s.evidence_id, "this mapping")}>
                    {nameOf.get(s.integration_id)?.name} <span className="text-muted-foreground tabular-nums">{count(s.mappings)}</span>
                  </Row>
                ))}
            </ul>
          </Section>
        </>
      );
    case "platform":
      return (
        <>
          <Head title={b.platform} kind={`Platform with ${plural(members.length, "integration")} for ${g.product}`} onClose={onClose}>
            <AskAbout question={`What does ${g.product} do on ${b.platform}, and which version?`} />
          </Head>
          <Section title="Integrations">{memberRows}</Section>
        </>
      );
    case "product": {
      const have = new Set(g.integrations.map((i) => i.platform));
      const gaps = g.platforms.filter((p) => !have.has(p));
      return (
        <>
          <Head
            title={g.product}
            kind={`${plural(g.integrations.length, "integration")} on ${plural(have.size, "platform")}`}
            onClose={onClose}
          >
            <Button size="sm" asChild>
              <Link to={productPath(g.product)}>
                <Package />
                Product page
              </Link>
            </Button>
            <AskAbout question={`Which use cases does ${g.product} have on each platform?`} />
          </Head>
          {gaps.length > 0 && (
            <Section title="Not connected">
              <ul>
                {gaps.map((p) =>
                  g.indexed.includes(p) ? (
                    <Row
                      key={p}
                      proof={
                        <Button variant="outline" size="sm" asChild>
                          <Link to={`/brief?${new URLSearchParams({ product: g.product, platform: p })}`}>
                            <FileText />
                            Build brief
                          </Link>
                        </Button>
                      }
                    >
                      No integration found on {shortName(p)}
                    </Row>
                  ) : (
                    <Row key={p}>
                      <span className="text-muted-foreground">{shortName(p)} is not indexed yet, so this is unknown</span>
                    </Row>
                  ),
                )}
              </ul>
            </Section>
          )}
          <Section title="Integrations">{memberRows}</Section>
        </>
      );
    }
  }
}
