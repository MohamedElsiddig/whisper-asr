import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { setStateForTests } from "../api/store";
import type { JobDetail, Provider } from "../api/types";
import { JobCard } from "../components/JobCard";

const prov = (o: Partial<Provider>): Provider => ({ id: "p1", kind: "anthropic", label: "Claude", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null, ...o });
const job = {
  id: "j", filename: "a.m4a", status: "done", audio_sec: 20, language: "ar", language_req: "auto", audio_available: true, segment_count: 1,
  created_at: new Date().toISOString(), finished_at: new Date().toISOString(), processing_sec: 1, speed_x: 20,
  segments: [{ idx: 0, start: 0, end: 2, text: "مرحبا" }],
  documents: { status: "done", error: null, provider_label: "Claude", model: "m", doc_type: "srs", files: [{ kind: "srs", format: "html", name: "a.html", url: "/a.html", host_path: "/Users/me/a/a.html" }] },
} as unknown as JobDetail;

describe("change 15: actions on top", () => {
  it("orders header → actions → documents → player → transcript → stats (DOM = focus order)", () => {
    act(() => setStateForTests({ providers: [prov({}), prov({ id: "p2", label: "OpenCode Go", kind: "opencode_go", is_default: false })] }));
    const { container } = render(<JobCard job={job} onNew={() => {}} />);
    const order = [".jh", ".actsbar", ".docs.v2", ".player", ".segs", ".stats"].map((sel) => {
      const el = container.querySelector(sel)!;
      expect(el).not.toBeNull();
      return el;
    });
    for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelector(".actsbar [role=toolbar]")).toHaveAttribute("aria-label", "Transcript actions");
  });
  it("renders the split-button menu in a portal outside the sticky bar", () => {
    act(() => setStateForTests({ providers: [prov({}), prov({ id: "p2", label: "OpenCode Go", kind: "opencode_go", is_default: false })] }));
    const { container } = render(<JobCard job={job} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Choose provider" }));
    const menu = screen.getByRole("menu", { name: "Generate with" });
    expect(container.querySelector(".actsbar")!.contains(menu)).toBe(false);
    expect(menu.closest(".pmenu-host")).not.toBeNull();
    expect(screen.getByRole("menuitem", { name: /OpenCode Go/ })).toHaveFocus();
  });
});
