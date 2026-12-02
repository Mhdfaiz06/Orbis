// Minimal test harness for shared/ (no test-runner dependency). Tests register with `test`; dashboard/scripts/unit.mjs
// bundles every *.test.ts with esbuild (already installed with Vite), runs them in Node and prints the results.
// It imports nothing from Node so strict tsc can check the tests without @types/node.

type TestFn = () => void | Promise<void>;

const registered: { name: string; fn: TestFn }[] = [];

export function test(name: string, fn: TestFn): void {
  registered.push({ name, fn });
}

export class AssertionFailed extends Error {}

export function ok(condition: unknown, message: string): asserts condition {
  if (!condition) throw new AssertionFailed(message);
}

/** Deep equality by JSON (plain data only). */
export function equal<T>(actual: T, expected: T, message: string): void {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e) throw new AssertionFailed(`${message}\n    expected ${e}\n    actual   ${a}`);
}

/** The promise must reject; `check` inspects the error. */
export async function rejects(promise: Promise<unknown>, check: (error: unknown) => void, message: string): Promise<void> {
  let failed = false;
  try {
    await promise;
  } catch (error) {
    failed = true;
    check(error);
  }
  if (!failed) throw new AssertionFailed(`${message}: expected a rejection`);
}

export async function run(): Promise<{ passed: number; failed: number; lines: string[] }> {
  const lines: string[] = [];
  let passed = 0;
  let failed = 0;

  for (const { name, fn } of registered) {
    try {
      await fn();
      passed += 1;
      lines.push(`PASS  ${name}`);
    } catch (error) {
      failed += 1;
      lines.push(`FAIL  ${name}\n    ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  return { passed, failed, lines };
}
