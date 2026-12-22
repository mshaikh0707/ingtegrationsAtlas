import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Search } from "lucide-react";
import { Fragment, type ReactNode, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getJson } from "@/api/client";
import type { SourceProducts } from "@/api/types";
import { AvailablePicker } from "@/components/available-picker";
import { CategoryBadge, PlatformDot } from "@/components/platform";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { count, plural } from "@/format";
import { type ProductFrom, productPath } from "@/paths";

const PAGE = 200; // products shown before "Show more"

const sourcePath = (id: string) => `/sources/${encodeURIComponent(id)}`;

/** Where this page sits: Sources, then the source. */
function Trail({ steps }: { steps: { label: ReactNode; to?: string }[] }) {
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex flex-wrap items-center gap-1.5 text-muted-foreground">
        {steps.map((s, i) => (
          <Fragment key={i}>
            {i > 0 && <ChevronRight className="size-3.5" aria-hidden="true" />}
            <li className="flex items-center gap-1.5">
              {s.to ? (
                <Link to={s.to} className="flex items-center gap-1.5 hover:text-foreground hover:underline">
                  {s.label}
                </Link>
              ) : (
                <span className="flex items-center gap-1.5 font-medium text-foreground" aria-current="page">
                  {s.label}
                </span>
              )}
            </li>
          </Fragment>
        ))}
      </ol>
    </nav>
  );
}

function useSourceProducts(id: string) {
  return useQuery({
    queryKey: ["source", id, "products"],
    queryFn: () => getJson<SourceProducts>(`${sourcePath(id)}/products`),
  });
}

function Loading() {
  return (
    <div className="space-y-2">
      {Array.from({ length: 6 }, (_, i) => (
        <Skeleton key={i} className="h-9 w-full" />
      ))}
    </div>
  );
}

/** /sources/:id: what is indexed from a source, by product, and what else it offers. */
export function SourceProductsPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [typed, setTyped] = useState(params.get("q") ?? "");
  const [shown, setShown] = useState(PAGE);
  const focusOnly = params.get("focus") === "1";
  const data = useSourceProducts(id);
  const d = data.data;
  // With nothing indexed there are no products to browse, so start with what can be ingested.
  const tab = params.get("tab") ?? (d && d.products.length === 0 ? "available" : "products");
  // The product page goes back to this list, filters included.
  const from: ProductFrom = { to: `${sourcePath(id)}${params.size ? `?${params}` : ""}`, label: d?.platform ?? id };

  const matching = useMemo(() => {
    const words = typed.trim().toLowerCase();
    return (d?.products ?? []).filter((p) => (!focusOnly || p.is_focus) && (!words || p.product.toLowerCase().includes(words)));
  }, [d, typed, focusOnly]);
  const focus = d?.products.filter((p) => p.is_focus).length ?? 0;

  const setParam = (key: string, value: string | null) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-4 md:p-6">
      <Trail
        steps={[
          { label: "Sources", to: "/sources" },
          {
            label: d ? (
              <>
                <PlatformDot platform={d.platform} />
                {d.platform}
              </>
            ) : (
              id
            ),
          },
        ]}
      />

      <Tabs
        value={tab}
        onValueChange={(v) => {
          setTyped("");
          setParams({ tab: v }, { replace: true });
        }}
      >
        <TabsList>
          <TabsTrigger value="products">Indexed products</TabsTrigger>
          <TabsTrigger value="available">Available integrations</TabsTrigger>
        </TabsList>
      </Tabs>

      {tab === "available" ? (
        <AvailablePicker key={id} id={id} />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{d ? `Products in ${d.platform}` : "Products"}</CardTitle>
            <CardDescription>
              {d
                ? d.products.length
                  ? `${count(d.integrations)} integrations for ${plural(d.products.length, "product")}, focus products first. Choose one to open its product page.`
                  : "Nothing from this source is indexed yet. Choose some under Available integrations."
                : "The products this source's integrations are for."}
            </CardDescription>
            <CardAction>
              <Badge variant="secondary" className="font-mono">
                {id}
              </Badge>
            </CardAction>
          </CardHeader>
          <CardContent className="space-y-4">
            {d && d.products.length > 0 && (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                <div className="relative sm:w-80">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={typed}
                    onChange={(e) => {
                      setTyped(e.target.value);
                      setParam("q", e.target.value.trim() || null);
                      setShown(PAGE);
                    }}
                    placeholder="Product name"
                    aria-label="Search products"
                    className="pl-8"
                  />
                </div>
                <Tabs value={focusOnly ? "focus" : "all"} onValueChange={(v) => setParam("focus", v === "focus" ? "1" : null)}>
                  <TabsList>
                    <TabsTrigger value="all">All {count(d.products.length)}</TabsTrigger>
                    <TabsTrigger value="focus">Focus {count(focus)}</TabsTrigger>
                  </TabsList>
                </Tabs>
              </div>
            )}

            {data.isPending && <Loading />}
            {data.isError && <p className="text-destructive">{data.error.message}</p>}
            {d && d.products.length > 0 && matching.length === 0 && (
              <p className="text-muted-foreground">No product matches. Try another name, or show all products.</p>
            )}
            {matching.length > 0 && (
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Product</TableHead>
                      <TableHead>Categories</TableHead>
                      <TableHead className="text-right">Integrations</TableHead>
                      <TableHead className="text-right" title="Integrations whose files the model read in full">
                        Read fully
                      </TableHead>
                      <TableHead className="text-right">Use cases</TableHead>
                      <TableHead className="w-8" />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {matching.slice(0, shown).map((p) => (
                      <TableRow
                        key={p.product}
                        className="cursor-pointer"
                        onClick={() => navigate(productPath(p.product), { state: { from } })}
                      >
                        <TableCell className="max-w-72 whitespace-normal">
                          <Link
                            to={productPath(p.product)}
                            state={{ from }}
                            className="font-medium hover:underline"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {p.product}
                          </Link>
                          {p.is_focus && (
                            <Badge variant="outline" className="ml-2">
                              Focus
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          {p.categories.length ? (
                            <div className="flex flex-wrap gap-1">
                              {p.categories.map((c) => (
                                <CategoryBadge key={c} category={c} />
                              ))}
                            </div>
                          ) : (
                            <span className="text-muted-foreground">Unknown</span>
                          )}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{count(p.integrations)}</TableCell>
                        <TableCell className="text-right tabular-nums">
                          {p.deep ? count(p.deep) : <span className="text-muted-foreground">0</span>}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{count(p.use_cases)}</TableCell>
                        <TableCell>
                          <ChevronRight className="size-4 text-muted-foreground" aria-hidden="true" />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
            {matching.length > 0 && (
              <div className="flex items-center justify-between gap-3 text-muted-foreground">
                <span>
                  Showing {count(Math.min(shown, matching.length))} of {count(matching.length)}
                </span>
                {shown < matching.length && (
                  <Button variant="outline" size="sm" onClick={() => setShown((n) => n + PAGE)}>
                    Show {count(Math.min(PAGE, matching.length - shown))} more
                  </Button>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
