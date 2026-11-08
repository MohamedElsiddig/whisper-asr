/**
 * #69 test helpers: drive the store's change feed the way the SSE stream does, without an EventSource.
 * `emitChange("wyoming")` = one `event: change` for that topic (a fresh, higher version each call).
 */
import { act } from "@testing-library/react";
import { vi } from "vitest";
import { applyChange, type Topic } from "../api/store";

let v = 1_000_000;

export function emitChange(topic: Topic, origin: string | null = null) {
  act(() => applyChange({ topic, v: ++v, origin }));
}

/** Make the browser tab hidden / visible (and fire `visibilitychange`). Returns the restore. */
export function setTabHidden(hidden: boolean) {
  const spy = vi.spyOn(document, "visibilityState", "get").mockReturnValue(hidden ? "hidden" : "visible");
  const spyH = vi.spyOn(document, "hidden", "get").mockReturnValue(hidden);
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  return () => {
    spy.mockRestore();
    spyH.mockRestore();
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
  };
}
