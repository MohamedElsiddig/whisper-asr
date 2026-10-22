import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { PromptsCard } from "../components/PromptsCard";
import { lineDiff } from "../lib/lineDiff";

afterEach(() => vi.restoreAllMocks());
describe("new default available (prompts)", () => {
  it("line diff marks removed and added lines", () => {
    expect(lineDiff("a\nb\nc", "a\nB\nc\nd")).toEqual([
      { t: " ", line: "a" }, { t: "-", line: "b" }, { t: "+", line: "B" }, { t: " ", line: "c" }, { t: "+", line: "d" },
    ]);
  });
  it("shows the notice, the differences, and Use new default calls reset", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue([
      { kind: "srs", text: "my rule\nkeep", is_default: false, updated_at: null, locked_suffix: "L", default_changed: true, default_text: "new rule\nkeep" },
      { kind: "translation", text: "t", is_default: true, updated_at: null, locked_suffix: "L", default_changed: false },
    ]);
    const reset = vi.spyOn(api, "resetPrompt").mockResolvedValue({ kind: "srs", text: "new rule\nkeep", is_default: true, updated_at: null, locked_suffix: "L" });
    render(<PromptsCard />);
    expect(await screen.findByText("A new default is available")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View differences" }));
    const diff = screen.getByLabelText(/Differences/);
    expect(diff.querySelector(".del")).toHaveTextContent("- my rule");
    expect(diff.querySelector(".add")).toHaveTextContent("+ new rule");
    fireEvent.click(screen.getByRole("button", { name: "Use new default" }));
    await waitFor(() => expect(reset).toHaveBeenCalledWith("srs"));
    fireEvent.click(screen.getByRole("tab", { name: "Translation" }));
    expect(screen.queryByText("A new default is available")).toBeNull();
  });
});
