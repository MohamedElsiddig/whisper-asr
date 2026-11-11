/**
 * A65 (clean-up batch, approved 10 Nov): keys checked as you type.
 *
 * Stage A, `keyFormat`: an instant check with no network. `bad` stops Save; `warn` only hints (providers change
 * their key formats, so a prefix is never a block).
 * Stage B, `useKeyCheck`: after the value rests for 800 ms and passes stage A, ONE free check per distinct value
 * (a model list, never a completion; the previous request is aborted). Providers with no free check say so and make
 * no request.
 */
import { useEffect, useRef, useState } from "react";

export type KeyKind = "anthropic" | "openai" | "opencode_zen" | "opencode_go" | "openai_compatible" | "groq" | "token";
export type KeyState = "empty" | "ok" | "warn" | "bad";
export interface KeyFormat {
  state: KeyState;
  message: string | null;
  /** `bad` because of a "Bearer " prefix: the key without it, so the field can offer to strip it. */
  stripped?: string;
}

export const MIN_KEY_CHARS = 16;
export const KEY_DEBOUNCE_MS = 800;

/** Pure, instant, offline. The value is judged trimmed (a pasted trailing newline is harmless: Save trims it). */
export function keyFormat(kind: KeyKind, value: string): KeyFormat {
  const v = value.trim();
  if (!v) return { state: "empty", message: null };
  if (/^bearer\s/i.test(v)) return { state: "bad", message: "Paste only the key, without “Bearer ”.", stripped: v.replace(/^bearer\s+/i, "") };
  if (/\s/.test(v)) return { state: "bad", message: "A key has no spaces or line breaks." };
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(v)) return { state: "bad", message: "That is a web address, not a key." };
  if (kind === "token") return { state: "ok", message: null };
  if (v.length < MIN_KEY_CHARS) return { state: "bad", message: "That looks too short to be a key." };
  const claude = v.startsWith("sk-ant-");
  const groq = v.startsWith("gsk_");
  const other = (who: string) => ({ state: "warn" as const, message: `This looks like a ${who} key, not ${kind === "groq" ? "a Groq" : kind === "anthropic" ? "a Claude" : "an OpenAI"} one.` });
  if (kind === "anthropic" && !claude) return groq ? other("Groq") : v.startsWith("sk-") ? other("OpenAI") : { state: "warn", message: "Claude keys start with sk-ant-." };
  if (kind === "openai") {
    if (claude) return other("Claude");
    if (groq) return other("Groq");
    if (!v.startsWith("sk-")) return { state: "warn", message: "OpenAI keys start with sk-." };
  }
  if (kind === "groq") {
    if (claude) return other("Claude");
    if (v.startsWith("sk-")) return other("OpenAI");
    if (!groq) return { state: "warn", message: "Groq keys start with gsk_." };
  }
  return { state: "ok", message: null };
}

export type LiveTone = "ok" | "bad" | "warn" | "info";
export interface Live {
  state: "idle" | "checking" | "done";
  tone?: LiveTone;
  text?: string;
}
export const IDLE: Live = { state: "idle" };

/** What a runner answers: the sentence and its tone. */
export type LiveAnswer = { tone: LiveTone; text: string };

/**
 * Debounced, once-per-value, abortable check. `run` is the free call (null = no check exists for this provider: the
 * hook shows `noCheck` and makes no request). The same value is never asked twice (its answer is remembered for the life
 * of the form), and a value the owner keeps editing is never asked at all.
 */
export function useKeyCheck(opts: {
  kind: KeyKind;
  value: string;
  /** extra identity of the check (the base URL, the model): a change asks again */
  extra?: string;
  enabled?: boolean;
  noCheck?: string;
  run: ((signal: AbortSignal) => Promise<LiveAnswer>) | null;
}): { fmt: KeyFormat; live: Live } {
  const { kind, value, extra = "", enabled = true, noCheck, run } = opts;
  const fmt = keyFormat(kind, value);
  const [live, setLive] = useState<Live>(IDLE);
  const done = useRef(new Map<string, LiveAnswer>());
  const runRef = useRef(run);
  runRef.current = run;
  const sig = `${kind}\n${extra}\n${value.trim()}`;
  const checkable = enabled && (fmt.state === "ok" || fmt.state === "warn");

  useEffect(() => {
    if (!checkable) return setLive(IDLE);
    if (!runRef.current) return setLive(noCheck ? { state: "done", tone: "info", text: noCheck } : IDLE);
    const known = done.current.get(sig);
    if (known) return setLive({ state: "done", ...known });
    setLive(IDLE);
    const ctl = new AbortController();
    const t = setTimeout(async () => {
      setLive({ state: "checking", text: "checking…" });
      try {
        const a = await runRef.current!(ctl.signal);
        if (ctl.signal.aborted) return;
        done.current.set(sig, a);
        setLive({ state: "done", ...a });
      } catch (e) {
        if (ctl.signal.aborted) return;
        // Not remembered: a failed check may work next time. Never the key, never the server's own text.
        setLive({ state: "done", tone: "warn", text: e instanceof Error && /429|too many/i.test(e.message) ? "couldn't check right now — press Test" : "couldn't check right now" });
      }
    }, KEY_DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
  }, [sig, checkable, noCheck]);

  return { fmt, live };
}

/** The check answer is coarse (no model count): "Key works". */
export const worksText = () => "Key works";
