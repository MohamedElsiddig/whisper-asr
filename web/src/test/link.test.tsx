import "fake-indexeddb/auto";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, JobDetail, LinkPreview, Settings } from "../api/types";
import { JobCard } from "../components/JobCard";
import { NewTranscription } from "../components/NewTranscription";
import { RecorderProvider } from "../lib/RecorderContext";
import {
  codeForStatus,
  errorCopy,
  fetchPct,
  fmtApprox,
  fmtSpan,
  hoursLabel,
  isRetryable,
  linkCode,
  linkSite,
  looksLikeUrl,
  measuredFromMessage,
  normalisePreview,
  previewMeta,
  siteLabel,
  sizeLabel,
} from "../lib/link";
import { HistoryPage } from "../pages/History";
import { TranscriptionDefaultsCard } from "../components/StorageCards";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
function stub(handler: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", f);
  return f;
}
const bodyOf = (init?: RequestInit) => JSON.parse(String(init?.body));

const settingsBase: Settings = {
  audio_retention_days: 7,
  transcript_retention_days: null,
  document_retention_days: null,
  model_idle_unload_min: 5,
  default_language: "auto",
};
const health = { ytdlp_version: "2026.10.10", limits: { max_upload_mb: 5120 }, worker: { setup: "ready", models: null } } as unknown as Health;

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/transcribe");
  // P9 79-8: the card reads the recording notice; keep it off the stubbed fetch these tests count.
  vi.spyOn(api, "consent").mockRejectedValue(new Error("not in this test"));
  vi.spyOn(api.calendars, "now").mockResolvedValue({ items: [] }); // #80-16: the event strip's read, likewise
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
});

// ---------------------------------------------------------------- helpers and copy (change 36)
describe("link helpers", () => {
  it("accepts the schemes the backend fetches (http and https), before any request is made", () => {
    expect(looksLikeUrl("https://www.youtube.com/watch?v=abc")).toBe(true);
    expect(looksLikeUrl("  https://youtu.be/abc  ")).toBe(true);
    // http is a real link: the backend fetches it, so the field must not call it invalid.
    expect(looksLikeUrl("http://www.youtube.com/watch?v=abc")).toBe(true);
    expect(looksLikeUrl("http://cdn.example.org/ep.mp3")).toBe(true);
    expect(looksLikeUrl("ftp://example.org/a.mp3")).toBe(false);
    expect(looksLikeUrl("youtube.com/watch?v=abc")).toBe(false);
    expect(looksLikeUrl("https://")).toBe(false);
    expect(looksLikeUrl("")).toBe(false);
    expect(looksLikeUrl("two words https://x.com")).toBe(false);
  });

  it("names the site from the URL", () => {
    expect(siteLabel("https://www.youtube.com/watch?v=a")).toBe("YouTube");
    expect(siteLabel("https://youtu.be/a")).toBe("YouTube");
    expect(siteLabel("https://vimeo.com/123")).toBe("Vimeo");
    expect(siteLabel("https://on.soundcloud.com/x")).toBe("SoundCloud");
    expect(siteLabel("https://cdn.example.org/ep-142.mp3")).toBe("Direct audio");
    expect(siteLabel("https://example.org/talks/one")).toBe("example.org");
  });

  it("formats an approximate size, exact for a direct file", () => {
    expect(fmtApprox(46137344)).toBe("~44 MB");
    expect(fmtApprox(46137344, true)).toBe("44 MB");
    expect(fmtApprox(1717986918)).toBe("~1.6 GB");
    expect(fmtApprox(null)).toBe("");
  });

  it("formats the length in the 'too long' sentence", () => {
    expect(fmtSpan(15120)).toBe("4 h 12 min");
    expect(fmtSpan(3600)).toBe("1 h");
    expect(fmtSpan(3120)).toBe("52 min");
  });

  it("builds the preview's meta line", () => {
    const p: LinkPreview = { site: "YouTube", title: "t", duration_sec: 2892, bytes_approx: 46137344, audio: true };
    expect(previewMeta(p, "https://www.youtube.com/watch?v=a")).toBe("48:12 · ~44 MB");
    const direct: LinkPreview = { site: "Direct audio", title: "t", duration_sec: 2165, bytes_approx: 34603008, audio: true };
    expect(previewMeta(direct, "https://cdn.example.org/ep.mp3")).toBe("36:05 · 33 MB");
  });

  it("reads a preview defensively and falls back to the URL", () => {
    expect(normalisePreview({ site: "YouTube", title: " Talk ", duration_sec: 2892, bytes_approx: 46137344 }, "https://youtu.be/a")).toEqual({
      site: "YouTube",
      title: "Talk",
      duration_sec: 2892,
      bytes_approx: 46137344,
      audio: true,
    });
    expect(normalisePreview({}, "https://vimeo.com/123")).toMatchObject({ site: "Vimeo", title: "vimeo.com", duration_sec: null, bytes_approx: null });
    expect(normalisePreview({ audio: false }, "https://vimeo.com/1").audio).toBe(false);
  });

  it("maps every backend code to the approved copy", () => {
    expect(errorCopy("invalid_url")).toBe("That doesn’t look like a link. Paste the whole address, starting with https://");
    expect(errorCopy("unsupported")).toBe("No audio at that link. Try a YouTube, Vimeo or SoundCloud page, or a direct audio file.");
    expect(errorCopy("removed")).toBe("This video is private or has been removed.");
    expect(errorCopy("signin_required")).toBe(
      "This one needs a signed-in account, and sign-in isn’t supported. Download the file and upload it instead.",
    );
    expect(errorCopy("bot_check")).toBe(
      "YouTube is asking this machine to confirm it isn’t a bot. Try again in a few minutes — a newer yt-dlp usually fixes it.",
    );
    expect(errorCopy("too_long", { durationSec: 15120 })).toBe(
      "That’s 4 h 12 min. Links are limited to 3 hours — download the file and upload it instead.",
    );
    expect(errorCopy("too_large", { bytes: 1717986918 })).toBe(
      "That file is about 1.6 GB. Links are limited to 1 GB — download it and upload it instead.",
    );
    expect(errorCopy("no_audio")).toBe("This video has no audio track.");
    expect(errorCopy("network", { site: "YouTube" })).toBe("Couldn’t reach YouTube. Check this machine’s connection and try again.");
    // No measurement from the backend: keep the cap, never invent a number.
    expect(errorCopy("too_long")).toBe("Links are limited to 3 hours — download the file and upload it instead.");
    expect(errorCopy("too_large")).toBe("Links are limited to 1 GB — download it and upload it instead.");
    expect(errorCopy("too_long", { durationSec: 15120, maxMinutes: 300 })).toContain("limited to 5 hours");
    expect(errorCopy("too_long", { maxMinutes: 90 })).toBe("Links are limited to 90 minutes — download the file and upload it instead.");
    expect(errorCopy("too_large", { maxMb: 512 })).toBe("Links are limited to 512 MB — download it and upload it instead.");
    expect(errorCopy("unknown")).toBe("That link couldn’t be used. Try another one.");
  });

  it("has friendly copy for the refusals that arrive without a code", () => {
    expect(errorCopy("link_disabled")).toBe("Link import is off. Turn it on in Settings → Storage & access, then try again.");
    expect(errorCopy("too_many")).toBe("Downloads are already running. Wait for one to finish, then try again.");
    expect(errorCopy("no_space")).toBe("Not enough free disk space for this download. Free some space or delete old jobs, then try again.");
    expect(errorCopy("url_too_long")).toBe("That link is too long to fetch. Paste the video’s page address instead.");
    expect(errorCopy("unavailable")).toBe("Link import isn’t available on this machine. Check that the app was set up with yt-dlp, then try again.");
  });

  it("reads a code off the HTTP status when the body has none", () => {
    expect(codeForStatus(403, "unknown", "link import is off in Settings")).toBe("link_disabled");
    expect(codeForStatus(429, "unknown", "3 downloads are already running.")).toBe("too_many");
    expect(codeForStatus(507, "unknown", "No space left on device")).toBe("no_space");
    expect(codeForStatus(503, "unknown", "yt-dlp is missing")).toBe("unavailable");
    expect(codeForStatus(413, "unknown", "")).toBe("too_large");
    // FastAPI's own validation 422: the URL field, not a link the app can use.
    expect(codeForStatus(422, "unknown", JSON.stringify([{ type: "string_too_long", loc: ["body", "url"], msg: "String should have at most 4096 characters" }]))).toBe("url_too_long");
    expect(codeForStatus(422, "unknown", JSON.stringify([{ type: "url_parsing", loc: ["body", "url"] }]))).toBe("invalid_url");
    // A code the body does carry always wins over the status.
    expect(codeForStatus(429, "too_long", "")).toBe("too_long");
    expect(codeForStatus(418, "unknown", "")).toBe("unknown");
  });

  it("reads the measurement out of the backend's prose, and never invents one", () => {
    expect(measuredFromMessage("too_long", "That's 4 h 12 min. Links are limited to 3 hours - download the file and upload it instead.")).toEqual({
      durationText: "4 h 12 min",
    });
    expect(measuredFromMessage("too_large", "That file is about 1.6 GB. Links are limited to 1 GB - download it and upload it instead.")).toEqual({
      sizeText: "1.6 GB",
    });
    // The generic yt-dlp messages carry no number: the cap-only sentence stays.
    expect(measuredFromMessage("too_large", "That file is larger than the link limit - download it and upload it instead.")).toEqual({});
    expect(measuredFromMessage("too_long", "That link is longer than the link limit - download the file and upload it instead.")).toEqual({});
    expect(measuredFromMessage("removed", "That's 4 h. Links are limited")).toEqual({});
    // The number reaches the approved sentence.
    expect(errorCopy("too_long", measuredFromMessage("too_long", "That's 4 h 12 min. Links are limited to 3 hours - x"))).toBe(
      "That’s 4 h 12 min. Links are limited to 3 hours — download the file and upload it instead.",
    );
  });

  it("labels the caps for the Settings hint", () => {
    expect(hoursLabel(180)).toBe("3 h");
    expect(hoursLabel(90)).toBe("90 min");
    expect(sizeLabel(1024)).toBe("1 GB");
    expect(sizeLabel(500)).toBe("500 MB");
  });

  it("knows which failures are worth another try", () => {
    expect(isRetryable("bot_check")).toBe(true);
    expect(isRetryable("network")).toBe(true);
    expect(isRetryable("too_many")).toBe(true); // the queue drains
    expect(isRetryable("removed")).toBe(false);
    expect(isRetryable("too_long")).toBe(false);
    expect(isRetryable("link_disabled")).toBe(false); // needs Settings, not a retry
    expect(isRetryable("no_space")).toBe(false);
    expect(isRetryable("url_too_long")).toBe(false);
  });

  it("normalises the backend's spellings of a code", () => {
    expect(linkCode("too_long")).toBe("too_long");
    expect(linkCode("LOGIN_REQUIRED")).toBe("signin_required");
    expect(linkCode("file_too_large")).toBe("too_large");
    expect(linkCode("timeout")).toBe("network");
    expect(linkCode("something_else")).toBe("unknown");
    expect(linkCode(null)).toBe("unknown");
  });

  it("reads progress and the site off a job", () => {
    expect(fetchPct({ fetch_progress: 0.43, progress: 0.1 })).toBe(43);
    expect(fetchPct({ progress: 0.5 })).toBe(50);
    expect(fetchPct({ fetch_progress: 2, progress: 0 })).toBe(100); // clamped
    expect(linkSite({ site: "YouTube", source_url: "https://www.youtube.com/watch?v=a" })).toBe("youtube.com");
    expect(linkSite({ site: "YouTube" })).toBe("YouTube");
    expect(linkSite({})).toBe("");
  });
});

// ---------------------------------------------------------------- entry point and dialog
const PREVIEW: LinkPreview = { site: "YouTube", title: "Conference talk", duration_sec: 2892, bytes_approx: 46137344, audio: true };

function renderCard(settings: Partial<Settings> = {}) {
  act(() => setStateForTests({ settings: { ...settingsBase, ...settings }, health, workers: null, jobs: [], details: {} }));
  return render(
    <RecorderProvider>
      <NewTranscription />
    </RecorderProvider>,
  );
}

const openDialog = () => fireEvent.click(screen.getByRole("button", { name: /From a link/ }));
/** 52d: Language, Worker, Model, Names, microphone, source and Live sit behind the card's Options disclosure. */
const openOptions = () => fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
const dialog = () => screen.getByRole("dialog", { name: "Transcribe from a link" });
const linkField = () => screen.getByLabelText("Link to the audio");

describe("From a link: the entry and the dialog (36a/36b/36c)", () => {
  it("is the third action beside Record and Upload file (52d)", () => {
    stub(() => json(PREVIEW));
    renderCard();
    const entry = screen.getByRole("button", { name: /From a link/ });
    expect(entry).toHaveClass("btn", "ghost", "li-open");
    expect(entry.parentElement).toHaveClass("acts-r", "li-3");
    expect(within(entry.parentElement as HTMLElement).getByRole("button", { name: "Record" })).toBeInTheDocument();
    expect(within(entry.parentElement as HTMLElement).getByRole("button", { name: /Upload file/ })).toBeInTheDocument();
    // 52d: Record is the one filled primary, and it is a split (▾ = Mic only / Mic + call audio)
    expect(within(entry.parentElement as HTMLElement).getByRole("button", { name: /Upload file/ })).toHaveClass("btn");
    expect(entry.parentElement!.querySelector(".split.primary .btn")).toHaveClass("primary");
    // phone: the third button takes its own row beside Upload file
    expect(css).toMatch(/@media \(max-width: 700px\)[\s\S]*\.acts-r \.li-open \{ flex: 1 1 40%; height: 44px;/);
  });

  it("opens on the empty state: placeholder, helper, legal line, version, disabled Transcribe", () => {
    stub(() => json(PREVIEW));
    renderCard();
    openDialog();
    expect(dialog()).toBeInTheDocument();
    expect(linkField()).toHaveAttribute("placeholder", "Paste a link");
    expect(linkField()).toHaveFocus();
    expect(screen.getByText("YouTube, Vimeo, SoundCloud, or a direct audio file.")).toBeInTheDocument();
    expect(screen.getByText("Only download content you have the right to use. The audio is fetched on this machine and never uploaded.")).toBeInTheDocument();
    expect(screen.getByText("yt-dlp 2026.10.10")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Paste" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("looks the link up, then shows the preview with title, length and size", async () => {
    const fetchMock = stub(() => json(PREVIEW));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    expect(screen.getByText("Looking up the link…")).toBeInTheDocument();
    expect(dialog().querySelector(".lb")).toHaveAttribute("aria-busy", "true");

    const title = await screen.findByText("Conference talk");
    expect(title).toHaveClass("li-title");
    expect(title).toHaveAttribute("title", "Conference talk");
    expect(screen.getByText("YouTube")).toHaveClass("li-site");
    expect(screen.getByText("48:12 · ~44 MB")).toHaveClass("li-meta");
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeEnabled();
    const resolveCall = fetchMock.mock.calls[0];
    expect(resolveCall[0]).toBe("/api/link/resolve");
    expect(resolveCall[1]?.method).toBe("POST");
    expect(bodyOf(resolveCall[1])).toEqual({ url: "https://www.youtube.com/watch?v=FOSDEM2026x" });
    expect(screen.getByRole("button", { name: "Clear" })).toBeInTheDocument();
  });

  it("looks up an http link instead of calling it invalid", async () => {
    const fetchMock = stub(() => json({ ...PREVIEW, site: "Direct audio", title: "Episode 142 — Local speech recognition" }));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "http://cdn.example.org/podcasts/ep-142.mp3" } });
    expect(await screen.findByText("Episode 142 — Local speech recognition")).toBeInTheDocument();
    expect(bodyOf(fetchMock.mock.calls[0][1])).toEqual({ url: "http://cdn.example.org/podcasts/ep-142.mp3" });
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeEnabled();
  });

  it("pastes from the clipboard and looks it up", async () => {
    stub(() => json({ ...PREVIEW, site: "Vimeo", title: "Local speech recognition, one year on" }));
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { readText: vi.fn(async () => "https://vimeo.com/123") } });
    renderCard();
    openDialog();
    fireEvent.click(screen.getByRole("button", { name: "Paste" }));
    // The clipboard read is a second async hop on top of the debounce: give it room on a busy CI box.
    await waitFor(() => expect(linkField()).toHaveValue("https://vimeo.com/123"), { timeout: 3000 });
    expect(await screen.findByText("Local speech recognition, one year on", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("keeps the URL and shows the invalid-link copy for something that isn't a link", async () => {
    const fetchMock = stub(() => json(PREVIEW));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "youtube.com/watch?v=FOSDEM2026x" } });
    fireEvent.keyDown(linkField(), { key: "Enter" });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That doesn’t look like a link. Paste the whole address, starting with https://",
    );
    expect(linkField()).toHaveValue("youtube.com/watch?v=FOSDEM2026x");
    expect(linkField()).toHaveAttribute("aria-invalid", "true");
    expect(dialog().querySelector(".li-fld")).toHaveAttribute("data-bad", "1");
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("turns a backend refusal into its own sentence and offers Try again only where it helps", async () => {
    // The backend's own body (imports.LinkError.payload): error and detail are the same prose.
    const said = "That's 4 h 12 min. Links are limited to 3 hours - download the file and upload it instead.";
    stub(() => json({ error: said, detail: said, code: "too_long", retryable: false }, 422));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=all-hands-2026" } });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That’s 4 h 12 min. Links are limited to 3 hours — download the file and upload it instead.",
    );
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("keeps the size in the too-large copy", async () => {
    const said = "That file is about 1.6 GB. Links are limited to 1 GB - download it and upload it instead.";
    stub(() => json({ error: said, detail: said, code: "too_large" }, 422));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://cdn.example.org/archive/lecture.flac" } });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That file is about 1.6 GB. Links are limited to 1 GB — download it and upload it instead.",
    );
  });

  it("offers Try again for a bot check, and resolves again", async () => {
    let calls = 0;
    const fetchMock = stub(() =>
      ++calls === 1
        ? json({ error: "YouTube is asking this machine to confirm it isn't a bot.", detail: "…", code: "bot_check", retryable: true }, 502)
        : json(PREVIEW),
    );
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("YouTube is asking this machine to confirm it isn’t a bot.");
    const again = screen.getByRole("button", { name: "Try again" });
    expect(again).toBeEnabled();
    fireEvent.click(again);
    expect(await screen.findByText("Conference talk")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Transcribe" })).toBeEnabled();
    // A resolve failure repeats the lookup — it must not create a job.
    expect(fetchMock.mock.calls.filter(([u]) => u === "/api/link/resolve").length).toBe(2);
    expect(fetchMock.mock.calls.some(([u]) => u === "/api/jobs/from-url")).toBe(false);
  });

  it("names the site it couldn't reach", async () => {
    stub(() => json({ error: "Couldn't download that link.", detail: "…", code: "network", retryable: true }, 502));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn’t reach YouTube. Check this machine’s connection and try again.",
    );
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("repeats the POST when the failure came from submitting, not the lookup", async () => {
    let posts = 0;
    const fetchMock = stub((url) => {
      if (url.startsWith("/api/link/resolve")) return json(PREVIEW);
      if (url === "/api/jobs/from-url") {
        posts += 1;
        if (posts === 1) return json({ error: "3 downloads are already running.", detail: "…", code: "too_many", retryable: true }, 429);
        return json({ id: "lj", status: "fetching", source: "link", filename: "Whisper in production.m4a", created_at: new Date().toISOString(), segments: [], documents: { status: "none", error: null, files: [] } }, 201);
      }
      return json({});
    });
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    await screen.findByText("Conference talk");
    fireEvent.click(screen.getByRole("button", { name: "Transcribe" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Downloads are already running. Wait for one to finish, then try again.");
    // The preview stays, so the owner can see which link is being retried.
    expect(screen.getByText("Conference talk")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(fetchMock.mock.calls.filter(([u]) => u === "/api/link/resolve").length).toBe(1);
    expect(posts).toBe(2);
  });

  it("turns a 403 with no code into the Settings sentence", async () => {
    stub(() => json({ error: "link import is off in Settings", detail: "link import is off in Settings" }, 403));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Link import is off. Turn it on in Settings → Storage & access, then try again.");
    expect(alert).not.toHaveTextContent("link import is off in Settings"); // never the raw sentence
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("has copy for a full disk and for an over-long URL", async () => {
    stub((url, init) => {
      if (url !== "/api/link/resolve") return json({});
      const { url: asked } = bodyOf(init) as { url: string };
      return asked.includes("archive")
        ? json({ error: "No space left on device", detail: "No space left on device", code: "no_space" }, 507)
        : json({ detail: [{ type: "string_too_long", loc: ["body", "url"], msg: "String should have at most 4096 characters" }] }, 422);
    });
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://cdn.example.org/archive/lecture.flac" } });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Not enough free disk space for this download. Free some space or delete old jobs, then try again.",
    );
    // 4,100 characters: over the API's MAX_URL_CHARS, so FastAPI itself answers 422 with no code.
    fireEvent.change(linkField(), { target: { value: "https://example.org/" + "a".repeat(4100) } });
    expect(await screen.findByText("That link is too long to fetch. Paste the video’s page address instead.")).toBeInTheDocument();
    expect(dialog().querySelector(".li-fld")).toHaveAttribute("data-bad", "1");
    expect(linkField()).toHaveAttribute("aria-invalid", "true");
  });

  it("falls back to the backend's own message for a code it doesn't know", async () => {
    stub(() => json({ error: "The extractor gave up.", detail: "The extractor gave up.", code: "mystery" }, 502));
    renderCard();
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://example.org/a" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("The extractor gave up.");
  });

  it("creates the job with the card's Language and closes", async () => {
    const fetchMock = stub((url) => {
      if (url.startsWith("/api/link/resolve")) return json(PREVIEW);
      if (url === "/api/jobs/from-url") return json({ id: "lj", status: "fetching", source: "link", source_url: "https://www.youtube.com/watch?v=x", filename: "Whisper in production.m4a", created_at: new Date().toISOString(), segments: [], documents: { status: "none", error: null, files: [] } }, 201);
      return json({});
    });
    renderCard();
    openOptions();
    fireEvent.click(screen.getByRole("button", { name: "English" })); // the card's Language switch, behind Options (52d)
    openDialog();
    fireEvent.change(linkField(), { target: { value: "https://www.youtube.com/watch?v=FOSDEM2026x" } });
    await screen.findByText("Conference talk");
    fireEvent.click(screen.getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const post = fetchMock.mock.calls.find(([u]) => u === "/api/jobs/from-url")!;
    expect(bodyOf(post[1])).toEqual({ url: "https://www.youtube.com/watch?v=FOSDEM2026x", language: "en" });
    expect(window.location.hash).toBe("#/job/lj");
  });

  it("closes on Escape and gives focus back to From a link", async () => {
    stub(() => json(PREVIEW));
    renderCard();
    openDialog();
    expect(linkField()).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /From a link/ })).toHaveFocus();
  });

  it("is not drawn at all when Settings → Link import is Off", () => {
    const fetchMock = stub(() => json(PREVIEW));
    renderCard({ import_enabled: false });
    expect(screen.queryByRole("button", { name: /From a link/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Upload file/ }).parentElement).not.toHaveClass("li-3");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------- the fetching job card (36d)
const fetchJob = (o: Partial<JobDetail> = {}): JobDetail =>
  ({
    id: "lj",
    filename: "conference talk.m4a",
    status: "fetching",
    source: "link",
    source_url: "https://www.youtube.com/watch?v=FOSDEM2026x",
    site: "YouTube",
    audio_sec: 2892,
    language_req: "auto",
    audio_available: false,
    fetch_progress: 0.43,
    fetch_bytes: 19 * 1024 * 1024,
    fetch_total: 44 * 1024 * 1024,
    created_at: new Date().toISOString(),
    segments: [],
    documents: { status: "none", error: null, files: [] },
    ...o,
  }) as unknown as JobDetail;

describe("a job that is fetching its audio", () => {
  it("shows ● Fetching, the site, the length and the download progress", () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    const { container } = render(<JobCard job={fetchJob()} onNew={() => {}} />);
    const head = container.querySelector(".ch.jh small")!;
    expect(head).toHaveTextContent("● Fetching · youtube.com · 48:12");
    expect(container.querySelector(".jst")).toHaveClass("run"); // amber, like Running
    expect(screen.getByText("Downloading… 43%")).toBeInTheDocument();
    expect(screen.getByText("· 19 / 44 MB")).toBeInTheDocument();
    const bar = screen.getByRole("progressbar", { name: "Download progress" });
    expect(bar).toHaveAttribute("aria-valuenow", "43");
    expect(screen.getByText("Then it joins the queue like any other recording.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("cancels the download from the card", async () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    const cancel = vi.spyOn(api, "cancel").mockResolvedValue(fetchJob({ status: "cancelled", fetch_status: "cancelled" }));
    render(<JobCard job={fetchJob()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("lj"));
  });

  it("moves the text in 5 % steps so a screen reader is not spammed", () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    const { rerender } = render(<JobCard job={fetchJob({ fetch_progress: 0.41 })} onNew={() => {}} />);
    expect(screen.getByText("Downloading… 41%")).toBeInTheDocument();
    rerender(<JobCard job={fetchJob({ fetch_progress: 0.43 })} onNew={() => {}} />);
    expect(screen.getByText("Downloading… 41%")).toBeInTheDocument();
    rerender(<JobCard job={fetchJob({ fetch_progress: 0.46 })} onNew={() => {}} />);
    expect(screen.getByText("Downloading… 46%")).toBeInTheDocument();
  });

  it("keeps a cancelled download as a job, with the copy that says nothing was saved", () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    render(<JobCard job={fetchJob({ status: "cancelled", fetch_status: "cancelled", audio_sec: null })} onNew={() => {}} />);
    expect(screen.getByText("The download was cancelled. Nothing was saved, and no transcript was made.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Upload another/ })).toBeInTheDocument();
  });

  it("deletes a cancelled download and goes back to History", async () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    const remove = vi.spyOn(api, "remove").mockResolvedValue(undefined);
    render(<JobCard job={fetchJob({ status: "cancelled", fetch_status: "cancelled", audio_sec: null })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("lj"));
    expect(window.location.hash).toBe("#/history");
  });

  it("still offers Retry on a failed fetch (History keeps the row)", () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    render(<JobCard job={fetchJob({ status: "failed", fetch_status: "failed", audio_sec: null, error: "The download stopped making progress." })} onNew={() => {}} />);
    expect(screen.getByText("Download failed: The download stopped making progress.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeEnabled();
  });

  it("then reads as an ordinary queued job", () => {
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {} }));
    const { container } = render(<JobCard job={fetchJob({ status: "queued", fetch_status: "done", queue_position: 2, audio_available: true })} onNew={() => {}} />);
    expect(container.querySelector(".jst")).toHaveTextContent("Queued · #2");
    expect(container.querySelector(".li-prog")).toBeNull();
  });
});

// ---------------------------------------------------------------- History (36e)
describe("History with a fetching job", () => {
  it("shows fetching · 43%, Auto and Cancel + Open", async () => {
    const fetchMock = stub((url) => {
      if (url.startsWith("/api/jobs")) return json({ items: [fetchJob()], next_cursor: null });
      return json({});
    });
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {}, jobsLoaded: true }));
    render(<HistoryPage />);
    const row = (await screen.findByText("conference talk.m4a")).closest("tr")!;
    expect(within(row).getByText("fetching · 43%").closest(".status")).toHaveClass("run");
    expect(within(row).getByText("Auto")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: /Open/ })).toHaveAttribute("href", "#/job/lj");
    // no "audio deleted" note while the audio is still being fetched
    expect(within(row).queryByText(/audio deleted/)).toBeNull();
    expect(fetchMock).toHaveBeenCalled();
  });

  it("filters by fetching in the status select", async () => {
    const fetchMock = stub((url) => (url.startsWith("/api/jobs") ? json({ items: [fetchJob()], next_cursor: null }) : json({})));
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {}, jobsLoaded: true }));
    render(<HistoryPage />);
    const select = screen.getByRole("combobox", { name: "Status" });
    expect(within(select).getByRole("option", { name: "fetching" })).toHaveValue("fetching");
    fireEvent.change(select, { target: { value: "fetching" } });
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes("status=fetching"))).toBe(true));
  });

  it("cancels from the row without opening the job", async () => {
    const fetchMock = stub((url, init) => {
      if (url === "/api/jobs/lj/cancel" && init?.method === "POST") return json(fetchJob({ status: "cancelled", fetch_status: "cancelled" }));
      if (url.startsWith("/api/jobs")) return json({ items: [fetchJob()], next_cursor: null });
      return json({});
    });
    act(() => setStateForTests({ settings: settingsBase, jobs: [], details: {}, jobsLoaded: true }));
    render(<HistoryPage />);
    const row = (await screen.findByText("conference talk.m4a")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => u === "/api/jobs/lj/cancel")).toBe(true));
  });
});

// ---------------------------------------------------------------- Settings (36f)
describe("Transcription defaults → Link import", () => {
  it("shows On/Off with the hint and caps, and saves with the card's Save button", async () => {
    act(() => setStateForTests({ settings: { ...settingsBase, import_enabled: true } }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settingsBase, import_enabled: false } as Settings);
    render(<TranscriptionDefaultsCard />);
    // #71-7: a switch (role=switch, aria-checked), described by the hint; the payload is unchanged
    const box = screen.getByRole("switch", { name: "Link import" });
    expect(box).toHaveAttribute("aria-checked", "true");
    expect(box).toHaveAccessibleDescription(/Fetch the audio from a link on this machine with yt-dlp · up to 3 h \/ 1 GB\. Off hides “From a link”\./);
    expect(screen.getByText(/Fetch the audio from a link on this machine with yt-dlp · up to 3 h \/ 1 GB\. Off hides “From a link”\./)).toBeInTheDocument();
    fireEvent.click(box);
    expect(box).toHaveAttribute("aria-checked", "false");
    expect(within(box).getByText("Off")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ import_enabled: false }));
  });

  it("Hide call echo (P4 S5, 78-10): On by default, described, saved as echo_filter", async () => {
    act(() => setStateForTests({ settings: { ...settingsBase } }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settingsBase, echo_filter: false } as Settings);
    render(<TranscriptionDefaultsCard />);
    const box = screen.getByRole("switch", { name: "Hide call echo" });
    expect(box).toHaveAttribute("aria-checked", "true");
    expect(box).toHaveAccessibleDescription("on calls, hide lines your mic picked up from the speakers · each call can show them again");
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ echo_filter: false }));
  });

  it("Find speakers (P4, 78-10): On by default, names the minimum length, saved as speakers_auto", async () => {
    act(() => setStateForTests({ settings: { ...settingsBase } }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settingsBase, speakers_auto: false } as Settings);
    const { unmount } = render(<TranscriptionDefaultsCard />);
    const box = screen.getByRole("switch", { name: "Find speakers" });
    expect(box).toHaveAttribute("aria-checked", "true");
    expect(box).toHaveAccessibleDescription("uploads, recordings and links over 1 minute · not the API, dictation or Home Assistant");
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ speakers_auto: false }));
    unmount();
    act(() => setStateForTests({ settings: { ...settingsBase, speakers_min_sec: 90 } }));
    render(<TranscriptionDefaultsCard />);
    expect(screen.getByText(/links over 90 s ·/)).toBeInTheDocument();
  });

  it("names the caps the backend enforces when they are not the defaults", () => {
    act(() => setStateForTests({ settings: { ...settingsBase, import_enabled: true, import_max_minutes: 300, import_max_mb: 2048 } }));
    render(<TranscriptionDefaultsCard />);
    expect(screen.getByText(/up to 5 h \/ 2 GB/)).toBeInTheDocument();
  });
});
