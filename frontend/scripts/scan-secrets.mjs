import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";

const excluded = new Set([".git", ".next", ".test-dist", "node_modules"]);
const text =
  /(?:^\.env(?:\.|$)|^Dockerfile$|\.(?:[cm]?[jt]sx?|css|svg|json|md|txt|xml|ya?ml|py|toml|pem|key|crt)$)/i;
const patterns = [
  ["private key", /-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----/],
  [
    "GitHub token",
    /(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{60,})/,
  ],
  ["cloud access ID", /(?:AKIA|ASIA)[A-Z0-9]{16}/],
  ["Google API key", /AIza[0-9A-Za-z_-]{35}/],
  ["OpenAI-shaped credential", /sk-(?:proj-|svcacct-)?[0-9A-Za-z_-]{32,}/],
  ["Slack token", /xox[baprs]-[0-9A-Za-z-]{16,}/],
  ["live payment secret", /sk_live_[0-9A-Za-z]{16,}/],
];
let files = 0;
let findings = 0;
async function scan(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory() && !excluded.has(entry.name)) await scan(path);
    if (!entry.isFile() || !text.test(entry.name)) continue;
    files++;
    const source = await readFile(path, "utf8");
    for (const [label, pattern] of patterns) {
      const match = pattern.exec(source);
      if (!match) continue;
      findings++;
      console.error(
        `${path}:${source.slice(0, match.index).split("\n").length} ${label}`,
      );
    }
  }
}
await scan(".");
console.log(JSON.stringify({ files, findings }));
process.exitCode = findings ? 1 : 0;
