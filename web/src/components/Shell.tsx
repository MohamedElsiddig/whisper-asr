import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { pollResidency, useStore } from "../api/store";
import { API_BASE, FALLBACK } from "../lib/constants";
import { engineOf, fmtGB, shortDevice } from "../lib/format";
import { healthView } from "../lib/health";
import { machineNoun, platformDevice, useHostPlatform } from "../lib/platform";
import { downloadWorker, managedWorker } from "../lib/models";
import { hrefFor, type Page } from "../lib/router";
import type { Theme } from "../lib/theme";
import { builtinLoaded } from "../lib/vram";
import { Icon, type IconName } from "./Icons";
import { EndedEarlyNotice, GlobalRecordingBar, RecoveryCard } from "./RecordingBar";

const NAV: { page: Exclude<Page, "compare" | "cleanup">; label: string; icon: IconName }[] = [
  { page: "transcribe", label: "Transcribe", icon: "mic" },
  { page: "history", label: "History", icon: "hist" },
  // Change 35a (approved): its own page, between History and System.
  { page: "search", label: "Search", icon: "search" },
  { page: "system", label: "System", icon: "srv" },
  { page: "api", label: "API", icon: "code" },
];

export const TITLES: Record<Page, [string, string]> = {
  transcribe: ["Transcribe", "/ new"],
  history: ["History", "/ all jobs"],
  search: ["Search", "/ all transcripts"],
  system: ["System", "/ worker & containers"],
  api: ["API", "/ OpenAI-compatible"],
  compare: ["Compare models", "/ Turbo vs Large-v3"],
  cleanup: ["Clean up", "/ cleaned vs original"],
};

/** `hrefFor.search` takes a query, so the nav asks for the bare page. */
const hrefOf = (page: Exclude<Page, "compare" | "cleanup">) => (page === "search" ? hrefFor.search() : hrefFor[page]);

export function Sidebar({ page }: { page: Page }) {
  const device = useStore((s) => s.health?.worker.device);
  const platform = useHostPlatform();
  return (
    <aside className="side" aria-label="Main">
      <div className="brand">
        <div className="logo" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#fff" strokeWidth="1.6" strokeLinecap="round"><path d="M2 7v2M5 5v6M8 3v10M11 5v6M14 7v2" /></svg>
        </div>
        <div>
          <b>Whisper ASR</b>
          <small>{machineNoun(platform)} · {shortDevice(platformDevice(platform, device))}</small>
        </div>
      </div>
      <nav className="nav" aria-label="Pages">
        {NAV.map((n) => (
          <a key={n.page} href={hrefOf(n.page)} aria-current={n.page === page ? "page" : undefined}>
            <Icon name={n.icon} />
            {n.label}
          </a>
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
  return (
    <span className={`pill ${v.tone}`} role="status" aria-live="polite">
      <span className="dot" aria-hidden="true" />
      {v.label}
      {v.hint && <span className="hint">· {v.hint}</span>}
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
  const [title, crumb] = TITLES[page];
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
      <HealthPill />
      <button className="iconbtn" type="button" onClick={onToggleTheme} aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}>
        <Icon name={dark ? "sun" : "moon"} />
      </button>
    </header>
  );
}

export function MobileTabs({ page }: { page: Page }) {
  return (
    <nav className="mtabs" aria-label="Pages (compact)">
      {NAV.map((n) => (
        <a key={n.page} href={hrefOf(n.page)} aria-current={n.page === page ? "page" : undefined}>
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
