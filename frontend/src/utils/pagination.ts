import type { CollectionParams } from "@/types/api";

export const DEFAULT_PAGE_SIZE = 25;
export const MAX_PAGE_SIZE = 100;

export function normalizeCollectionParams(
  params: CollectionParams = {},
): CollectionParams {
  const limit = Math.max(
    1,
    Math.min(MAX_PAGE_SIZE, Math.trunc(params.limit ?? DEFAULT_PAGE_SIZE)),
  );
  const offset = Math.max(0, Math.min(100_000, Math.trunc(params.offset ?? 0)));
  return {
    limit,
    offset,
    sort: params.sort ?? "-created_at",
    ...(params.since ? { since: params.since } : {}),
    ...(params.id ? { id: params.id } : {}),
  };
}

export function nextOffset(current: {
  offset: number;
  limit: number;
  has_more: boolean;
}): number | null {
  return current.has_more ? current.offset + current.limit : null;
}

export function previousOffset(currentOffset: number, limit: number): number {
  return Math.max(0, currentOffset - Math.max(1, limit));
}

export function pageNumber(offset: number, limit: number): number {
  return Math.floor(Math.max(0, offset) / Math.max(1, limit)) + 1;
}

/** Applies the backend's offset pagination to an in-memory list, only for explicitly mock/local data. */
export function paginateLocal<T>(
  items: readonly T[],
  params: Pick<CollectionParams, "limit" | "offset"> = {},
) {
  const limit = Math.max(
    1,
    Math.min(MAX_PAGE_SIZE, Math.trunc(params.limit ?? DEFAULT_PAGE_SIZE)),
  );
  const offset = Math.max(0, Math.trunc(params.offset ?? 0));
  return {
    items: items.slice(offset, offset + limit),
    offset,
    limit,
    has_more: offset + limit < items.length,
  };
}
