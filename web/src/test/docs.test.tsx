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
  it("BUG-13: a failed copy to the Downloads folder is shown with its reason, and the cards still open", () => {
    const files = real.map((f) => ({ ...f, host_path: "", copy_error: "the app is not allowed to write there (run `make fix-output-owner` on the computer)" }));
    render(<DocumentsPanel job={job({ files })} localError={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Not saved to your Downloads folder\.Reason: the app is not allowed to write there.*make fix-output-owner.*The documents can still be opened here\./);
    expect(screen.queryByText("Saved to")).toBeNull();
    expect(screen.getAllByRole("link", { name: /Open / })).toHaveLength(2);
  });
  it("BUG-13: when only some files were copied, the alert names the ones that were not", () => {
    const files = real.map((f, i) => (i === 3 ? { ...f, host_path: "", copy_error: "the disk is full" } : f));
    render(<DocumentsPanel job={job({ files })} localError={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Not saved to your Downloads folder \(Meeting-Recording.*\.pdf\)\.Reason: the disk is full\./);
    expect(screen.getByText("~/Downloads/whisper-asr/AUDIO_X/")).toBeInTheDocument();
  });
  it("BUG-13: an older job with an empty host_path and no stored reason still gets a message", () => {
    render(<DocumentsPanel job={job({ files: real.map((f) => ({ ...f, host_path: "" })) })} localError={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Reason: the copy failed \(see the app log\)\./);
  });
  it("Regenerate (toolbar) posts with the default provider", async () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    const spy = vi.spyOn(api, "documents").mockResolvedValue(job({ status: "running" }));
    render(<ExportBar job={job({})} view={null} onView={() => {}} />);
    // change 18: Regenerate lives in the toolbar (docs exist → "Regenerate · <default>"), not in the panel
    expect(document.querySelector(".docs.v2 .dhead .btn")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Regenerate · OpenCode Go" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("j", "p1", "en"));
  });
  it("Document language: العربية sends lang ar and the running line drops the English translation", async () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    const spy = vi.spyOn(api, "documents").mockResolvedValue(job({ status: "running" }));
    const { rerender } = render(<ExportBar job={job({})} view={null} onView={() => {}} />);
    const sw = screen.getByRole("group", { name: "Document language" });
    expect(within(sw).getByRole("button", { name: "English" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(sw).getByRole("button", { name: "العربية" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate · OpenCode Go" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("j", "p1", "ar"));
    rerender(<ExportBar job={job({ status: "running" })} view={null} onView={() => {}} />);
    expect(screen.getByText("Generating Arabic documents…")).toBeInTheDocument();
  });
  it("lists both languages' documents with AR / EN tags (old files without lang count as EN)", () => {
    const ar = [F("srs", "html", "Notes-AR.html"), F("srs", "pdf", "Notes-AR.pdf")].map((f) => ({ ...f, lang: "ar" as const }));
    const g = groupDocs([...ar, ...real]);
    expect(g.map((x) => `${x.kind}:${x.lang}`)).toEqual(["srs:en", "translation:en", "srs:ar"]);
    render(<DocumentsPanel job={job({ files: [...ar, ...real] })} localError={null} />);
    const cards = Array.from(document.querySelectorAll(".dcard"));
    expect(cards.map((c) => c.querySelector(".nt-chip")?.textContent)).toEqual(["EN", "EN", "AR"]);
    expect(within(cards[2] as HTMLElement).getByRole("link", { name: /PDF/ })).toHaveAttribute("download", "Notes-AR.pdf");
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

describe("phone pass (2 Nov): a finished job with no speech", () => {
  it("disables Copy, Download and both halves of Generate alike, and says why once", () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    const empty = { ...job({ status: "none", files: [] }), segments: [], segment_count: 0 } as unknown as JobDetail;
    render(<ExportBar job={empty} view={null} onView={() => {}} />);
    expect(screen.getByRole("button", { name: /^Copy/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: /^Download/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Generate · OpenCode Go" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Choose provider" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText(/No speech in this recording — nothing to copy, download or summarise\./)).toBeInTheDocument();
  });
  it("review (2 Nov): the four stay focusable, point at the reason, and ignore clicks", () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    const spy = vi.spyOn(api, "documents");
    const empty = { ...job({ status: "none", files: [] }), segments: [], segment_count: 0 } as unknown as JobDetail;
    render(<ExportBar job={empty} view={null} onView={() => {}} />);
    const why = screen.getByText(/No speech in this recording/);
    expect(why.id).toBeTruthy();
    for (const b of [screen.getByRole("button", { name: /^Copy/ }), screen.getByRole("button", { name: /^Download/ }), screen.getByRole("button", { name: "Generate · OpenCode Go" }), screen.getByRole("button", { name: "Choose provider" })]) {
      expect(b).not.toHaveAttribute("disabled");
      expect(b).toHaveAttribute("aria-disabled", "true");
      expect(b).toHaveAttribute("aria-describedby", why.id);
      expect(b).toHaveAccessibleDescription(/No speech in this recording/);
      fireEvent.click(b);
    }
    expect(screen.queryByRole("menu")).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });
  it("a job with lines keeps all of them enabled and shows no reason", () => {
    const p: Provider = { id: "p1", kind: "opencode_go", label: "OpenCode Go", base_url: null, model: "m", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
    act(() => setStateForTests({ providers: [p] }));
    render(<ExportBar job={{ ...job({ status: "none", files: [] }), segment_count: 1 } as unknown as JobDetail} view={null} onView={() => {}} />);
    expect(screen.getByRole("button", { name: /^Download/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Generate · OpenCode Go" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Choose provider" })).toBeEnabled();
    expect(screen.queryByText(/No speech in this recording/)).toBeNull();
  });
});
