import type { CollectionParams } from "@/types/api";

/** Only these fields are supported by the frozen collection contracts. */
export function buildCollectionFilters(
  filters: CollectionParams = {},
): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.limit !== undefined) params.set("limit", String(filters.limit));
  if (filters.offset !== undefined)
    params.set("offset", String(filters.offset));
  if (filters.sort !== undefined) params.set("sort", filters.sort);
  if (filters.since !== undefined) params.set("since", filters.since);
  if (filters.id !== undefined) params.set("id", filters.id);
  return params;
}

export function filterLocal<T>(
  items: readonly T[],
  predicate: (item: T) => boolean,
): T[] {
  return items.filter(predicate);
}

/** Caller must select allowlisted, non-sensitive metadata fields; never pass prompts or payloads. */
export function matchesMetadataText<T>(
  item: T,
  fields: readonly (keyof T)[],
  query: string,
): boolean {
  const normalized = query.trim().toLocaleLowerCase();
  if (!normalized) return true;
  return fields.some((field) => {
    const value = item[field];
    return (
      typeof value === "string" &&
      value.toLocaleLowerCase().includes(normalized)
    );
  });
}
