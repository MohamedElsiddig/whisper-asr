/**
 * P8 · S4 (change 42i, approved): the Dictation setup card — one click installs the native Linux
 * dictation app on this machine.
 *
 * The web UI runs inside the app container, so it can never write the host's `~/.local`, the KDE menu
 * or `~/.config/autostart`: every action here is a request to the host helper through /api/dictate.
 * G2-S2 (#55e + #58f, approved 2026-10-29): on macOS the same card drives the Swift menu-bar app through the Mac
 * installer (G2-S1): ⌃⌥ glyphs, Shortcut mode always offered, Permissions, Launch at login, no KDE copy, and the
 * read-only Clean up row (also on Linux once its installer publishes `cleanup`).
 *
 * Card layout follows the approved design: one primary in the header's `.end` (owner's rule: actions
 * top-right, never on the card's bottom edge), app rows in the shared `.kv` shape, and a `.hint`
 * footer as the last element.
 *
 * P8.1 item 6 (#77-3 B, owner-approved 11 Nov): when this machine's Whisper Dictate sends to another server
 * (`app_url` not loopback and not this page's host), the shortcut / permission / login rows collapse into one row —
 * "Sends to <host>" + its reachability chip + Open <host> ↗; Uninstall and the footer stay. Tile: "Sends to <host>".
 */
import { TONE_WORD, isToneAnswer } from "../lib/tones";
import { useChange } from "../api/changes";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import { normaliseState } from "../lib/textmodel";
import { StatusChip } from "./StatusChip";
import { Icon } from "./Icons";
import { hostOf, isRemoteDictate, originOf } from "../lib/remoteServer";
import { DictationHistoryRow } from "./DictationHistoryRow";
import { LivePreviewRow } from "./LivePreviewRow";
import { Switch } from "./Switch";
import { useTileReport, type TileReport } from "./SystemLayout";
import { SkeletonRows, SysError } from "./SysStates";
import type { ChipTone } from "../lib/health";
import {
  chordFromKey,
  isLinuxSingleKey,
  isMacSingleKey,
  linuxChord,
  macChord,
  macChordFromKey,
  macChordRefusal,
  MAC_DEFAULT_CHORDS,
  CHORD_CLASH,
  chordsClash,
  DEFAULT_CHORDS,
  isModifierKey,
  isShortcutConflict,
  languageName,
} from "../lib/dictate";
import type { DictateActionInput, DictateAction, DictateActionStatus, DictateInfo, DictatePermission, DictateStep, TextModelState } from "../api/types";

/** While an installer action runs, the card re-reads the state every 1.5 s (design 42i §8). */
export const DICTATE_POLL_MS = 1500;

/**
 * 26 Oct 2026: the **action's own** file (`GET /api/dictate/actions/{id}`) is read much faster than the card
 * state. A real `dictate_enable` finished in ~1 s, so a 1.5 s state poll showed the stand-in list and then
 * Ready — the owner never saw the steps move ("not showing the steps while it's installing"). This one carries
 * the steps *and* the log tail, written at every step.
 */
export const DICTATE_ACTION_POLL_MS = 400;

/** How long the fast beat lasts: an install is over in seconds, so this is not a busy poll for minutes. */
export const DICTATE_ACTION_FAST_WINDOW_MS = 6000;

/** How many lines of the installer log the card shows while an action runs. */
export const DICTATE_LOG_LINES = 8;

/** A queued action the helper never reports back is given up on after this long (~60 s). */
export const DICTATE_PENDING_TIMEOUT_MS = 60000;

/**
 * The helper republishes dictate.json when an action finishes, but throttled to at most once every 5 s
 * (`publish_dictate`), so a read taken right after Apply still carries the old pair. Re-read this often.
 */
export const DICTATE_SAVED_RETRY_MS = 1500;
/** How many reads a just-saved chord gets (7 × 1.5 s = 10.5 s) — comfortably past the helper's 5 s throttle. */
export const DICTATE_SAVED_MAX_READS = 7;
/**
 * The wall-clock budget for "Saved — refreshing…" (owner, 2026-10-29: it must **always** terminate). The read
 * budget above counts *reads*, which is not the same thing: a request that hangs, a tab the browser throttles
 * or a chain that never re-arms would leave the row promising a refresh for as long as the tab is open. This
 * one is time, and when it runs out the row stops promising and says what it knows (see `SavedChord.stale`).
 */
export const DICTATE_SAVED_GIVE_UP_MS = 10000;

/**
 * An action that removed or turned the app off ends, but the read carrying that terminal action was often taken
 * before the helper republished its state (`publish_dictate` is throttled), so it still says installed/running.
 * The card shows the state the action produced and re-reads until a read agrees — this is how long it keeps asking.
 */
export const DICTATE_STATE_RETRY_MS = 1500;
/** How many reads the post-action state gets (7 × 1.5 s ≈ 10.5 s), then the card admits it could not confirm. */
export const DICTATE_STATE_MAX_READS = 7;

/** One sentence for "the helper isn't running": the note at the top of the card, and a 503 from POST. */
export const HELPER_OFFLINE = "The host helper is offline — run make up to start it.";

/**
 * The recorder's two hints (owner, 2026-10-27: a single F1–F24, Print, Pause or ScrollLock may be a whole
 * shortcut — those keys never type a character). The second is what a refused press says: a bare letter,
 * digit or Space would be typed into whatever the owner is in, so it must carry a modifier.
 */
const REC_HINT =
  "Press a shortcut combination, for example Meta+Alt+D, or a single F1–F24, Print, Pause or ScrollLock. Escape cancels.";
const REC_NEEDS_MODIFIER =
  "That key needs a modifier — try Meta+Alt+D, or use a single F1–F24, Print, Pause or ScrollLock.";
/** The Mac recorder's words (#55e): Apple glyphs, and the app's own darwin refusals are checked before any request. */
const MAC_REC_HINT = "Press a shortcut, for example ⌃⌥D, or a single F1–F20. Escape cancels.";
const MAC_REC_NEEDS_MODIFIER = "That key needs ⌃, ⌥ or ⌘ — try ⌃⌥D, or use a single F1–F20.";
/** G2-S1 (`dictate_open_settings` on Darwin): System Settings → Privacy & Security at the pane that is missing. */
const PRIVACY = "Open Privacy & Security";
/** The one command a missing Swift toolchain needs. Printed for the owner to run — the card never runs it. */
const XCODE_SELECT = "xcode-select --install";

/** The command the shortcut can also be bound to by hand. */
const COMMAND = "whisper-dictate --toggle";

/** Actions that own the whole card while they run (Installing… / Removing… / Turning off…), and Error after. */
const MAJOR = new Set(["enable", "turn_off", "uninstall"]);

/**
 * Not finished yet. The helper accepts the request immediately but may leave it `queued` for about a second
 * before its loop picks it up — 26 Oct 2026, live: the card treated `queued` as terminal, dropped the pending
 * action on the first read and went straight back to the old state, so Installing…/the steps never showed.
 */
const ACTIVE_STATUS = new Set<DictateActionStatus>(["queued", "running"]);

/**
 * The helper's own step lists (host-helper.sh `steps_for` dictate_*) and their labels. Until it reports the
 * action we just queued, the card draws these — so a click shows a live step list at once instead of an empty
 * card or the static "What gets installed" plan.
 */
const PLAN_STEPS: Record<"enable" | "turn_off" | "uninstall", string[]> = {
  enable: ["packages", "app", "menu_entry", "shortcuts", "autostart", "start"],
  turn_off: ["stop", "shortcuts", "autostart"],
  uninstall: ["stop", "app", "menu_entry", "shortcuts", "autostart", "settings"],
};
const PLAN_LABELS: Record<string, string> = {
  packages: "System packages",
  app: "Whisper Dictate app",
  menu_entry: "Application menu entry",
  shortcuts: "Shortcuts",
  autostart: "Autostart",
  start: "Start",
  stop: "Stop",
  settings: "Settings",
};
/** G2-S1's Mac step lists (docs/plans/P8-MAC-PLAN.md → G2 contract), until the helper reports its own. */
const MAC_PLAN_STEPS: Record<"enable" | "turn_off" | "uninstall", string[]> = {
  enable: ["toolchain", "build", "app", "shortcuts", "autostart", "start", "permission"],
  turn_off: ["stop", "shortcuts", "autostart"],
  uninstall: ["stop", "app", "shortcuts", "autostart", "settings"],
};
const MAC_PLAN_LABELS: Record<string, string> = {
  ...PLAN_LABELS,
  toolchain: "Command Line Tools",
  build: "Build",
  autostart: "Launch at login",
  permission: "Permissions",
};
/** All waiting, the first one running — the shape the helper publishes while its first step works. */
const planSteps = (kind: "enable" | "turn_off" | "uninstall", mac = false): DictateStep[] =>
  (mac ? MAC_PLAN_STEPS : PLAN_STEPS)[kind].map((key, i) => ({
    key,
    label: (mac ? MAC_PLAN_LABELS : PLAN_LABELS)[key] ?? key,
    status: i === 0 ? "running" : "pending",
  }));

/**
 * #74-2: a third row, Edit selection (`chords.edit`, optional — an older app does not publish it); #75-2: a fourth,
 * Ask assistant (`chords.assistant`, optional the same way, and hidden while the assistant is off).
 */
type ShortcutKey = "dictate" | "translate" | "edit" | "assistant";
/** The two optional rows: present only when the app publishes them. */
const OPTIONAL_KEYS = ["edit", "assistant"] as const;
type Edit = { key: ShortcutKey; step: "recording" | "apply" | "conflict"; chord: string };
type Pending = { id: string; kind: DictateActionInput["action"] };
/** A chord the helper accepted, shown until a fresh read confirms it (dictate.json is rewritten at finish). */
type SavedChord = {
  chord: string;
  /**
   * The card has stopped waiting for a read to carry it (the read budget or the 10 s wall clock ran out). The
   * chord stays on the row — that is what the owner pressed and what the helper accepted — but the line beside it
   * stops promising a refresh and says the app has not confirmed it.
   */
  stale: boolean;
  /** When it was saved, so the wall clock (not the read count) is what finally ends the wait. */
  at: number;
};
/**
 * Chords the helper accepted, per row. Both rows can be pending at once (apply Dictate, then Translate before
 * the first read catches up), and the other row's chord is what the next Apply has to send.
 */
type Saved = Partial<Record<ShortcutKey, SavedChord>>;
/**
 * The state a finished action produced (uninstall → nothing installed; turn_off → installed but not running;
 * enable → installed and running), held until a read confirms it. Kept separately from `info` so a stale read can
 * never resurrect the Ready rows of an app that has just been removed — nor report Off over a just-enabled app.
 */
type Settle = {
  /** The action whose outcome is held, so its own final step list can stay on screen while it confirms. */
  id: string;
  installed: boolean;
  running: boolean;
  reads: number;
  stale: boolean;
  /**
   * Keep the busy view until a read agrees. `uninstall`/`turn_off` can show their end state at once (nothing is
   * left to claim), but an enable must not drop from Installing… back to Off/Not set up: on 26 Oct 2026 the
   * terminal read landed before the helper republished dictate.json (a ≤5 s throttle) and the card froze there.
   */
  hold: DictateActionInput["action"] | null;
};

/** The helper stores "dictate_enable"; the card compares the plain verb. */
const kindOf = (a: string | null | undefined) => (a ?? "").replace(/^dictate_/, "");

/** The rows whose stored chords collide (any two of the four; `edit` / `assistant` only when there is one). */
function clashingRows(p: Record<ShortcutKey, string | null>): ShortcutKey[] {
  const keys: ShortcutKey[] = ["dictate", "translate", "edit", "assistant"];
  const out = new Set<ShortcutKey>();
  for (let i = 0; i < keys.length; i++)
    for (let j = i + 1; j < keys.length; j++)
      if (p[keys[i]] && p[keys[j]] && chordsClash(p[keys[i]], p[keys[j]])) {
        out.add(keys[i]);
        out.add(keys[j]);
      }
  return keys.filter((k) => out.has(k));
}

/**
 * A chord the API published, or `null`. An empty or blank value is **no chord**: treating it as one would draw
 * an empty pill and hide the row's "Not set" (owner, 2026-10-29 — the row must always say one of the two).
 */
const chordOf = (value: string | null | undefined): string | null =>
  typeof value === "string" && value.trim() ? value : null;

function actionError(e: unknown): string {
  if (e instanceof ApiError && e.status === 409) return "Another action is already running on this machine.";
  if (e instanceof ApiError && e.status === 503) return HELPER_OFFLINE;
  return e instanceof Error ? e.message : String(e);
}

const stepTone = (s: DictateStep["status"]) =>
  s === "done" ? "ok" : s === "running" ? "now" : s === "failed" ? "bad" : "off";

/**
 * The word beside a step: what happened, in the card's own terms (never colour alone). Removing says
 * "removing…"/"removed" — the same step keys mean the opposite operation.
 */
function stepValue(
  s: DictateStep,
  chords: string,
  ctx: { uninstall: boolean; removeSettings: boolean; turnOff?: boolean },
): string {
  if (s.status === "failed") return "failed";
  if (s.status !== "done" && s.status !== "running") return "";
  const now = s.status === "running";
  if (ctx.turnOff) {
    if (s.key === "stop") return now ? "stopping…" : "stopped";
    if (s.key === "shortcuts") return now ? "clearing…" : "cleared";
    if (s.key === "autostart") return now ? "removing…" : "removed";
  }
  if (ctx.uninstall) {
    if (s.key === "stop") return now ? "stopping…" : "stopped";
    if (s.key === "settings") return now ? "removing…" : ctx.removeSettings ? "removed" : "kept";
    return now ? "removing…" : "removed";
  }
  if (s.key === "start") return now ? "starting…" : "running";
  if (s.key === "stop") return now ? "stopping…" : "stopped";
  if (s.key === "shortcuts") return now ? "registering…" : chords;
  if (s.key === "open") return now ? "opening…" : "opened";
  if (s.key === "packages") return now ? "installing…" : "ready";
  if (s.key === "toolchain") return now ? "checking…" : "ready";
  if (s.key === "build") return now ? "building…" : "built";
  if (s.key === "permission") return now ? "asking…" : "asked";
  if (s.key === "app") return now ? "copying…" : "installed";
  if (s.key === "menu_entry" || s.key === "autostart") return now ? "writing…" : "installed";
  return "";
}

const stepWord = (s: DictateStep["status"]) =>
  s === "done" ? "done" : s === "running" ? "in progress" : s === "failed" ? "failed" : "waiting";

/** The last `n` lines of the installer's log, so a long step visibly moves (and the tail fits the card). */
export function tailLines(text: string | null | undefined, n = DICTATE_LOG_LINES): string {
  if (!text) return "";
  const lines = text.split("\n").map((l) => l.trimEnd()).filter((l) => l.length > 0);
  return lines.slice(-n).join("\n");
}

/** Paths in a host error read as code, the way the design draws them; everything else stays text. */
function withPaths(text: string) {
  return text.split(/(~\/[^\s—]+)/g).map((part, i) =>
    part.startsWith("~/") ? <code key={i}>{part}</code> : <span key={i}>{part}</span>,
  );
}

const Tick = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i13">
    <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const Warn = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i13">
    <path d="M12 4.8 20.5 20h-17L12 4.8Z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
    <path d="M12 10.2v3.9" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
    <circle cx="12" cy="16.9" r="1.1" fill="currentColor" />
  </svg>
);
const Circle = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i12">
    <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" strokeWidth="2" />
  </svg>
);
const Mic = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 3.4a2.8 2.8 0 0 0-2.8 2.8v5.2a2.8 2.8 0 0 0 5.6 0V6.2A2.8 2.8 0 0 0 12 3.4Z" fill="none" stroke="currentColor" strokeWidth="1.9" />
    <path d="M5.8 11.2a6.2 6.2 0 0 0 12.4 0M12 17.6v2.8M8.8 20.4h6.4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />
  </svg>
);

const Dash = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="i13">
    <path d="M6 12h12" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
  </svg>
);
const Spark = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true" className="p58ci">
    <path
      d="M10 3.5l1.7 4.6 4.6 1.7-4.6 1.7L10 16.1l-1.7-4.6L3.7 9.8l4.6-1.7L10 3.5ZM17.5 13.5l.9 2.3 2.3.9-2.3.9-.9 2.3-.9-2.3-2.3-.9 2.3-.9.9-2.3Z"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinejoin="round"
    />
  </svg>
);

const STYLE_WORD: Record<string, string> = { light: "Light", standard: "Standard", formal: "Formal", casual: "Casual", plain: "Plain", auto: "Per app" };
const WORDING = "#/system?tab=text";
/** #73-3: the Clean up row's link when the app's Style is Per app. */
export const TONE_PER_APP = "#/system?tab=text&sec=tone-per-app";

/** #73-3: what the Clean up row says about the rules (read from `GET /api/dictation/tones` only for Per app). */
export interface ToneFacts {
  rules: number;
  /** The default tone's word (`Light`). */
  others: string;
}

/**
 * #58f: the Clean up row's words. Read-only — dictate.conf's CLEANUP/CLEANUP_STYLE/CLEANUP_TIMEOUT_SEC plus the
 * app's text model. Off is the default; a cloud source is never used for dictation (D3); no model means the take is
 * pasted as spoken until one is set.
 */
export function cleanupDd(c: NonNullable<DictateInfo["cleanup"]>, tm: TextModelState | null, tones: ToneFacts | null = null) {
  if (c.mode === "off")
    return (
      <>
        <span className="pill neutral">Off</span>
        <span className="sub">pasted as spoken · change it in Whisper Dictate → Settings → Clean up</span>
      </>
    );
  if (tm?.source === "cloud")
    return (
      <>
        <span className="pill warn">Cloud not used</span>
        <span className="sub">dictation needs a local text model</span>
        <a className="link" href={WORDING}>Open Text model</a>
      </>
    );
  const model = tm ? (tm.source === "builtin" ? (tm.ready ? "the built-in model" : "") : tm.model) : null;
  if (tm && !model)
    return (
      <>
        <span className="pill warn">No text model</span>
        <span className="sub">pasted as spoken until one is set</span>
        <a className="link" href={WORDING}>Set up in Text model</a>
      </>
    );
  const style = STYLE_WORD[c.style] ?? "Light";
  const label = c.mode === "translate-only" ? `Only the translate key · ${style}` : `On · ${style}`;
  // #73-3 (owner, 10 Nov): Per app names the rules and links Tone per app instead of Wording
  const perApp = c.style === "auto";
  const rules = perApp && tones ? [tones.rules ? `${tones.rules} rule${tones.rules === 1 ? "" : "s"}` : "no rules", `others ${tones.others}`] : [];
  return (
    <>
      <span className="pill ok"><Spark />{label}</span>
      <span className="sub">{[model, ...rules, `as spoken after ${c.timeout_sec} s`].filter(Boolean).join(" · ")}</span>
      {perApp ? <a className="link p58cl" href={TONE_PER_APP}>Tone per app</a> : <a className="link p58cl" href={WORDING}>Text model</a>}
    </>
  );
}

/** The fields the card reads without a guard: anything else is treated as a failed read (never a crash). */
function isDictateInfo(r: unknown): r is DictateInfo {
  if (!r || typeof r !== "object" || Array.isArray(r)) return false;
  const o = r as Record<string, unknown>;
  const obj = (v: unknown) => !!v && typeof v === "object" && !Array.isArray(v);
  return obj(o.helper) && obj(o.shortcuts);
}

/** #71: the Dictation tile mirrors the card header word plus "Dictate <first shortcut>". Renders nothing. */
function DictTile({ report }: { report: TileReport }) {
  useTileReport("dictation", report);
  return null;
}

export function DictationCard() {
  const platform = useStore((s) => s.host?.platform);
  // `linux` below means "this card is drawn here": Linux, and since G2-S2 the Mac. `mac` picks the Mac variant.
  const mac = platform === "darwin";
  const linux = platform === "linux" || mac;

  const [info, setInfo] = useState<DictateInfo | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [autoDraft, setAutoDraft] = useState<boolean | null>(null);
  /** The Shortcut mode just picked (Mac), shown until the action that applies it ends. */
  const [modeDraft, setModeDraft] = useState<"hold" | "toggle" | null>(null);
  /** #58f: the app's text model, for the read-only Clean up row (one `GET /api/textmodel`, no model call). */
  const [textModel, setTextModel] = useState<TextModelState | null>(null);
  const [err, setErr] = useState("");
  const [reveal, setReveal] = useState(false);
  const [rmOpen, setRmOpen] = useState(false);
  const [rmSettings, setRmSettings] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  /** Why the last Apply failed, kept beside the row so the chord the owner pressed is still there to retry. */
  const [editErr, setEditErr] = useState("");
  /**
   * Rows holding a chord the other row already has (owner decision 2026-10-27 A). Shown where the pair the card
   * is about to send clashes, e.g. `Enable dictation` repairing a stored pair that shares one chord: no request
   * is sent, and the sentence sits on the row(s) that would collide.
   */
  const [clashRows, setClashRows] = useState<ShortcutKey[]>([]);
  /** Why the last press in the recorder was not a chord (a bare letter needs a modifier) — cleared on a good one. */
  const [recHint, setRecHint] = useState("");
  const [saved, setSaved] = useState<Saved>({});
  const [settle, setSettle] = useState<Settle | null>(null);
  /** The action kind whose POST is in flight: the card switches to Installing…/Removing… on the click itself. */
  const [starting, setStarting] = useState<DictateActionInput["action"] | null>(null);
  /**
   * The action's **own** file (`GET /api/dictate/actions/{id}`): the fresh per-step status and the log tail. The
   * card state read (`/api/dictate`) is the slower one and carries no log, so both are read while an action runs.
   */
  const [detail, setDetail] = useState<DictateAction | null>(null);

  const trigger = useRef<HTMLButtonElement>(null); // the primary (Enable dictation)
  const rmBtn = useRef<HTMLButtonElement>(null);
  const chgBtns = useRef<Record<string, HTMLButtonElement | null>>({});
  const flashTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  /** The helper has reported our action id at least once (a slow install may then run past the window). */
  const seenRef = useRef(false);
  /** Focus the primary once it exists — after a removal the Enable button is only rendered a render later. */
  const wantFocus = useRef(false);
  /** Extra reads already spent waiting for the helper to publish a just-saved chord. */
  const savedReads = useRef(0);
  /** Bumped by every saved-chord retry, so the chain re-arms even when a read fails and `info` never changes. */
  const [savedTick, setSavedTick] = useState(0);

  const load = useCallback(async () => {
    try {
      const r: unknown = await api.dictate();
      // A proxy page or an older app can answer 200 with something else: say so instead of crashing on `info.helper`.
      if (!isDictateInfo(r)) throw new Error("the host helper sent an answer this page can't read");
      setInfo(r);
      setLoadErr("");
    } catch (e) {
      setLoadErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (!linux) return;
    void load();
  }, [linux, load]);

  // #58f: the Clean up row names the app's text model — read it once, only when the row has something to say.
  const cleanupOn = !!info?.cleanup && info.cleanup.mode !== "off";
  const [tmTick, setTmTick] = useState(0);
  useEffect(() => {
    if (!cleanupOn) return;
    let live = true;
    api
      .textModel()
      .then((raw) => live && setTextModel(normaliseState(raw)))
      .catch(() => live && setTextModel(null));
    return () => {
      live = false;
    };
  }, [cleanupOn, tmTick]);
  // #69: a dictation action or a new dictate.json (another tab, the tray app, the terminal) and a text model change
  // show without a reload.
  useChange("dictate", load, { enabled: linux });
  useChange("textmodel", () => setTmTick((n) => n + 1), { enabled: cleanupOn });
  // #73-3: Per app reads the rule count and the default tone (and follows a save elsewhere: the `settings` topic)
  const perApp = cleanupOn && info?.cleanup?.style === "auto";
  const [toneFacts, setToneFacts] = useState<ToneFacts | null>(null);
  const [toneTick, setToneTick] = useState(0);
  useEffect(() => {
    if (!perApp) return;
    let live = true;
    api
      .tones()
      .then((r) => live && setToneFacts(isToneAnswer(r) ? { rules: r.settings.rules.length, others: TONE_WORD[r.settings.default] ?? "Light" } : null))
      .catch(() => live && setToneFacts(null));
    return () => {
      live = false;
    };
  }, [perApp, toneTick]);
  useChange("settings", () => setToneTick((n) => n + 1), { enabled: perApp });

  const action = info?.action ?? null;
  // A click flips the card before the request is answered: `starting` is the kind being queued, `pending` the
  // one the helper accepted, and the running action is a run this card did not start (another tab). Our own
  // request is busy from the click (see `pending`), so a queued action we did not start is not polled here —
  // a helper that never picks it up must not keep this card asking for ever.
  const runningKind = starting
    ?? pending?.kind
    ?? (action?.status === "running" ? (kindOf(action.action) as DictateActionInput["action"]) : null);
  // While an enable's outcome is unconfirmed the card keeps drawing the busy view (see `Settle.hold`); the poll
  // below is driven by `runningKind` so it never becomes a second, faster read of the same state.
  const busyKind = runningKind ?? settle?.hold ?? null;
  const busy = busyKind != null;

  // Poll while anything is installing/removing; stop as soon as the action is terminal or the card goes.
  // Once the request is answered, read at once so the helper's own steps replace the local stand-in list; then
  // keep polling, so the steps and counts advance without a refresh.
  useEffect(() => {
    if (!linux || !runningKind) return;
    if (pending) void load();
    const t = setInterval(() => void load(), DICTATE_POLL_MS);
    return () => clearInterval(t);
  }, [linux, runningKind, pending, load]);

  /**
   * The action we are watching: ours once the POST named it, or a run another tab started. Its own file is read
   * on a faster beat than the card state — a real install finishes in about a second, so the 1.5 s state poll
   * alone jumped from the stand-in list straight to Ready.
   */
  const watchingId = pending?.id ?? (action?.status === "running" ? action.id : null);
  useEffect(() => {
    if (!linux || !watchingId) return;
    let live = true;
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = async () => {
      try {
        const d = await api.dictateActionStatus(watchingId);
        // Never let a late answer for another action overwrite this one's steps.
        if (live && d && d.id === watchingId) setDetail(d);
      } catch {
        /* the state read is still the card's source: a missing per-action file is not an error on screen */
      }
      if (!live) return;
      // Fast while a run is starting (that is where the steps move); the slow beat after, so a long step is
      // still followed without asking four times a second for a minute.
      const delay = Date.now() - started < DICTATE_ACTION_FAST_WINDOW_MS ? DICTATE_ACTION_POLL_MS : DICTATE_POLL_MS;
      timer = setTimeout(() => void read(), delay);
    };
    void read();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [linux, watchingId]);

  const flash = useCallback((text: string) => {
    setNotice(text);
    clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setNotice(null), 6000);
  }, []);
  useEffect(
    () => () => {
      clearTimeout(flashTimer.current);
      clearTimeout(copyTimer.current);
    },
    [],
  );

  // The helper naming our action id means it accepted it; a run (or a terminal answer) may then outlive the
  // give-up window. A request still sitting in the queue is not proof the helper is working, so a helper that
  // accepts and then never starts it still gets the honest 60 s timeout.
  useEffect(() => {
    if (pending && info?.action?.id === pending.id && info.action.status !== "queued") seenRef.current = true;
  }, [info, pending]);

  // An action that never shows up must not keep the card busy (and polling every 1.5 s) for ever.
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => {
      if (seenRef.current) return;
      setPending(null);
      setErr("The action didn't report back after 60 seconds. Reload to see what happened.");
    }, DICTATE_PENDING_TIMEOUT_MS);
    return () => clearTimeout(t);
  }, [pending]);

  // Move focus once the target exists, not in the same tick the view is replaced (it would land on <body>).
  useEffect(() => {
    if (!wantFocus.current || !trigger.current) return;
    wantFocus.current = false;
    trigger.current.focus();
  });

  // A pending action that has ended: settle the row editor, the autostart draft and the "Removed" line.
  useEffect(() => {
    const a = info?.action;
    // `queued` is not a terminal status: dropping the pending action there is what froze the card on 26 Oct.
    if (!pending || !a || a.id !== pending.id || ACTIVE_STATUS.has(a.status)) return;
    const kind = pending.kind;
    const chord = edit && edit.step !== "recording" ? edit.chord : null;
    // The action has ended, so the poll that carried this read is already stopping: ask for the host's own state
    // now instead of trusting dictate.json, which the helper republishes on its own 5 s throttle.
    void load();
    if (a.status === "failed") {
      if (kind === "set_shortcuts" && edit && chord) {
        // Keep the chord the owner pressed on the row: a clash is retried, anything else can be cancelled.
        const clash = isShortcutConflict(a.error);
        setEdit({ key: edit.key, step: clash ? "conflict" : "apply", chord });
        setEditErr(clash ? "" : a.error ?? "The action didn't finish.");
      } else {
        setEdit(null);
        setEditErr("");
        if (!MAJOR.has(kindOf(a.action))) setErr(a.error ?? "The action didn't finish.");
      }
    } else {
      if (kind === "set_shortcuts" && edit && chord) {
        // Show what was saved — the read taken before the action ran still carries the old pair. The other
        // row's saved chord is kept: applying it next must not fall back to the stale `info` pair.
        savedReads.current = 0;
        setSaved((cur) => ({ ...cur, [edit.key]: { chord, stale: false, at: Date.now() } }));
        setEditErr("");
      }
      setEdit(null);
    }
    if (kind === "set_autostart") setAutoDraft(null);
    if (kind === "set_shortcuts") setModeDraft(null);
    // The host has removed the app — but this read was taken before it republished that, so it may still say
    // "installed". Claim the new state at once (Removing… must never fall back to Ready/Turn off) and confirm it.
    if (a.status === "done" && kind === "uninstall") {
      setSettle({ id: a.id, installed: false, running: false, reads: 0, stale: false, hold: null });
      flash("Removed");
      wantFocus.current = true; // the Remove row is gone: the Enable button is focused once it renders
    }
    if (a.status === "done" && kind === "turn_off") {
      setSettle({ id: a.id, installed: !!info?.installed, running: false, reads: 0, stale: false, hold: null });
    }
    if (a.status === "done" && kind === "enable") {
      // 26 Oct 2026 (owner, live): a real enable finished in about a second, the read carrying the finished action
      // still said "not installed / not running" (the helper publishes dictate.json on a ≤5 s throttle), and with
      // nothing left to poll the card showed Off + Enable dictation until a page reload. Hold Installing… with the
      // action's own final steps, claim the outcome, and re-read until the host's state agrees.
      setSettle({ id: a.id, installed: true, running: true, reads: 0, stale: false, hold: "enable" });
    }
    setPending(null);
  }, [info, pending, edit, flash, load]);

  // Hold the state the action produced until a read agrees, then hand the card back to the host's own truth.
  // Driven by `settle` itself (each retry replaces it), so a read that rejects still re-arms the chain.
  useEffect(() => {
    if (!settle) return;
    const now = { installed: !!info?.installed, running: !!info?.running };
    if (now.installed === settle.installed && now.running === settle.running) {
      setSettle(null);
      return;
    }
    if (settle.reads >= DICTATE_STATE_MAX_READS) {
      // Give up honestly: stop holding the busy view (or the card would sit on Installing… for ever) and say the
      // reads never agreed, instead of silently claiming the outcome.
      if (!settle.stale) setSettle({ ...settle, stale: true, hold: null });
      return;
    }
    const t = setTimeout(() => {
      setSettle((cur) => (cur ? { ...cur, reads: cur.reads + 1 } : cur));
      void load();
    }, DICTATE_STATE_RETRY_MS);
    return () => clearTimeout(t);
  }, [settle, info, load]);

  // Until a fresh read carries a saved chord, keep the pressed one on its row and ask again (a few times).
  // The retry is driven by its own tick, not only by `info`: a read that rejects leaves `info` untouched, and
  // an identity-driven chain would then freeze the row on "refreshing…" with no way to change it.
  useEffect(() => {
    const keys = Object.keys(saved) as ShortcutKey[];
    if (!keys.length) return;
    const open = keys.filter((k) => info?.shortcuts[k] !== saved[k]!.chord);
    if (open.length < keys.length) {
      // A fresh read carries them: drop the confirmed rows and leave the rest waiting.
      setSaved((cur) => {
        const next = { ...cur };
        keys.forEach((k) => { if (!open.includes(k)) delete next[k]; });
        return next;
      });
      return;
    }
    // Every waiting row has already said its piece (budget or wall clock): stop asking. The chain must end.
    if (!open.some((k) => !saved[k]!.stale)) return;
    if (savedReads.current >= DICTATE_SAVED_MAX_READS) {
      setSaved((cur) => {
        const next = { ...cur };
        keys.forEach((k) => { if (cur[k] && !cur[k]!.stale) next[k] = { ...cur[k]!, stale: true }; });
        return next;
      });
      return;
    }
    const t = setTimeout(() => {
      savedReads.current += 1;
      setSavedTick((n) => n + 1);
      void load();
    }, DICTATE_SAVED_RETRY_MS);
    return () => clearTimeout(t);
  }, [saved, info, savedTick, load]);

  /**
   * The wall-clock half of the same promise (owner, 2026-10-29): ten seconds after a save, a row that still has
   * not been confirmed stops saying "refreshing…", whatever the reads are doing — a request that never answers
   * would otherwise keep the row asking for ever. It ends exactly the way the read budget does: the chord the
   * owner picked stays on the row, `Change` comes back, and the line says the app has not confirmed it.
   */
  useEffect(() => {
    const waiting = (Object.keys(saved) as ShortcutKey[]).filter((k) => !saved[k]!.stale);
    if (!waiting.length) return;
    const due = Math.min(...waiting.map((k) => saved[k]!.at + DICTATE_SAVED_GIVE_UP_MS));
    const t = setTimeout(() => {
      const now = Date.now();
      setSaved((cur) => {
        const next = { ...cur };
        let changed = false;
        for (const k of Object.keys(cur) as ShortcutKey[]) {
          const row = cur[k];
          if (row && !row.stale && row.at + DICTATE_SAVED_GIVE_UP_MS <= now) {
            next[k] = { ...row, stale: true };
            changed = true;
          }
        }
        return changed ? next : cur;
      });
    }, Math.max(0, due - Date.now()));
    return () => clearTimeout(t);
  }, [saved]);

  /**
   * POST one action. `keepRow` is for a shortcut Apply: the typed chord and the Apply/Cancel row stay put so
   * the owner can retry or cancel, with the reason shown beside the row rather than the edit vanishing.
   */
  const post = useCallback(async (body: DictateActionInput, keepRow = false): Promise<boolean> => {
    setErr("");
    setEditErr("");
    setClashRows([]);
    // A new action decides the host's state from here on; a pending confirmation must not mask it.
    setSettle(null);
    setDetail(null); // the previous action's steps/log must never show under this one
    seenRef.current = false;
    // Installing…/Removing… starts at the click: the request can take a moment, and the card must not look idle.
    if (MAJOR.has(body.action)) setStarting(body.action);
    try {
      const { id } = await api.dictateAction(body);
      setPending({ id, kind: body.action });
      return true;
    } catch (e) {
      setPending(null);
      const message = actionError(e);
      if (keepRow) setEditErr(message);
      else {
        setEdit(null);
        setErr(message);
      }
      return false;
    } finally {
      // the queued action (or the failure above) owns the card from here on
      setStarting(null);
    }
  }, []);

  if (!linux) return null;

  if (!info) {
    return (
      <section className="card dict" id="dict-card" aria-labelledby="h-dict">
        <DictTile report={loadErr ? { tone: "bad", word: "Couldn't load" } : { loading: true }} />
        <div className="ch"><h2 id="h-dict">Dictation</h2></div>
        {/* #71-11: the one error strip / skeleton pattern. */}
        {loadErr ? (
          <SysError onRetry={() => void load()}>Couldn't read the dictation state: {loadErr}</SysError>
        ) : (
          <SkeletonRows rows={3} label="Checking dictation…" />
        )}
      </section>
    );
  }

  const installed = !!info.installed;
  const runningApp = !!info.running;
  // Until a read confirms what the last action did, the card speaks for the action, not for the stale read:
  // that is what keeps Ready/Turn off from reappearing over an app that has just been removed.
  const shownInstalled = settle ? settle.installed : installed;
  const shownRunning = settle ? settle.running : runningApp;
  const actionKind = kindOf(action?.action);
  const majorFail = action?.status === "failed" && MAJOR.has(actionKind);
  const offline = !info.helper.online;
  const autostart = autoDraft ?? info.autostart;
  const target = languageName(info.translate_target);
  const site = info.app_url ? info.app_url.replace(/^https?:\/\//, "") : null;
  // #77-3: this machine's app says it sends to another server (`remote` in dictate.json) — its settings, history and
  // preview live there. The host shown still comes from app_url.
  const remote = isRemoteDictate(info);
  const remoteHost = remote ? hostOf(info.app_url) : null;
  const remoteOrigin = remote ? originOf(info.app_url) : null;
  const unreachable = remote && info.remote?.reachable === false;
  /**
   * Two views of the same pair, and they are not the same value:
   * `shortcuts` is **the shortcut in force** (a chord, or a Linux single key such as `RightCtrl` — as on the Mac)
   * and is what the rows display; `chords` is the **stored chord** and is what the editor sends, because the API
   * refuses a single key as a chord (422). `chords` is additive: an older helper and the Mac omit it, so it then
   * means exactly `shortcuts`.
   */
  const storedPairs = {
    dictate: chordOf(info.shortcuts.dictate),
    translate: chordOf(info.shortcuts.translate),
    edit: chordOf(info.shortcuts.edit),
    assistant: chordOf(info.shortcuts.assistant),
  };
  /**
   * W2: fall back on the **field's presence**, never on nullish-ness. The contract is "absent `chords` ⇒
   * `chords == shortcuts`" *and* "a null raw chord stays null" — `??` would turn a published `chords: {dictate:
   * null}` back into the single key in force (`"RightCtrl"`) and post it as a chord (422), the exact regression
   * `chords` exists to prevent.
   */
  // #74/#75: `edit` and `assistant` are newer than `chords` — a helper that publishes `chords` without one still has
  // it in `shortcuts`.
  const rawChord = (k: ShortcutKey) =>
    chordOf(info.chords && (!(OPTIONAL_KEYS as readonly string[]).includes(k) || k in info.chords) ? info.chords[k] : info.shortcuts[k]);
  const rawPairs = { dictate: rawChord("dictate"), translate: rawChord("translate"), edit: rawChord("edit"), assistant: rawChord("assistant") };
  /**
   * #74-2: the app has the Edit selection shortcut — it publishes `shortcuts.edit` (a chord, or null = Not set).
   * An older app/helper omits the key: no third row (its Change would post a shortcut the app can't run).
   */
  const hasEdit = "edit" in info.shortcuts || (!!info.chords && "edit" in info.chords);
  /**
   * #75-2: the app has the Ask assistant shortcut (it publishes `shortcuts.assistant`) and the assistant is on
   * (`assistant.enabled`, absent = on). Off hides the row; its stored chord is still sent back so a save keeps it.
   */
  const hasAssistantKey = "assistant" in info.shortcuts || (!!info.chords && "assistant" in info.chords);
  const hasAssistant = hasAssistantKey && info.assistant?.enabled !== false;
  const defaults = mac ? MAC_DEFAULT_CHORDS : DEFAULT_CHORDS;
  /** How a stored value reads on this machine: Apple glyphs on the Mac (`⌃⌥D`), a single key's label on Linux (`Right Ctrl`), else the stored chord. */
  const show = (c: string) => (mac ? macChord(c) : linuxChord(c));
  const chords = (storedPairs.dictate && storedPairs.translate
    ? `${show(storedPairs.dictate)} · ${show(storedPairs.translate)}`
    : `${show(defaults.dictate)} · ${show(defaults.translate)}`) + (storedPairs.edit ? ` · ${show(storedPairs.edit)}` : "")
    + (hasAssistant && storedPairs.assistant ? ` · ${show(storedPairs.assistant)}` : "");

  const view: "installing" | "removing" | "stopping" | "error" | "notset" | "off" | "ready" =
    busyKind === "enable" ? "installing"
      : busyKind === "uninstall" ? "removing"
        // 26 Oct 2026: Turn off owns the card too. Before this it changed nothing on screen for its ~1 s run and
        // the owner could not tell whether the click had been accepted.
        : busyKind === "turn_off" ? "stopping"
          : !busy && majorFail ? "error"
            : !shownInstalled ? "notset"
              : !shownRunning ? "off"
                : "ready";

  // The steps of the action we are watching: its own file first (freshest, and it comes with the log tail), then
  // the card state, then the local plan — never an empty list and never the previous action's steps. While an
  // enable is being confirmed (`settle.hold`) the terminal action's own list is the one to keep on screen.
  const held = settle?.hold && action && action.id === settle.id ? action : null;
  const stateSteps = action && action.steps.length
    && (pending ? action.id === pending.id : action.status === "running" || action.id === settle?.id)
    ? action.steps
    : null;
  const planKind = busyKind === "uninstall" ? "uninstall" : busyKind === "turn_off" ? "turn_off" : "enable";
  const busySteps = held && stateSteps ? stateSteps : detail?.steps.length ? detail.steps : stateSteps;
  const shownSteps = (busy ? busySteps : null) ?? planSteps(planKind, mac);
  /** The installer's last lines, only while an action runs (the tail is the "it is actually doing something"). */
  const busyTail = busy ? detail?.log_tail : null;

  const locked = offline || busy;
  // A pre-fix install kept the dictate chord on the visible menu entry, so the API reports null while the chord
  // is still bound (the translate entry is still there, so it reads non-null). Editing either row would then
  // post a default over it; Enable re-registers the existing pair (the installer reads the visible entry), so it
  // is the migration action. Both chords null is Turn off, not an upgrade: the rows stay editable as before.
  // A Linux single key in force is not that case either: `shortcuts` names it, the row shows it, and there is no
  // hidden chord to upgrade — the pointer row already says where to change it.
  const singleKeyInForce = !mac && isLinuxSingleKey(storedPairs.dictate);
  const upgrade = installed && !rawPairs.dictate && !!rawPairs.translate && !singleKeyInForce;
  const chordsLocked = locked || upgrade;
  // The host helper reports whether KDE's shortcut editor exists; without it the link would be a dead
  // end, so it is disabled and says why instead of sending open_settings.
  const kdeOff = info.kde_settings === false;

  const enable = async () => {
    const body: DictateActionInput = { action: "enable" };
    // A repair keeps the chords the owner already recorded; a fresh install uses the backend defaults. The stored
    // chords (`rawPairs`), not the shortcuts in force: the API refuses a single key as a chord (422).
    if (rawPairs.dictate && rawPairs.translate) {
      // Decision A: a stored pair that shares one chord is refused here, before the request — the backend 422s it
      // and KDE would leave one of the two keys dead. Nothing to apply: say it on the rows that collide.
      const clashing = clashingRows(rawPairs);
      if (clashing.length) {
        setErr("");
        setEditErr("");
        setClashRows(clashing);
        return;
      }
      body.shortcuts = {
        dictate: rawPairs.dictate,
        translate: rawPairs.translate,
        ...(rawPairs.edit ? { edit: rawPairs.edit } : {}),
        ...(rawPairs.assistant ? { assistant: rawPairs.assistant } : {}),
      };
    }
    await post(body);
  };

  const openRm = () => {
    setRmSettings(false); // the default is "keep my settings" (42i-f)
    setRmOpen(true);
  };

  const retry = async () => {
    if (actionKind === "uninstall") {
      openRm();
      return;
    }
    if (actionKind === "turn_off") await post({ action: "turn_off" });
    else await enable();
  };

  const cancel = () => {
    setRmOpen(false);
    rmBtn.current?.focus();
  };

  const remove = async () => {
    // `remove_settings` is only sent when the owner ticked it (default: keep the config — 42i-f).
    await post(rmSettings ? { action: "uninstall", remove_settings: true } : { action: "uninstall" });
    setRmOpen(false);
  };

  const startRec = (key: ShortcutKey) => {
    setErr("");
    setEditErr("");
    setRecHint("");
    setClashRows([]);
    // `saved` is deliberately kept: the other row's unconfirmed chord is what the next Apply must send.
    setEdit({ key, step: "recording", chord: "" });
  };

  const cancelRec = () => {
    const key = edit?.key;
    setEdit(null);
    setEditErr("");
    setRecHint("");
    setClashRows([]);
    if (key) chgBtns.current[key]?.focus();
  };

  const applyRec = async () => {
    if (!edit || edit.step !== "apply") return;
    // A chord the helper just accepted is not in `info` yet (dictate.json is republished at finish, throttled to
    // 5 s): sending the stale one here would silently revert the chord that was just applied on the other row.
    // A default is only safe when there is nothing to migrate (Turn off cleared both, or a first-time record);
    // during the upgrade it would overwrite the chord still bound to the visible menu entry.
    const chordFor = (k: "dictate" | "translate") =>
      edit.key === k ? edit.chord : saved[k]?.chord ?? rawPairs[k] ?? (upgrade ? null : defaults[k]);
    const dictate = chordFor("dictate");
    const translate = chordFor("translate");
    if (!dictate || !translate) {
      setEditErr("Enable dictation first — it registers both shortcuts and keeps your chords.");
      return;
    }
    // #74/#75: Edit selection and Ask assistant are optional — sent when it is the row being changed or the card
    // knows its chord.
    const optChord = (k: "edit" | "assistant") => (edit.key === k ? edit.chord : saved[k]?.chord ?? rawPairs[k]);
    const editChord = optChord("edit");
    const askChord = optChord("assistant");
    const order = ["dictate", "translate", "edit", "assistant"] as const;
    const others = ([dictate, translate, editChord, askChord] as (string | null)[]).filter((c, i) => c && order[i] !== edit.key);
    // Decision A (2026-10-27): no two rows may hold one chord (four since #75). Not even a request goes out — KDE
    // would keep one grab and silently drop the other. The draft stays on the row (Apply/Cancel), with the sentence.
    if (others.some((c) => chordsClash(edit.chord, c))) {
      setEditErr(CHORD_CLASH);
      return;
    }
    await post(
      { action: "set_shortcuts", shortcuts: { dictate, translate, ...(editChord ? { edit: editChord } : {}), ...(askChord ? { assistant: askChord } : {}) } },
      true,
    );
  };

  const onRecKey = (ev: React.KeyboardEvent) => {
    if (!edit) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      cancelRec();
      return;
    }
    if (ev.key === "Tab") return; // keyboard navigation still works
    if (isModifierKey(ev.key)) {
      ev.preventDefault(); // a modifier on its own is not a chord
      return;
    }
    // W2: on a Mac the final key comes from the physical key (`code`) — Option rewrites `key` (⌥D is "∂")
    const chord = mac ? macChordFromKey(ev) : chordFromKey(ev);
    if (!chord) {
      // Not a chord: a bare letter/digit/Space would be typed, so say why instead of swallowing the press.
      setRecHint(mac ? MAC_REC_NEEDS_MODIFIER : REC_NEEDS_MODIFIER);
      return;
    }
    // G2-S2: the Mac app refuses ⌥/⌥⇧-only, ⇧-only and ⌘/⌘⇧ chords as global hot keys — say so here, stay recording.
    const refusal = mac ? macChordRefusal(chord) : null;
    if (refusal) {
      ev.preventDefault();
      ev.stopPropagation();
      setRecHint(refusal);
      return;
    }
    ev.preventDefault();
    ev.stopPropagation();
    setRecHint("");
    setEdit({ key: edit.key, step: "apply", chord });
  };

  const toggleAuto = async (next: boolean) => {
    setAutoDraft(next);
    if (!(await post({ action: "set_autostart", autostart: next }))) setAutoDraft(null);
  };

  const copyCommand = async (command = COMMAND) => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setErr(`Couldn't copy the command — type it by hand: ${command}`);
    }
  };

  const pickMode = async (next: "hold" | "toggle") => {
    setModeDraft(next);
    if (!(await post({ action: "set_shortcuts", mode: next }))) setModeDraft(null);
  };

  const steps = (list: DictateStep[], uninstall = false, turnOff = false) => (
    <ol className="dsteps" aria-live="polite">
      {list.map((s) => {
        const value = stepValue(s, chords, { uninstall, removeSettings: rmSettings, turnOff });
        return (
          <li key={s.key} className={`step ${stepTone(s.status)}`}>
            <span className="g" aria-hidden="true">
              {s.status === "done" ? <Tick /> : s.status === "running" ? <span className="spin" /> : s.status === "failed" ? <Warn /> : <Circle />}
            </span>
            {s.label}
            {value && <span className="val">{value}</span>}
            <span className="sr"> ({stepWord(s.status)})</span>
          </li>
        );
      })}
    </ol>
  );

  /**
   * The installer's own output, under the steps. A step can take a while (a package install, a first copy), and
   * the tail is what proves the run is moving — without it a slow step looks stuck. Not an aria-live region:
   * the steps above already announce their state, and reading a moving log aloud would drown them.
   */
  const logBox = (text: string | null | undefined) => {
    const body = tailLines(text);
    if (!body) return null;
    return (
      <div className="dlogbox">
        <span className="micro">Installer output</span>
        <pre className="dlog" tabIndex={0} aria-label="Installer output, last lines">{body}</pre>
      </div>
    );
  };

  const row = (title: string, body: React.ReactNode) => (
    <div className="drow">
      <span className="dico"><Mic /></span>
      <div className="dtext">
        <div className="dt1">{title}</div>
        <div className="sub">{body}</div>
      </div>
    </div>
  );

  const links = mac ? (
    <button type="button" className="link" disabled={locked} onClick={() => void post({ action: "open_settings" })}>
      {PRIVACY}
    </button>
  ) : (
    <>
      <button
        type="button"
        className="link"
        disabled={locked}
        aria-disabled={kdeOff || undefined}
        aria-describedby={kdeOff ? "dict-kde-why" : undefined}
        title={kdeOff ? "Shortcut settings not found on this machine." : undefined}
        onClick={() => {
          if (!locked && !kdeOff) void post({ action: "open_settings" });
        }}
      >
        Open Keyboard Settings
      </button>
      {kdeOff && <span id="dict-kde-why" className="sr">Shortcut settings not found on this machine.</span>}
      <button type="button" className="link" onClick={() => void copyCommand()}>
        {copied ? "Copied" : "Copy command"}
      </button>
      <span className="sr" aria-live="polite">{copied ? "Command copied" : ""}</span>
    </>
  );

  const footer = (left: React.ReactNode, right?: React.ReactNode) => (
    <div className="hint dfoot">
      <span className="m">{left}</span>
      <span className="sp" />
      <span className="lks">{right}</span>
    </div>
  );

  const chordRow = (key: ShortcutKey, label: string) => {
    // The API is the truth (a reload shows the saved chord, so a save never needs an uninstall/re-add): an empty
    // or blank value is no chord at all, and anything the API does carry is what the row shows.
    const stored = chordOf(info.shortcuts[key]);
    const e = edit?.key === key ? edit : null;
    const s = saved[key] ?? null;
    // A conflict keeps the chord the owner just pressed on the row, so Change can be tried again.
    const shown = e && e.step !== "recording" ? e.chord : stored;
    /**
     * L12 (31 Oct 2026): a Linux row can hold a **single key** (`RightCtrl`) instead of a chord. It cannot be
     * changed from here — the API refuses a single key as a chord (422), and saving a chord pair would not clear
     * the stored `single_keys`, so the single key would still win and the new chord would be dead. The row is a
     * pointer instead: the card's own Open app starts the app with `--settings`, and Linux has no Shortcut-mode
     * row, so the mode word lives in this hint.
     */
    const singleKeyRow = !mac && isLinuxSingleKey(stored);
    const singleHint =
      `${(modeDraft ?? info.shortcut_mode) === "hold" ? "Hold to talk" : "Press to start and stop"}`
      + " · Change it in Whisper Dictate → Settings (Open app above)";
    return (
      <>
        <dt>{label}</dt>
        <dd aria-live="polite">
          {e?.step === "recording" ? (
            <>
              <button
                type="button"
                className="recbox"
                autoFocus
                onKeyDown={onRecKey}
                aria-describedby="dict-rec-hint"
                aria-label={`Recording the ${label} shortcut. Press the keys…`}
              >
                <span className="recdot" aria-hidden="true" />Press the keys…
              </button>
              <button type="button" className="btn sm" onClick={cancelRec}>Cancel</button>
              <span id="dict-rec-hint" className="sr">
                {mac ? MAC_REC_HINT : REC_HINT}
              </span>
              {recHint && <span className="rowhint">{recHint}</span>}
            </>
          ) : e?.step === "apply" ? (
            <>
              <span className="pill model acc">{show(e.chord)}</span>
              <button type="button" className="btn sm primary" disabled={chordsLocked} onClick={() => void applyRec()}>Apply</button>
              <button type="button" className="btn sm" onClick={cancelRec}>Cancel</button>
              {editErr ? (
                <span className="errline" role="alert">{editErr}</span>
              ) : (
                <span className="rowhint">Press Apply to save it for this app.</span>
              )}
            </>
          ) : upgrade && key === "dictate" ? (
            <>
              <span className="pill warn">Needs upgrade</span>
              <span className="rowhint" id="dict-upgrade">Press Enable dictation to finish the upgrade</span>
            </>
          ) : s ? (
            <>
              <span className="pill model acc">{show(s.chord)}</span>
              {s.stale && (
                <button
                  type="button"
                  className="btn sm"
                  ref={(el) => { chgBtns.current[key] = el; }}
                  disabled={chordsLocked}
                  onClick={() => startRec(key)}
                >
                  Change
                </button>
              )}
              <span className="rowhint">
                {s.stale
                  // 29 Oct 2026: "refreshing…" may not survive the budget. After it, say what is true — the
                  // chord is on the row because the helper accepted it, and the app has not confirmed it since.
                  ? "Saved — the app hasn't confirmed it yet. Reload the page to check."
                  : "Saved — refreshing…"}
              </span>
            </>
          ) : (
            <>
              <span className="pill model">{shown ? show(shown) : "Not set"}</span>
              {singleKeyRow ? (
                <span className="rowhint">{singleHint}</span>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn sm"
                    ref={(el) => { chgBtns.current[key] = el; }}
                    disabled={chordsLocked}
                    aria-describedby={upgrade ? "dict-upgrade" : undefined}
                    onClick={() => startRec(key)}
                  >
                    Change
                  </button>
                  {e?.step === "conflict" ? (
                    <span className="errline">
                      {mac ? "That combination is taken by another app — try another." : "That combination is taken by KWin — try another."}
                    </span>
                  ) : key === "edit" ? (
                    // #74-2: without Accessibility the Mac can't read the selection or paste over it
                    mac && (info.permissions?.accessibility === "denied" || info.permissions?.accessibility === "not_determined")
                      ? <span className="rowhint warn">needs Accessibility — it reads the selection and pastes</span>
                      : <span className="rowhint">Select text, press, say how to change it</span>
                  ) : key === "assistant" && (
                    // #75-2: nothing is ever pasted, so no Accessibility note
                    <span className="rowhint">Press, ask about your recordings</span>
                  )}
                </>
              )}
            </>
          )}
          {clashRows.includes(key) && <span className="errline" role="alert">{CHORD_CLASH}</span>}
        </dd>
      </>
    );
  };

  // #71-3: the one System chip (busy while an action runs; Off and Not set up are quiet, hollow).
  const chip: { tone: ChipTone; text: string } =
    view === "installing" ? { tone: "busy", text: "Installing…" }
      : view === "removing" ? { tone: "busy", text: "Removing…" }
        : view === "stopping" ? { tone: "busy", text: "Turning off…" }
          : view === "ready" ? (unreachable ? { tone: "warn", text: "Can't reach server" } : { tone: "ok", text: "Ready" })
            : view === "off" ? { tone: "off", text: "Off" }
              : view === "error" ? { tone: "bad", text: "Error" }
                : { tone: "off", text: "Not set up" };

  const enableBtn = (
    <button type="button" className="btn sm primary" ref={trigger} disabled={locked} onClick={() => void enable()}>
      Enable dictation
    </button>
  );

  const headActions =
    view === "installing" || view === "removing" || view === "stopping" ? null
      : view === "ready" && !upgrade ? (
        <>
          <button type="button" className="btn sm primary" disabled={locked} onClick={() => void post({ action: "open" })}>Open app</button>
          <button type="button" className="btn sm ghost danger" disabled={locked} onClick={() => void post({ action: "turn_off" })}>Turn off</button>
        </>
      ) : view === "error" ? (
        <button type="button" className="btn sm primary" ref={trigger} disabled={locked} onClick={() => void retry()}>Retry</button>
      ) : enableBtn;

  const offlineNote = offline && (
    <div className="offline" id="dict-offline" role="status">
      <span className="pill neutral">Host helper offline</span>
      <span className="sub">The host helper is offline — run <code>make up</code> to start it.</span>
    </div>
  );

  const errLine = err && <div className="perr flat" role="alert">{err}</div>;

  // #75-2: "the four shortcuts" once the app has Ask assistant (removed even while the assistant is off)
  const keyCount = ["two", "three", "four"][(hasEdit ? 1 : 0) + (hasAssistantKey ? 1 : 0)];
  const rmSentence = mac
    ? `Removes the app, its login item and the ${keyCount} shortcuts. Your settings are kept unless you tick the box.`
    : `Removes the app, its menu entry, the ${keyCount} shortcuts and autostart. Your settings are kept unless you tick the box.`;

  // ---- G2-S2 (#55e): the Mac rows
  const mode = modeDraft ?? info.shortcut_mode ?? "toggle";
  const dictateShown = show(storedPairs.dictate ?? defaults.dictate);
  const singleKey =
    isMacSingleKey(storedPairs.dictate) || isMacSingleKey(storedPairs.translate) || isMacSingleKey(storedPairs.edit) || isMacSingleKey(storedPairs.assistant);
  const modeHint = mode === "hold"
    ? `Hold ${dictateShown} and speak — let go to stop.`
    : `Press ${dictateShown} to start, press again to stop.`;
  const toolchainMissing = view === "error" && (action?.steps ?? []).some((st) => st.key === "toolchain" && st.status === "failed");

  /** One permission row: the word and the glyph carry the state, never the colour alone (✓ / ! / –). */
  const perm = (name: string, state: DictatePermission | null, whyDenied: string, whyOk = "", whyNotNeeded = "") => {
    const tone = state === "granted" ? "ok" : state === "denied" ? "warn" : "neutral";
    const word = state === "granted" ? "Allowed" : state === "denied" ? "Not allowed" : state === "not_needed" ? "Not needed" : state === "not_determined" ? "Not asked yet" : "Unknown";
    const why = state === "granted" ? whyOk : state === "denied" ? whyDenied : state === "not_needed" ? whyNotNeeded : "";
    return (
      <div className="pr">
        <span className="pn">{name}</span>
        {/* #71-3: an allowed permission is the one System chip; the others keep their glyph (never colour alone). */}
        {state === "granted" ? (
          <StatusChip tone="ok" word={word} />
        ) : (
          <span className={`pill ${tone}`}>
            {state === "denied" ? <Warn /> : <Dash />}
            {word}
          </span>
        )}
        {why && <span className="pw">{why}</span>}
      </div>
    );
  };

  // ---- #58f: the read-only Clean up row (the setting lives in the app: Whisper Dictate → Settings → Clean up)
  const cleanup = info.cleanup ?? null;
  const cleanupRow = cleanup ? (
    <>
      <dt>Clean up</dt>
      <dd>{cleanupDd(cleanup, textModel, toneFacts)}</dd>
    </>
  ) : null;

  // The card could not confirm what the finished action did after ~10 s of reads: say so, never fall back to
  // claiming the app is still there.
  const staleNote = settle?.stale ? (
    <div className="fbar" role="status">
      <span className="msg warn">Reload to see the updated state.</span>
    </div>
  ) : null;

  return (
    <section
      className="card dict"
      id="dict-card"
      aria-labelledby="h-dict"
      aria-describedby={offline ? "dict-offline" : undefined}
      aria-busy={busy || undefined}
    >
      <DictTile report={{ tone: chip.tone, word: chip.text, value: remoteHost && (view === "ready" || view === "off") ? `Sends to ${remoteHost}` : `Dictate ${dictateShown}` }} />
      <div className="ch">
        <h2 id="h-dict">Dictation</h2>
        <span className="end">
          <StatusChip tone={chip.tone} word={chip.text} head />
          {headActions}
        </span>
      </div>

      {offlineNote}

      {view === "notset" && (
        <>
          {row("Whisper Dictate", `Dictate anywhere on this ${mac ? "Mac" : "desktop"} — press a shortcut, speak, the text is typed where you are.`)}
          {reveal && mac && (
            <ol className="dsteps plan">
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Whisper Dictate app<span className="val">~/Applications</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Shortcuts<span className="val">{chords}</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Launch at login<span className="val">login item</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Permissions<span className="val">the app asks on first start</span></li>
            </ol>
          )}
          {reveal && !mac && (
            <ol className="dsteps plan">
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>System packages<span className="val">only if missing</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Whisper Dictate app<span className="val">~/.local/bin</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Application menu entry<span className="val">whisper-dictate.desktop</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Shortcuts<span className="val">{chords}</span></li>
              <li className="step off"><span className="g" aria-hidden="true"><Circle /></span>Autostart<span className="val">with the session</span></li>
            </ol>
          )}
          {notice && <div className="fbar" role="status"><span className="msg ok">{notice}</span></div>}
          {staleNote}
          {errLine}
          {footer(
            "Nothing is downloaded — the app ships with Whisper ASR.",
            <button type="button" className="link" aria-expanded={reveal} onClick={() => setReveal((r) => !r)}>
              {reveal ? "Hide" : "What gets installed"}
            </button>,
          )}
        </>
      )}

      {view === "installing" && (
        <>
          {row("Whisper Dictate", mac ? "Installing on this Mac. The first build takes about a minute." : "Installing for this desktop. This takes a few seconds.")}
          {steps(shownSteps)}
          {logBox(busyTail)}
          {footer("Keep this tab open until it finishes.")}
        </>
      )}

      {view === "removing" && (
        <>
          {row("Whisper Dictate", `Removing it from this ${mac ? "Mac" : "desktop"}. This takes a few seconds.`)}
          {steps(shownSteps, true)}
          {logBox(busyTail)}
          {footer("Keep this tab open until it finishes.")}
        </>
      )}

      {view === "stopping" && (
        <>
          {row("Whisper Dictate", `Turning it off for this ${mac ? "Mac" : "desktop"}. This takes a few seconds.`)}
          {steps(shownSteps, false, true)}
          {logBox(busyTail)}
          {footer("Keep this tab open until it finishes. The app stays installed.")}
        </>
      )}

      {view === "error" && (
        <>
          {row("Whisper Dictate", action?.error ? withPaths(action.error) : "The action didn't finish. Try again.")}
          {steps(action?.steps ?? [], actionKind === "uninstall")}
          {/* The failed step's own log is what says why: keep the tail of the action we are showing. */}
          {mac && toolchainMissing && (
            <div className="drow dtool">
              <div className="dtext">
                <div className="sub">
                  Install Apple&apos;s command line tools first — run <code>{XCODE_SELECT}</code> in Terminal, then press Retry.
                </div>
              </div>
              <button type="button" className="btn sm" onClick={() => void copyCommand(XCODE_SELECT)}>
                {copied ? "Copied" : "Copy command"}
              </button>
            </div>
          )}
          {logBox(detail && (!action || detail.id === action.id) ? detail.log_tail : null)}
          {footer(mac ? "Nothing on this Mac was changed by the failed step." : "Shortcuts still work if you set them by hand.", links)}
        </>
      )}

      {(view === "ready" || view === "off") && (
        <>
          {remoteHost ? (
            <div className="drow dremote">
              <span className="dico" aria-hidden="true"><Icon name="device" /></span>
              <div className="dtext">
                <div className="dt1">
                  Sends to {remoteHost}
                  {info.remote?.reachable === true && (
                    <StatusChip tone="ok" word={`Connected${info.remote.auth === "key" ? " · paired" : ""}`} />
                  )}
                  {unreachable && <StatusChip tone="warn" word="Can't reach it" />}
                </div>
                <div className="sub">
                  This {mac ? "Mac" : "computer"}&apos;s Whisper Dictate uses <b>{remoteOrigin ?? info.app_url}</b>. Its shortcuts are in the
                  app&apos;s own Settings; its clean-up, history and preview are on {remoteHost}.
                  {unreachable && ` Takes made while it is away are kept on this ${mac ? "Mac" : "computer"} for Retry.`}
                </div>
              </div>
              {remoteOrigin && (
                <a className="btn sm dremote-open" href={remoteOrigin} target="_blank" rel="noopener noreferrer">
                  Open {remoteHost}<Icon name="ext" />
                  <span className="sr"> (opens in a new tab)</span>
                </a>
              )}
            </div>
          ) : (
          <dl className="kv">
            {chordRow("dictate", "Dictate")}
            {chordRow("translate", `Translate → ${target}`)}
            {hasEdit && chordRow("edit", "Edit selection")}
            {hasAssistant && chordRow("assistant", "Ask assistant")}
            {mac && (
              <>
                <dt><label htmlFor="dict-mode">Shortcut mode</label></dt>
                <dd>
                  <select
                    id="dict-mode"
                    className="sel"
                    value={mode}
                    disabled={locked}
                    aria-describedby="dict-mode-hint"
                    onChange={(e) => void pickMode(e.target.value as "hold" | "toggle")}
                  >
                    <option value="toggle">Press to start and stop</option>
                    <option value="hold">Hold to talk</option>
                  </select>
                  <span className="rowhint" id="dict-mode-hint">{modeHint}</span>
                </dd>
              </>
            )}
            {cleanupRow}
            {/* #76-3: the master Live preview switch (only when the app publishes `preview`). */}
            {info.preview && <LivePreviewRow preview={info.preview} mac={mac} />}
            {mac && (
              <>
                <dt>Permissions</dt>
                <dd>
                  <div className="dperm">
                    {perm("Microphone", info.permissions?.microphone ?? null, "dictation can't hear you")}
                    {perm("Accessibility", info.permissions?.accessibility ?? null, "text is copied — press ⌘V to paste", "pastes at the cursor")}
                    {/* Needed for any #59 single key (both Shortcut modes); a chord never needs it. Until the app
                        publishes it, a single key reads Unknown rather than a guess. */}
                    {perm(
                      "Input Monitoring",
                      singleKey ? (info.permissions?.input_monitoring ?? null) : "not_needed",
                      "a single-key shortcut can't be heard",
                      "",
                      "only for a single-key shortcut",
                    )}
                    {info.permissions?.restart_needed && (
                      <span className="pw" role="status">Restart Whisper Dictate so macOS applies the permission you just gave.</span>
                    )}
                    {!info.permissions && (
                      <span className="pw">Whisper Dictate reports these while it runs — open the app to check them.</span>
                    )}
                  </div>
                </dd>
              </>
            )}
            <dt id="dict-auto-l">{mac ? "Launch at login" : "Autostart"}</dt>
            <dd>
              {/* #71-7: the one on/off control; the payload is unchanged (set_autostart). */}
              <Switch id="dict-auto" checked={autostart} disabled={locked} labelledBy="dict-auto-l" onChange={(next) => void toggleAuto(next)} />
              <span className="sub">{mac ? "starts with your Mac" : "starts with the session"}</span>
            </dd>
            {/* #72-2: keep every take (the server setting; Mac and Linux need no change). */}
            <DictationHistoryRow />
          </dl>
          )}

          <dl className="kv dict-rm">
            <dt>Uninstall</dt>
            <dd>
              <div className="rmrow">
                <span className="sub">{rmSentence}</span>
                <button
                  type="button"
                  className="btn sm ghost danger"
                  ref={rmBtn}
                  disabled={locked}
                  aria-expanded={rmOpen}
                  aria-controls="dict-rm"
                  onClick={() => (rmOpen ? cancel() : openRm())}
                >
                  Remove dictation…
                </button>
              </div>
            </dd>
          </dl>

          {rmOpen && (
            <div
              className="confirm dict-rmc"
              id="dict-rm"
              role="alertdialog"
              aria-labelledby="dict-rm-t"
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  cancel();
                }
              }}
            >
              <div className="rmbody">
                <p id="dict-rm-t">
                  <b>Remove Whisper Dictate?</b>{" "}
                  {rmSentence.replace(/^Removes/, "This removes")}
                </p>
                <label className="chk">
                  <input type="checkbox" checked={rmSettings} onChange={(e) => setRmSettings(e.target.checked)} />
                  Also delete my settings
                </label>
              </div>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={cancel}>Cancel</button>
                <button type="button" className="btn sm dangerfill" disabled={locked} onClick={() => void remove()}>
                  {busy ? "Removing…" : "Remove"}
                </button>
              </div>
            </div>
          )}

          {errLine}
          {staleNote}
          {footer(
            [info.version ? `Whisper Dictate ${info.version}` : "Whisper Dictate", shownRunning ? "running" : "installed, not running", site ?? ""]
              .filter(Boolean)
              .join(" · "),
            links,
          )}
        </>
      )}
    </section>
  );
}
