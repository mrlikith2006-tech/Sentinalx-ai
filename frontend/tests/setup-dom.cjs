const { JSDOM } = require("jsdom");
const { registerHooks } = require("node:module");
const { resolve } = require("node:path");

registerHooks({
  resolve(specifier, context, next) {
    return next(
      specifier.startsWith("@/")
        ? resolve(__dirname, "../.test-dist/src", specifier.slice(2))
        : specifier,
      context,
    );
  },
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "http://localhost/",
  pretendToBeVisual: true,
});
const { window } = dom;

for (const name of [
  "window",
  "document",
  "DocumentFragment",
  "HTMLElement",
  "HTMLFormElement",
  "HTMLInputElement",
  "HTMLButtonElement",
  "HTMLSelectElement",
  "Element",
  "Node",
  "NodeFilter",
  "Event",
  "EventTarget",
  "CustomEvent",
  "FocusEvent",
  "MouseEvent",
  "KeyboardEvent",
  "MutationObserver",
  "getComputedStyle",
  "requestAnimationFrame",
  "cancelAnimationFrame",
]) {
  Object.defineProperty(globalThis, name, {
    configurable: true,
    value:
      name === "window"
        ? window
        : name === "document"
          ? window.document
          : window[name],
  });
}
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: window.navigator,
});
Object.defineProperty(globalThis, "IS_REACT_ACT_ENVIRONMENT", {
  configurable: true,
  value: true,
  writable: true,
});
globalThis.PointerEvent = window.PointerEvent || window.MouseEvent;
