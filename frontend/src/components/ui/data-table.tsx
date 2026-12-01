"use client";

import {
  flexRender,
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type Row,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Columns3,
} from "lucide-react";
import { Suspense, useState, type KeyboardEvent, type ReactNode } from "react";
import { Button, IconButton } from "./button";
import { cn } from "./cn";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "./menu";
import { EmptyState, ErrorState } from "./states";
import { Skeleton } from "./skeleton";

export type { ColumnDef } from "@tanstack/react-table";

/** Column meta read by DataTable: alignment, numeric (tabular, right), header help text, hidden by default. */
/** Below 640px rows become a list: the `mobileTitle` column (else the first) is the heading, header-less columns
 *  (row menus) sit on its right, the rest are label · value lines; `mobileHidden` leaves a column out there. */
export type ColumnMeta = {
  align?: "left" | "right" | "center";
  numeric?: boolean;
  width?: string;
  hideable?: boolean;
  defaultHidden?: boolean;
  headerTitle?: string;
  mobileTitle?: boolean;
  mobileHidden?: boolean;
};

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData, TValue> {
    align?: "left" | "right" | "center";
    numeric?: boolean;
    width?: string;
    hideable?: boolean;
    defaultHidden?: boolean;
    headerTitle?: string;
    mobileTitle?: boolean;
    mobileHidden?: boolean;
  }
}

type Props<T> = {
  columns: ColumnDef<T, unknown>[];
  data: T[];
  /** Stable row id (used for keys and selection). */
  getRowId?: (row: T, index: number) => string;
  onRowClick?: (row: T) => void;
  /** Highlights the row whose details are open (e.g. in a Sheet). */
  activeRowId?: string | null;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  empty?: { title: string; description?: string; action?: ReactNode };
  density?: "compact" | "comfortable";
  /** 0 = no paging. */
  pageSize?: number;
  initialSorting?: SortingState;
  /** Toolbar on the left of the column menu (search, filters, counts). */
  toolbar?: ReactNode;
  caption?: string;
  className?: string;
};

// DESIGN.md §8 DataTable: sorting, paging (25/50/100), column visibility, sticky header, row click, built-in
// loading / empty / error states. Sorting and paging are client-side only — API contracts stay as they are.
// TanStack Table reads Date.now() while building its row models; with cacheComponents Next.js must not evaluate
// that during the prerender, so the table renders inside its own Suspense boundary (skeleton meanwhile).
export function DataTable<T>(props: Props<T>) {
  return (
    <Suspense fallback={<TableFallback />}>
      <DataTableInner {...props} />
    </Suspense>
  );
}

function TableFallback() {
  return (
    <div
      className="rounded-md border border-border bg-surface"
      aria-busy="true"
    >
      {Array.from({ length: 4 }, (_, i) => (
        <div
          key={i}
          className="flex h-9 items-center gap-4 border-b border-border px-3 last:border-b-0"
        >
          <Skeleton className="h-3.5 w-1/3" />
          <Skeleton className="h-3.5 w-1/5" />
        </div>
      ))}
    </div>
  );
}

function DataTableInner<T>({
  columns,
  data,
  getRowId,
  onRowClick,
  activeRowId,
  loading,
  error,
  onRetry,
  empty = { title: "항목이 없습니다" },
  density = "compact",
  pageSize = 25,
  initialSorting = [],
  toolbar,
  caption,
  className,
}: Props<T>) {
  const [sorting, setSorting] = useState<SortingState>(initialSorting);
  const [visibility, setVisibility] = useState<VisibilityState>(() =>
    Object.fromEntries(
      columns
        .filter((c) => c.meta?.defaultHidden && c.id)
        .map((c) => [c.id as string, false]),
    ),
  );
  const [pagination, setPagination] = useState({
    pageIndex: 0,
    pageSize: pageSize || 10_000,
  });
  // eslint-disable-next-line react-hooks/incompatible-library -- TanStack Table returns non-memoisable functions by design
  const table = useReactTable({
    data,
    columns,
    getRowId,
    state: { sorting, columnVisibility: visibility, pagination },
    onSortingChange: setSorting,
    onColumnVisibilityChange: setVisibility,
    onPaginationChange: setPagination,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: pageSize ? getPaginationRowModel() : undefined,
    autoResetPageIndex: true,
  });
  const hideable = table
    .getAllLeafColumns()
    .filter(
      (c) =>
        c.getCanHide() &&
        c.columnDef.meta?.hideable !== false &&
        typeof c.columnDef.header === "string",
    );
  const rows = table.getRowModel().rows;
  const total = data.length;
  const rowH = density === "compact" ? "h-9" : "h-11";
  const { pageIndex, pageSize: size } = table.getState().pagination;
  const from = total ? pageIndex * size + 1 : 0;
  const to = Math.min(total, (pageIndex + 1) * size);
  const interactive = (r: Row<T>) =>
    onRowClick
      ? {
          onClick: () => onRowClick(r.original),
          onKeyDown: (e: KeyboardEvent) => {
            // only the focused row itself: Enter/Space on a menu button inside the row stays with it
            if (
              e.target !== e.currentTarget ||
              (e.key !== "Enter" && e.key !== " ")
            )
              return;
            e.preventDefault();
            onRowClick(r.original);
          },
          tabIndex: 0,
        }
      : {};
  const rowFocus =
    "cursor-pointer hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--focus-ring)]";

  return (
    <div
      className={cn(
        "min-w-0 rounded-md border border-border bg-surface",
        className,
      )}
    >
      {(toolbar || hideable.length > 0) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            {toolbar}
          </div>
          {hideable.length > 0 && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="sm">
                  <Columns3 />
                  컬럼
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel>표시할 컬럼</DropdownMenuLabel>
                {hideable.map((c) => (
                  <DropdownMenuCheckboxItem
                    key={c.id}
                    checked={c.getIsVisible()}
                    onCheckedChange={(v) => c.toggleVisibility(!!v)}
                    onSelect={(e) => e.preventDefault()}
                  >
                    {c.columnDef.header as string}
                  </DropdownMenuCheckboxItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      )}

      {error ? (
        <ErrorState message={error} onRetry={onRetry} />
      ) : (
        <>
          <ul
            className="divide-y divide-border sm:hidden"
            aria-label={caption}
            aria-busy={(loading && !rows.length) || undefined}
          >
            {loading && !rows.length
              ? Array.from({ length: 3 }, (_, i) => (
                  <li key={i} className="space-y-2 px-3 py-3">
                    <Skeleton className="h-3.5 w-2/3" />
                    <Skeleton className="h-3 w-1/3" />
                  </li>
                ))
              : rows.map((r) => {
                  const cells = r
                    .getVisibleCells()
                    .filter((c) => !c.column.columnDef.meta?.mobileHidden);
                  const title =
                    cells.find((c) => c.column.columnDef.meta?.mobileTitle) ??
                    cells[0];
                  const labelled = (h: unknown): h is string =>
                    typeof h === "string" && h !== "";
                  const side = cells.filter(
                    (c) => c !== title && !labelled(c.column.columnDef.header),
                  );
                  const lines = cells.filter(
                    (c) => c !== title && labelled(c.column.columnDef.header),
                  );
                  return (
                    <li
                      key={r.id}
                      {...interactive(r)}
                      aria-current={activeRowId === r.id || undefined}
                      className={cn(
                        "px-3 py-2",
                        onRowClick && rowFocus,
                        activeRowId === r.id && "bg-primary-subtle",
                      )}
                    >
                      <div className="flex min-w-0 items-start gap-2">
                        <div className="min-w-0 flex-1 text-body">
                          {title &&
                            flexRender(
                              title.column.columnDef.cell,
                              title.getContext(),
                            )}
                        </div>
                        {side.map((c) => (
                          <div key={c.id} className="shrink-0">
                            {flexRender(
                              c.column.columnDef.cell,
                              c.getContext(),
                            )}
                          </div>
                        ))}
                      </div>
                      {lines.length > 0 && (
                        <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1 pb-1 text-small">
                          {lines.map((c) => (
                            <div key={c.id} className="contents">
                              <dt className="text-caption text-muted-foreground">
                                {c.column.columnDef.header as string}
                              </dt>
                              <dd className="min-w-0">
                                {flexRender(
                                  c.column.columnDef.cell,
                                  c.getContext(),
                                )}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      )}
                    </li>
                  );
                })}
          </ul>
          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full border-collapse text-small">
              {caption && <caption className="sr-only">{caption}</caption>}
              <thead className="sticky top-0 z-[1]">
                {table.getHeaderGroups().map((hg) => (
                  <tr key={hg.id}>
                    {hg.headers.map((h) => {
                      const meta = h.column.columnDef.meta;
                      const sorted = h.column.getIsSorted();
                      const right = meta?.align === "right" || meta?.numeric;
                      return (
                        <th
                          key={h.id}
                          scope="col"
                          style={
                            meta?.width ? { width: meta.width } : undefined
                          }
                          aria-sort={
                            sorted === "asc"
                              ? "ascending"
                              : sorted === "desc"
                                ? "descending"
                                : undefined
                          }
                          title={meta?.headerTitle}
                          className={cn(
                            "h-8 border-b border-border bg-surface-muted px-3 text-caption font-medium whitespace-nowrap text-foreground-secondary",
                            right
                              ? "text-right"
                              : meta?.align === "center"
                                ? "text-center"
                                : "text-left",
                          )}
                        >
                          {h.isPlaceholder ? null : h.column.getCanSort() ? (
                            <button
                              type="button"
                              onClick={h.column.getToggleSortingHandler()}
                              className={cn(
                                "inline-flex items-center gap-1 hover:text-foreground",
                                right && "flex-row-reverse",
                              )}
                            >
                              {flexRender(
                                h.column.columnDef.header,
                                h.getContext(),
                              )}
                              {sorted === "asc" ? (
                                <ArrowUp className="size-3" />
                              ) : sorted === "desc" ? (
                                <ArrowDown className="size-3" />
                              ) : null}
                            </button>
                          ) : (
                            flexRender(
                              h.column.columnDef.header,
                              h.getContext(),
                            )
                          )}
                        </th>
                      );
                    })}
                  </tr>
                ))}
              </thead>
              <tbody>
                {loading && !rows.length
                  ? Array.from({ length: 5 }, (_, i) => (
                      <tr key={i} className={rowH}>
                        {table.getVisibleLeafColumns().map((c) => (
                          <td
                            key={c.id}
                            className="border-b border-border px-3"
                          >
                            <Skeleton className="h-3.5 w-3/4" />
                          </td>
                        ))}
                      </tr>
                    ))
                  : rows.map((r) => {
                      const id = r.id;
                      return (
                        <tr
                          key={id}
                          {...interactive(r)}
                          aria-current={activeRowId === id || undefined}
                          className={cn(
                            rowH,
                            "border-b border-border last:border-b-0",
                            onRowClick && rowFocus,
                            activeRowId === id &&
                              "bg-primary-subtle hover:bg-primary-subtle",
                          )}
                        >
                          {r.getVisibleCells().map((cell) => {
                            const meta = cell.column.columnDef.meta;
                            return (
                              <td
                                key={cell.id}
                                className={cn(
                                  "px-3 align-middle",
                                  (meta?.align === "right" || meta?.numeric) &&
                                    "text-right",
                                  meta?.align === "center" && "text-center",
                                  meta?.numeric && "tabular",
                                )}
                              >
                                {flexRender(
                                  cell.column.columnDef.cell,
                                  cell.getContext(),
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
              </tbody>
            </table>
          </div>
          {!loading && !rows.length && (
            <EmptyState
              title={empty.title}
              description={empty.description}
              action={empty.action}
            />
          )}
        </>
      )}

      {!!pageSize && total > 0 && !error && (
        <div className="flex items-center justify-between gap-3 border-t border-border px-3 py-2 text-small text-muted-foreground">
          <span className="tabular">
            {from}–{to} / {total}건
          </span>
          <div className="flex items-center gap-2">
            <select
              aria-label="페이지당 행 수"
              value={size}
              onChange={(e) => table.setPageSize(Number(e.target.value))}
              className="h-7 rounded-sm border border-border-strong bg-surface px-1.5 text-small text-foreground"
            >
              {[25, 50, 100].map((n) => (
                <option key={n} value={n}>
                  {n}개씩
                </option>
              ))}
            </select>
            <IconButton
              label="이전 페이지"
              size="icon-sm"
              onClick={() => table.previousPage()}
              disabled={!table.getCanPreviousPage()}
            >
              <ChevronLeft />
            </IconButton>
            <span className="tabular">
              {pageIndex + 1} / {Math.max(1, table.getPageCount())}
            </span>
            <IconButton
              label="다음 페이지"
              size="icon-sm"
              onClick={() => table.nextPage()}
              disabled={!table.getCanNextPage()}
            >
              <ChevronRight />
            </IconButton>
          </div>
        </div>
      )}
    </div>
  );
}
