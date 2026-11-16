import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { pollResidency, useStore } from "../api/store";
import { API_BASE, FALLBACK } from "../lib/constants";
import { engineOf, fmtGB, shortDevice } from "../lib/format";
import { healthView } from "../lib/health";
import { machineNoun, platformDevice, useHostPlatform } from "../lib/platform";
import { downloadWorker, managedWorker } from "../lib/models";
import { hrefFor, useRoute, type Page } from "../lib/router";
import { scrollTopOnPlainClick } from "../lib/scroll";
import { DEFAULT_SYSTEM_LOC, systemCrumbText, useSystemCrumb } from "../lib/systemSections";
import type { Theme } from "../lib/theme";
import { builtinLoaded } from "../lib/vram";
import { Icon, type IconName } from "./Icons";
import { LiveChip, useLiveView } from "./LiveChip";
import { useNoteCrumb } from "./NoteBar";
import { NetworkPill } from "./NetworkOpen";
import { EndedEarlyNotice, GlobalRecordingBar, RecoveryCard } from "./RecordingBar";

/**
 * Change 52a (approved 2026-10-27): two pages for the work — **Transcribe** and **History** — then a `Settings`
 * micro-label over **System** and **API**. The Search page folded into History (52b); the open transcript is
 * `#/job/{id}` and lights **History** (52c); a note page (`#/note/{id}`) lights **Notes** (P9).
 */
const NAV: { page: Exclude<Page, "job" | "note">; label: string; icon: IconName }[] = [
  { page: "transcribe", label: "Transcribe", icon: "mic" },
  { page: "history", label: "History", icon: "hist" },
  // P9 79-1M + 78-12T (owner, 11 Nov): Notes after History; seven phone tabs in one sideways row.
  { page: "notes", label: "Notes", icon: "notes" },
  // #72-1 (option B, owner 9 Nov): every dictation take, under History; the phone's 3rd of 5 tabs.
  { page: "dictation", label: "Dictation", icon: "dict" },
  // #78-11 C + 78-12T (owner, 11 Nov): People after Dictation; the phone tab row scrolls sideways.
  { page: "people", label: "People", icon: "people" },
  { page: "system", label: "System", icon: "srv" },
  { page: "api", label: "API", icon: "code" },
];
const SETTINGS_FROM = 5; // System and API sit under the micro-label

/** A transcript is part of History, not a page of its own in the nav; a note page is part of Notes. */
const navPage = (page: Page): Exclude<Page, "job" | "note"> => (page === "job" ? "history" : page === "note" ? "notes" : page);

export const TITLES: Record<Page, [string, string]> = {
  transcribe: ["Transcribe", "/ new"],
  history: ["History", "/ all recordings"],
  notes: ["Notes", "/ all notes"],
  note: ["Notes", "/ note"],
  dictation: ["Dictation", "/ every take"],
  people: ["People", "/ who the app can name"],
  // Change 52c: the top bar reads `History / <file name>`; the crumb is filled from the open job.
  job: ["History", ""],
  // #71-2: the crumb names the open tab and section (`System / Machines & models · Workers`), from the page.
  system: ["System", `/ ${systemCrumbText(DEFAULT_SYSTEM_LOC)}`],
  api: ["API", "/ OpenAI-compatible"],
};

export function Sidebar({ page }: { page: Page }) {
  const device = useStore((s) => s.health?.worker.device);
  const platform = useHostPlatform();
  return (
    <aside className="side" aria-label="Main">
      {/* Owner request (27 Oct 2026): the brand is the way home. A hash link, so the browser keeps the scheme, host
          and port it served the page from (a LAN IP, a TLS alias, loopback — whatever is in the address bar) and the
          session with it. Never an absolute URL and never assigning to `location.href` — that would reload. */}
      <a className="brand" href={hrefFor.transcribe} aria-label="Whisper ASR — home"
         aria-describedby="brand-device" title="Back to Transcribe" onClick={scrollTopOnPlainClick}>
        <div className="logo" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#fff" strokeWidth="1.6" strokeLinecap="round"><path d="M2 7v2M5 5v6M8 3v10M11 5v6M14 7v2" /></svg>
        </div>
        <div>
          <b>Whisper ASR</b>
          <small id="brand-device">{machineNoun(platform)} · {shortDevice(platformDevice(platform, device))}</small>
        </div>
      </a>
      <nav className="nav" aria-label="Pages">
        {NAV.map((n, i) => (
          <Fragment key={n.page}>
            {i === SETTINGS_FROM && <div className="grp" role="presentation">Settings</div>}
            <a href={hrefFor[n.page]} aria-current={n.page === navPage(page) ? "page" : undefined} onClick={scrollTopOnPlainClick}>
              <Icon name={n.icon} />
              {n.label}
            </a>
          </Fragment>
        ))}
      </nav>
      <div className="endpoint">
        <div className="micro">Endpoint</div>
        <div className="t">OpenAI-compatible</div>
        <div className="u">{API_BASE}/v1</div>
      </div>
    </aside>
  );
}

export function HealthPill() {
  const h = useStore((s) => s.health);
  const err = useStore((s) => s.healthError);
  const platform = useHostPlatform();
  const v = healthView(h, err, platform);
  // #69b: while the page isn't live the pill is the last known state — grey with "· last known" (hidden on a phone,
  // where the live chip takes its place).
  const view = useLiveView();
  const stale = view === "rec" || view === "off";
  return (
    <span className={`pill ${stale ? "neutral stale" : v.tone}`} role="status" aria-live="polite" title={stale ? "Last known state — the page isn't updating" : undefined}>
      <span className="dot" aria-hidden="true" />
      {v.label}
      {stale ? <span className="hint">· last known</span> : v.hint && <span className="hint">· {v.hint}</span>}
    </span>
  );
}

/** The model this machine is holding right now — Whisper (with the worker that holds it) or the clean-up model. */
type Resident =
  | { kind: "whisper"; workerId: string; model: string; label: string }
  | { kind: "text"; model: string; label: string };

export function TopBar({ page, theme, onToggleTheme }: { page: Page; theme: Theme; onToggleTheme: () => void }) {
  const w = useStore((s) => s.health?.worker);
  const workers = useStore((s) => s.workers);
  const builtin = useStore((s) => s.builtinText);
  const platform = useHostPlatform();
  const route = useRoute();
  const openJob = useStore((s) => (route.jobId ? s.details[route.jobId] : undefined));
  const jobs = useStore((s) => s.jobs);
  const [title, fixedCrumb] = TITLES[page];
  // Change 52c: `History / <file name>` — the hub names the recording it shows.
  const jobName = route.page === "job" ? openJob?.filename ?? jobs.find((j) => j.id === route.jobId)?.filename : undefined;
  const sysCrumb = useSystemCrumb();
  // P9 79-2 A: a note page reached from Notes reads `Notes / <folder> / <title>`.
  const noteCrumb = useNoteCrumb();
  const crumb = page === "note" && noteCrumb ? noteCrumb : jobName ? `/ ${jobName}` : page === "system" && sysCrumb ? `/ ${sysCrumb}` : fixedCrumb;
  const dark = theme === "dark";
  const linux = platform === "linux";
  const [unloading, setUnloading] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  // The pill shows what is on the GPU now (`loaded_model`), not the configured model. `null` means
  // the worker reports nothing loaded; an older backend omits the field and keeps `model`.
  const loaded = w?.loaded_model ?? null;
  /**
   * 26 Oct 2026: the built-in clean-up model shares the card and is not in the health snapshot, so the pill
   * asks `GET /api/textmodel`. Only Linux has an idle pill (the Mac line always names the configured model),
   * so the branch stays there: a resident clean-up model is never hidden behind "model idle". An offline
   * worker keeps no action — the last snapshot's model is not something the app can release.
   */
  const text = linux && w?.online ? builtinLoaded(builtin) : null;
  const workerLine = linux
    ? (w?.online
        ? (loaded
            ? `${loaded} · ${w.device ?? "cuda"}`
            : text
              ? `${text.label} · clean-up`
              : `model idle · ${w.device ?? "cuda"}`)
        : "no worker")
    : `${loaded ?? w?.model ?? FALLBACK.model} · ${engineOf(w?.runtime ?? FALLBACK.runtime)} · ${w?.dtype ?? FALLBACK.dtype}`;
  // Health describes the default worker; only a model-managing one has the per-model unload route.
  const owner = managedWorker(downloadWorker(workers));
  // Whisper resident wins (it is what a transcription holds); otherwise the clean-up model, if any.
  const resident: Resident | null =
    loaded && owner
      ? { kind: "whisper", workerId: owner.id, model: loaded, label: loaded }
      : text
        ? { kind: "text", model: text.model, label: text.label }
        : null;

  // The result line is a glance, not a log: it goes away by itself.
  useEffect(() => {
    if (!result) return;
    const t = setTimeout(() => setResult(null), 8000);
    return () => clearTimeout(t);
  }, [result]);

  async function unload(r: Resident) {
    setUnloading(true);
    setResult(null);
    try {
      if (r.kind === "whisper") {
        const res = await api.unloadWorkerModel(r.workerId, r.model);
        const freed = res?.freed_mb && res.freed_mb > 0 ? `${fmtGB(res.freed_mb * 1024 ** 2)} GB freed` : null;
        setResult({ ok: true, text: freed ? `Unloaded — ${freed}.` : "Unloaded." });
      } else {
        await api.textModelBuiltinUnload();
        setResult({ ok: true, text: `Unloaded — ${r.label}.` });
      }
      // The pill, the worker rows and the Text model card must agree with the worker at once, and then again
      // while the card settles (pollResidency reads at once and every second for ~20 s, then stops).
      pollResidency();
    } catch (e) {
      setResult({ ok: false, text: `Couldn't unload: ${e instanceof Error ? e.message : String(e)}` });
    } finally {
      setUnloading(false);
    }
  }

  return (
    <header className="top">
      <h1>{title}</h1>
      <span className="crumb">{crumb}</span>
      <span className="sp" />
      <span className="pill model" title={w?.model_path}>
        {workerLine}
      </span>
      {resident && (
        <button
          type="button"
          className="btn sm ghost unl"
          disabled={unloading}
          aria-label={`Unload ${resident.label}`}
          title={`Unload ${resident.label}`}
          onClick={() => void unload(resident)}
        >
          {unloading ? "Unloading…" : "Unload"}
        </button>
      )}
      {result && (
        <span className={`unlres ${result.ok ? "ok" : "bad"}`} role="status" title={result.text}>
          {result.text}
        </span>
      )}
      <NetworkPill />
      <LiveChip />
      <HealthPill />
      <button className="iconbtn" type="button" onClick={onToggleTheme} aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}>
        <Icon name={dark ? "sun" : "moon"} />
      </button>
    </header>
  );
}

export function MobileTabs({ page }: { page: Page }) {
  const ref = useRef<HTMLElement>(null);
  // 78-12T: one row that scrolls sideways; the open tab is brought to the middle of it.
  useEffect(() => {
    const nav = ref.current;
    const a = nav?.querySelector<HTMLElement>("[aria-current=page]");
    if (nav && a && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = a.offsetLeft - (nav.clientWidth - a.offsetWidth) / 2;
  }, [page]);
  return (
    <nav className="mtabs" aria-label="Pages (compact)" ref={ref}>
      {NAV.map((n) => (
        <a key={n.page} href={hrefFor[n.page]} aria-current={n.page === navPage(page) ? "page" : undefined} onClick={scrollTopOnPlainClick}>
          {n.label}
        </a>
      ))}
    </nav>
  );
}

/**
 * A request came back 401: the app has an access password this tab hasn't signed in to. A reload lets the
 * browser run the Basic challenge; the SSE loop stays paused until then (see store.setAuthRequired).
 */
export function AuthBanner() {
  const required = useStore((s) => s.authRequired);
  if (!required) return null;
  return (
    <div className="mbanner auth" role="alert">
      <div className="mt">
        <b>Authentication required — Reload to sign in</b>
        <span>The app has an access password. Your browser will ask for it after the reload.</span>
      </div>
      <div className="mbtns">
        <button type="button" className="btn sm primary" onClick={() => window.location.reload()}>Reload</button>
      </div>
    </div>
  );
}

export function Layout({ page, theme, onToggleTheme, children }: { page: Page; theme: Theme; onToggleTheme: () => void; children: ReactNode }) {
  return (
    <div className="app">
      <Sidebar page={page} />
      <div className="main">
        <TopBar page={page} theme={theme} onToggleTheme={onToggleTheme} />
        <MobileTabs page={page} />
        <GlobalRecordingBar page={page} />
        <div className="appnotes">
          <AuthBanner />
          <RecoveryCard />
          <EndedEarlyNotice />
        </div>
        {children}
      </div>
    </div>
  );
}
