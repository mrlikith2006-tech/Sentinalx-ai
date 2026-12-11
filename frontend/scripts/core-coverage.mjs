import { spawnSync } from "node:child_process";

// These modules define the verified transport, session, and event/metric logic.
const core = [
  "lib/api/api-error.js",
  "lib/api/client.js",
  "lib/api/config.js",
  "lib/api/query-keys.js",
  "lib/api/schemas.js",
  "lib/auth/session-controller.js",
  "lib/privacy-presentation.js",
  "services/authentication.js",
  "services/authenticated-fetch.js",
  "services/gateway-websocket.js",
  "components/dashboard/metrics.js",
];
const result = spawnSync(
  process.execPath,
  [
    "-r",
    "./tests/setup-dom.cjs",
    "--test",
    "--experimental-test-coverage",
    "--test-coverage-lines=85",
    ...core.map((path) => `--test-coverage-include=.test-dist/src/${path}`),
    ".test-dist/tests/*.test.js",
  ],
  { stdio: "inherit" },
);
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
