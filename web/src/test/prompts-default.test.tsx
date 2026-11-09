import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { emitChange } from "./changeFeed";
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
    // #71-9: the summary row carries the banner too; the editor opens on Edit
    expect(await screen.findByText("A new default is available · Requirements / Meeting notes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit Requirements / Meeting notes" }));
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

describe("#69 live updates: prompts", () => {
  const P = (srs: string) => [
    { kind: "srs" as const, text: srs, is_default: false, updated_at: null, locked_suffix: "L", default_changed: false },
    { kind: "translation" as const, text: "t", is_default: true, updated_at: null, locked_suffix: "L", default_changed: false },
  ];
  const box = () => screen.getByLabelText(/Task instructions for Requirements/) as HTMLTextAreaElement;
  const edit = async () => fireEvent.click(await screen.findByRole("button", { name: "Edit Requirements / Meeting notes" }));

  it("a clean tab shows instructions saved elsewhere", async () => {
    const get = vi.spyOn(api, "prompts").mockResolvedValueOnce(P("old rule")).mockResolvedValue(P("new rule"));
    render(<PromptsCard />);
    await edit();
    await waitFor(() => expect(box().value).toBe("old rule"));
    emitChange("prompts");
    await waitFor(() => expect(box().value).toBe("new rule"));
    expect(get).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
  });

  it("69a: a draft is kept with the note; Reload shows theirs", async () => {
    vi.spyOn(api, "prompts").mockResolvedValueOnce(P("old rule")).mockResolvedValue(P("new rule"));
    render(<PromptsCard />);
    await edit();
    await waitFor(() => expect(box().value).toBe("old rule"));
    fireEvent.change(box(), { target: { value: "my rule" } });
    emitChange("prompts");
    expect(await screen.findByText(/Requirements \/ Meeting notes has a new value\. Save keeps your Requirements \/ Meeting notes; Reload shows theirs\./)).toBeInTheDocument();
    expect(box().value).toBe("my rule");
    fireEvent.click(screen.getByRole("button", { name: /^Reload the Requirements/ }));
    expect(box().value).toBe("new rule");
    expect(screen.getByText("Reloaded · new values shown")).toBeInTheDocument();
  });
});

describe("#69 review S7: prompts", () => {
  it("when the server text becomes your draft, it is no longer a draft (a later change elsewhere is not a false clash)", async () => {
    const P = (srs: string) => [
      { kind: "srs" as const, text: srs, is_default: false, updated_at: null, locked_suffix: "L", default_changed: false },
      { kind: "translation" as const, text: "t", is_default: true, updated_at: null, locked_suffix: "L", default_changed: false },
    ];
    const box = () => screen.getByLabelText(/Task instructions for Requirements/) as HTMLTextAreaElement;
    const get = vi.spyOn(api, "prompts").mockResolvedValueOnce(P("old")).mockResolvedValueOnce(P("same"));
    render(<PromptsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Requirements / Meeting notes" }));
    await waitFor(() => expect(box().value).toBe("old"));
    fireEvent.change(box(), { target: { value: "same" } });
    emitChange("prompts");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole("button", { name: "✓ Saved" })).toBeInTheDocument());
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
  });
});
