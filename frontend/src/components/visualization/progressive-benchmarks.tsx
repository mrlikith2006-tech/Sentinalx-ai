"use client";

import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Button, Card, LoadingSkeleton } from "@/components/ui";

const Archive = lazy(() =>
  import("./benchmark-workspace").then((module) => ({
    default: module.BenchmarkArchive,
  })),
);
const Runner = lazy(() =>
  import("./benchmark-workspace").then((module) => ({
    default: module.TwinBenchmarkRunner,
  })),
);

export function ProgressiveBenchmarks({
  includeRunner = false,
  scope,
}: {
  includeRunner?: boolean;
  scope?: string;
}) {
  const [visible, setVisible] = useState(false);
  const anchor = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (visible || !anchor.current) return;
    if (typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (
          entries.some((entry) => entry.isIntersecting) &&
          !anchor.current?.contains(document.activeElement)
        )
          setVisible(true);
      },
      { rootMargin: "360px" },
    );
    observer.observe(anchor.current);
    return () => observer.disconnect();
  }, [visible]);
  return (
    <div ref={anchor} tabIndex={-1}>
      {visible ? (
        <Suspense
          fallback={
            <Card title="Performance benchmarks">
              <LoadingSkeleton />
            </Card>
          }
        >
          {includeRunner && <Runner scope={scope} />}
          <Archive />
        </Suspense>
      ) : (
        <Card title="Performance benchmarks">
          <Button
            variant="secondary"
            onClick={() => {
              anchor.current?.focus({ preventScroll: true });
              setVisible(true);
            }}
          >
            Load benchmark workspace
          </Button>
        </Card>
      )}
    </div>
  );
}
