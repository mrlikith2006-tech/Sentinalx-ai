export type SortDirection = "asc" | "desc";

export function sortLocal<T, V extends string | number | null | undefined>(
  items: readonly T[],
  select: (item: T) => V,
  direction: SortDirection = "asc",
): T[] {
  const multiplier = direction === "asc" ? 1 : -1;
  return [...items].sort((left, right) => {
    const a = select(left);
    const b = select(right);
    if (a == null && b == null) return 0;
    if (a == null) return 1;
    if (b == null) return -1;
    const comparison =
      typeof a === "number" && typeof b === "number"
        ? a - b
        : String(a).localeCompare(String(b), undefined, {
            numeric: true,
            sensitivity: "base",
          });
    return comparison * multiplier;
  });
}

/** Collection endpoint sort keys are limited to created_at and -created_at. */
export function toApiSort(
  direction: SortDirection,
): "created_at" | "-created_at" {
  return direction === "asc" ? "created_at" : "-created_at";
}
