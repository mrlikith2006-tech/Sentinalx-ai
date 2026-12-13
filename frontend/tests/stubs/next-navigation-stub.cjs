"use client";
// Test stub for next/navigation. Records router calls on
// globalThis.__qaNavCalls and serves globalThis.__qaPathname /
// globalThis.__qaSearch so tests can assert redirect behavior.

exports.useRouter = () => ({
  replace: (url) => {
    (globalThis.__qaNavCalls ??= []).push(["replace", url]);
  },
  push: (url) => {
    (globalThis.__qaNavCalls ??= []).push(["push", url]);
  },
  back: () => {},
  forward: () => {},
  refresh: () => {},
  prefetch: () => Promise.resolve(),
});

exports.usePathname = () => globalThis.__qaPathname ?? "/workspace";

exports.useSearchParams = () =>
  new URLSearchParams(globalThis.__qaSearch ?? "");

exports.useParams = () => ({});

exports.redirect = () => {
  throw new Error("redirect() is not supported in component tests");
};

exports.notFound = () => {
  throw new Error("notFound() is not supported in component tests");
};
