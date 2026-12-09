// Unit tests for shared/ (npm run test:unit). Bundles shared/tests/*.test.ts with esbuild (installed with Vite, no
// extra dependency), runs them in Node and exits non-zero on any failure. Vite's import.meta.env is not available in
// Node, so VITE_API_URL is defined as undefined (the client then uses its default base URL; tests pass their own fetch).
import { build } from "esbuild";
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const testsDir = fileURLToPath(new URL("../../shared/tests/", import.meta.url));
const files = readdirSync(testsDir).filter((f) => f.endsWith(".test.ts")).sort();

const result = await build({
  stdin: {
    contents: `${files.map((f) => `import "./${f}";`).join("\n")}\nexport { run } from "./harness";\n`,
    resolveDir: testsDir,
    loader: "ts",
    sourcefile: "unit-entry.ts",
  },
  bundle: true,
  platform: "node",
  format: "esm",
  target: "node18",
  write: false,
  define: { "import.meta.env.VITE_API_URL": "undefined" },
  logLevel: "error",
});

const dir = mkdtempSync(join(tmpdir(), "orbis-unit-"));
const out = join(dir, "unit.mjs");
writeFileSync(out, result.outputFiles[0].text);

// The mock backend waits with window.setTimeout; Node has the same timers on globalThis.
globalThis.window ??= globalThis;

try {
  const { run } = await import(pathToFileURL(out).href);
  const { passed, failed, lines } = await run();
  for (const line of lines) console.log(line);
  console.log(`\n${passed} passed, ${failed} failed (${files.length} files)`);
  if (failed > 0) process.exitCode = 1;
} finally {
  rmSync(dir, { recursive: true, force: true });
}
