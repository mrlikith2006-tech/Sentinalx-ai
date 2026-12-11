"use client";

import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import Link from "next/link";
import { useQueries } from "@tanstack/react-query";
import { ArrowUpRight, Search } from "lucide-react";
import { Button, Dialog, EmptyState, SelectField } from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { TwinApiError } from "@/services/digital-twin-api";
import { allNavigationItems } from "./navigation-config";
import {
  isSearchUuid,
  readSearchCollection,
  searchCategories,
  type ArchiveSearch,
  type SearchCategory,
  type SearchResult,
} from "@/services/global-search";
import { templates } from "@/components/reports/report-catalog";

type Choice = SearchCategory | "all" | "navigation";
const names = new Map<string, string>([
  ["navigation", "Navigation"],
  ...searchCategories.map(([key, title]): [string, string] => [key, title]),
]);
const navigation: SearchResult[] = allNavigationItems.map((item) => ({
  key: item.href,
  title: item.title,
  description: item.group,
  category: "navigation",
  href: item.href,
  source: "Application page",
  exact: true,
}));
const reportTemplates: SearchResult[] = templates.map((item) => ({
  key: `report:${item.id}`,
  title: item.title,
  description: item.note,
  href: `/reports?template=${item.id}`,
  category: "reports",
  source: "Report template",
  exact: true,
}));
const httpStatus = (error: unknown) =>
  error instanceof ApiError || error instanceof TwinApiError
    ? error.status
    : undefined;

function Highlight({ value, query }: { value: string; query: string }) {
  const at = query ? value.toLowerCase().indexOf(query) : -1;
  return at < 0 ? (
    value
  ) : (
    <>
      {value.slice(0, at)}
      <mark>{value.slice(at, at + query.length)}</mark>
      {value.slice(at + query.length)}
    </>
  );
}

function SearchContents({
  twinEnabled,
  archive,
  close,
  navigate,
}: {
  twinEnabled: boolean;
  archive: ArchiveSearch;
  close(): void;
  navigate(path: string): void;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<Choice>("all");
  const [cursor, setCursor] = useState(0);
  const [selection, setSelected] = useState<SearchResult>();
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const trimmed = text.trim().toLowerCase();
  useEffect(() => {
    const timer = setTimeout(() => setQuery(trimmed), 250);
    return () => clearTimeout(timer);
  }, [trimmed]);
  const enabled = Boolean(session && query.length >= 2 && query === trimmed);
  const sources = searchCategories.filter(
    ([id]) =>
      (category === "all" || category === id) &&
      id !== "documents" &&
      id !== "reports" &&
      (id !== "simulations" || twinEnabled),
  );
  const exactId = category !== "all" && isSearchUuid(query) ? query : undefined;
  const responses = useQueries({
    queries: sources.map(([source]) => ({
      queryKey: [
        "gateway",
        "global-search",
        session?.activeOrganizationId,
        session?.sessionId,
        source,
        exactId,
      ],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        readSearchCollection(
          source,
          session!.activeOrganizationId,
          signal,
          exactId,
        ),
      enabled,
      retry: false,
      staleTime: 15_000,
      gcTime: 30_000,
    })),
  });
  const local = useMemo(
    () => [
      ...navigation,
      ...reportTemplates,
      ...archive.map((row): SearchResult => ({
        key: `research:${row.id}`,
        title: row.title,
        description: row.id,
        href: `/research-lab/${encodeURIComponent(row.id)}`,
        category: "experiments",
        source: "Committed research archive",
        exact: true,
      })),
    ],
    [archive],
  );
  const pending = Boolean(
    session &&
    trimmed.length >= 2 &&
    (trimmed !== query || responses.some((response) => response.isFetching)),
  );
  const rows = (
    trimmed
      ? [
          ...local,
          ...(enabled
            ? responses.flatMap((response) =>
                !response.isError ? (response.data ?? []) : [],
              )
            : []),
        ]
      : category === "all" || category === "navigation"
        ? navigation.slice(0, 6)
        : local.filter((row) => row.category === category).slice(0, 5)
  )
    .filter((row) => category === "all" || row.category === category)
    .filter(
      (row) =>
        !trimmed ||
        `${row.title} ${row.description}`.toLowerCase().includes(trimmed) ||
        (Boolean(exactId) && row.source === "Authorized Gateway reference"),
    )
    .slice(0, 500);
  const grouped = [...new Set(rows.map((row) => row.category))].map((key) => ({
    key,
    rows: rows
      .filter((row) => row.category === key)
      .slice(0, category === "all" ? 6 : 30),
  }));
  const ordered = grouped.flatMap((group) => group.rows);
  const selected = selection && rows.find((row) => row.key === selection.key);
  const active = Math.min(cursor, Math.max(0, ordered.length - 1));
  const failures = enabled
    ? responses.flatMap((response, i) =>
        response.isError &&
        ![403, 404].includes(httpStatus(response.error) ?? 0)
          ? [sources[i][1]]
          : [],
      )
    : [];
  const denied =
    enabled && responses.some((response) => httpStatus(response.error) === 403);
  function choose(row: SearchResult) {
    if (row.exact) {
      close();
      navigate(row.href);
    } else setSelected(row);
  }
  function keyboard(event: KeyboardEvent<HTMLInputElement>) {
    if (!ordered.length || selected) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const next =
        (active + (event.key === "ArrowDown" ? 1 : -1) + ordered.length) %
        ordered.length;
      setCursor(next);
      document
        .getElementById(`${listId}-${next}`)
        ?.scrollIntoView({ block: "nearest", behavior: "instant" });
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(ordered[active]);
    }
  }

  return (
    <div className="global-search-content">
      <label className="sr-only" htmlFor={`${listId}-input`}>
        Search workspace
      </label>
      <div className="sx-search">
        <Search size={16} aria-hidden="true" />
        <input
          id={`${listId}-input`}
          ref={input}
          role="combobox"
          aria-autocomplete="list"
          aria-controls={selected ? undefined : listId}
          aria-expanded={!selected && ordered.length > 0}
          aria-activedescendant={
            !selected && ordered.length ? `${listId}-${active}` : undefined
          }
          maxLength={128}
          autoComplete="off"
          value={text}
          placeholder="Search pages, event kinds, or opaque references"
          onKeyDown={keyboard}
          onChange={(event) => {
            setText(event.target.value);
            setCursor(0);
            setSelected(undefined);
          }}
        />
      </div>
      <SelectField
        label="Result category"
        value={category}
        options={[
          { value: "all", label: "All categories" },
          { value: "navigation", label: "Navigation" },
          ...searchCategories.map(([value, label]) => ({ value, label })),
        ]}
        onChange={(event) => {
          setCategory(event.target.value as Choice);
          setSelected(undefined);
          setCursor(0);
        }}
      />
      <p className="app-search-hint">
        Use two characters to search bounded pages of authorized metadata.
        Select one category for exact record-ID lookup. Use ↑ or ↓ and Enter.
      </p>
      {!session && (
        <p>
          Sign in with a verified server session to search organization records.
        </p>
      )}
      {category === "documents" && (
        <p>
          Knowledge document search is unavailable. The Gateway does not publish
          an authorized catalog.
        </p>
      )}
      {category === "simulations" && !twinEnabled && (
        <p>Simulation search requires the verified Twin connection.</p>
      )}
      {category === "reports" && (
        <p>
          Search covers report templates. The Gateway publishes no completed
          report inventory.
        </p>
      )}
      {pending && <p role="status">Searching authorized metadata…</p>}
      {failures.length > 0 && (
        <p role="alert">
          Could not search {failures.join(", ")}. Other results may still be
          available.
        </p>
      )}
      {denied && (
        <p>One or more collections were excluded by backend authorization.</p>
      )}
      {selected ? (
        <section className="search-record" aria-label="Selected search result">
          <strong>{selected.title}</strong>
          <p>{selected.description}</p>
          <p>{selected.source}</p>
          <div className="search-record-actions">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSelected(undefined);
                input.current?.focus();
              }}
            >
              Back to results
            </Button>
            <Link href={selected.href} onClick={close}>
              Open {names.get(selected.category)}{" "}
              <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </div>
        </section>
      ) : (
        <>
          {!trimmed && <p className="app-search-hint">Suggestions</p>}
          <div
            className="global-search-results"
            role="listbox"
            id={listId}
            aria-label="Search results"
          >
            {grouped.map((group) => (
              <div
                role="group"
                aria-label={names.get(group.key)}
                key={group.key}
              >
                <p className="search-group-label">{names.get(group.key)}</p>
                {group.rows.map((result) => {
                  const index = ordered.indexOf(result);
                  return (
                    <div
                      role="option"
                      aria-selected={index === active}
                      id={`${listId}-${index}`}
                      key={result.key}
                      onClick={() => choose(result)}
                      onMouseEnter={() => setCursor(index)}
                      className="search-result"
                    >
                      <strong>
                        <Highlight value={result.title} query={trimmed} />
                      </strong>
                      <small>
                        <Highlight value={result.description} query={trimmed} />{" "}
                        · {result.source}
                      </small>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
          {!pending && !ordered.length && (
            <EmptyState
              title="No matching results"
              description="Try a different category, name, or reference."
            />
          )}
        </>
      )}
    </div>
  );
}

export function GlobalSearch({
  open,
  onOpenChange,
  onNavigate,
  restoreFocus,
  twinEnabled,
  archive,
}: {
  open: boolean;
  onOpenChange(open: boolean): void;
  onNavigate(path: string): void;
  restoreFocus(): void;
  twinEnabled: boolean;
  archive: ArchiveSearch;
}) {
  const { state } = useSession();
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Search SentinelAI X"
      description="Search navigation, research, and authorized workspace metadata."
      className="app-search-dialog"
      onOpenAutoFocus={(event) => {
        const search = document.querySelector<HTMLInputElement>(
          ".app-search-dialog [role='combobox']",
        );
        if (search) {
          event.preventDefault();
          search.focus();
        }
      }}
      onCloseAutoFocus={(event) => {
        event.preventDefault();
        restoreFocus();
      }}
    >
      {open && (
        <SearchContents
          key={`${state.session?.sessionId}:${state.session?.activeOrganizationId}`}
          twinEnabled={twinEnabled}
          archive={archive}
          close={() => onOpenChange(false)}
          navigate={onNavigate}
        />
      )}
    </Dialog>
  );
}
