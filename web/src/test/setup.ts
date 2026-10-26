import "@testing-library/jest-dom/vitest";

// jsdom lacks these browser APIs.
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as any).ResizeObserver ??= RO;
if (!(globalThis as any).CSS?.escape) (globalThis as any).CSS = { escape: (s: string) => s.replace(/[^a-zA-Z0-9_-]/g, (c) => `\\${c}`) };

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";
import { stopResidencyPoll } from "../api/store";

afterEach(() => {
  // 26 Oct 2026: an action (or a job event) starts a 1 s residency beat. It is app state, not React state, so
  // it survives `cleanup()` and would fire into the next test — stop it with the component tree.
  stopResidencyPoll();
});
afterEach(() => cleanup());
