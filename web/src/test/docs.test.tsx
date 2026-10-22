import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { JobDetail, Provider } from "../api/types";
import { DocumentsPanel, ExportBar, groupDocs, prettyDocName, tildePath } from "../components/ExportBar";

afterEach(() => vi.restoreAllMocks());
const F = (kind: "srs" | "translation", format: "html" | "pdf", name: string, title?: string) => ({ kind, format, name, url: `/d/${name}`, host_path: `/Users/me/Downloads/whisper-asr/AUDIO_X/${name}`, title });
const real = [
  F("translation", "html", "Conversation-2026-10-21-EN.html"),
  F("translation", "pdf", "Conversation-2026-10-21-EN.pdf"),
  F("srs", "html", "Meeting-Recording-and-Action-Point-Extraction-Tool-System-Requirements.html"),
  F("srs", "pdf", "Meeting-Recording-and-Action-Point-Extraction-Tool-System-Requirements.pdf"),
];
const job = (docs: object) => ({ id: "j", status: "done", segments: [{ idx: 0, start: 0, end: 1, text: "x" }], documents: { status: "done", error: null, files: real, provider_label: "OpenCode Go", model: "deepseek-v4.1-flash", doc_type: "srs", ...docs } }) as unknown as JobDetail;

describe("documents panel (change 13)", () => {
  it("prettifies file names until DocFile.title ships", () => {
    expect(prettyDocName("Conversation-2026-10-21-EN.html")).toBe("Conversation · 21 Oct 2026");
    expect(prettyDocName("Meeting-Recording-and-Action-Point-Extraction-Tool-System-Requirements.pdf")).toBe("Meeting Recording and Action Point Extraction Tool");
    expect(tildePath("/Users/you/Downloads/whisper-asr/A/")).toBe("~/Downloads/whisper-asr/A/");
  });
  it("groups html + pdf into one card per kind, requirements first, and prefers the backend title", () => {
    const g = groupDocs([...real.slice(0, 2), F("srs", "html", "x.html", "Real Title"), F("srs", "pdf", "x.pdf", "Real Title")]);
    expect(g.map((x) => x.kind)).toEqual(["srs", "translation"]);
    expect(g[0]).toMatchObject({ title: "Real Title", html: { name: "x.html" }, pdf: { name: "x.pdf" } });
  });
  it("renders cards with Open (new tab) and PDF (download), header and saved path", () => {
    render(<DocumentsPanel job={job({ generated_at: new Date(Date.now() - 120_000).toISOString() })} localError={null} />);
    expect(screen.getByText(/2 min ago · via OpenCode Go · deepseek-v4.1-flash/)).toBeInTheDocument();
    const req = screen.getByText("System requirements").closest(".dcard") as HTMLElement;
    expect(within(req).getByText("Meeting Recording and Action Point Extraction Tool")).toBeInTheDocument();
    const open = within(req).getByRole("link", { name: /Open System requirements/ });
    expect(open).toHaveAttribute("target", "_blank");
    expect(open.getAttribute("href")).toMatch(/\.html$/);
    expect(within(req).getByRole("link", { name: /PDF/ })).toHaveAttribute("download");
    expect(screen.getByText("English translation").closest(".dcard")).toHaveClass("tr");
    expect(screen.getByText("~/Downloads/whisper-asr/AUDIO_X/")).toBeInTheDocument();
  });
  it("Regenerate (toolbar) posts with the default provider", async () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    const spy = vi.spyOn(api, "documents").mockResolvedValue(job({ status: "running" }));
    render(<ExportBar job={job({})} view={null} onView={() => {}} />);
    // change 18: Regenerate lives in the toolbar (docs exist → "Regenerate · <default>"), not in the panel
    expect(document.querySelector(".docs.v2 .dhead .btn")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Regenerate · OpenCode Go" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("j", "p1"));
  });
});

describe("failed regenerate keeps the earlier documents (QA 2026-10-21)", () => {
  it("shows the error and still lists the previous cards and saved path", () => {
    render(<DocumentsPanel job={job({ status: "failed", error: "API error 500: boom" })} localError={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Document generation failed\. API error 500: boom/);
    expect(screen.getAllByRole("link", { name: /^Open / })).toHaveLength(2);
    expect(screen.getByText("~/Downloads/whisper-asr/AUDIO_X/")).toBeInTheDocument();
  });
  it("a first-time failure (no files) shows only the error", () => {
    render(<DocumentsPanel job={job({ status: "failed", error: "nope", files: [] })} localError={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent("nope");
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });
});
