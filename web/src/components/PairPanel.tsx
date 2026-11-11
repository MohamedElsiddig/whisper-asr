/**
 * #77-1 A (owner-approved 11 Nov as "Pair Whisper Dictate"): the inline code card under the API keys header.
 *
 * `POST /api/dictate/pairings` makes a single-use code (10 min); the panel shows it with the server address and the
 * certificate fingerprint, counts down, and watches `GET /api/dictate/pairings/{id}` every second (#50i) and on the
 * #69 `api_keys` topic until the other computer trades the code for a key. Cancel, closing the panel, leaving the
 * Storage & access tab and unmounting all send `DELETE` (idempotent); so does `pagehide`, which also fires when the
 * page enters the back/forward cache or a mobile browser parks the tab — on that `pageshow` the dead code is replaced
 * by "Pairing cancelled" + New code. The code lives only in this component's state: never in storage, the URL or a
 * log, and it is not shown again once the panel closes.
 *
 * Screen readers: one persistent polite live region (`.akp-live`) at the panel root changes its words per state; the
 * boxes themselves are not live regions (the refusals stay `role="alert"`). The countdown is never announced.
 *
 * States (spec §3 77-1S): waiting · paired · plain http (amber, no fingerprint) · expired / cancelled (New code) ·
 * loopback (409: open the page by its network address) · full (409 too_many_keys) · any other failure.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { useChange } from "../api/changes";
import type { DictatePairing, DictatePairingStatus } from "../api/types";
import { countdown, PAIR_POLL_MS, PAIRED_PREFIX, pairErrorText, pairRefusal, refusalUrls, spellCode, spellFingerprint } from "../lib/remoteServer";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";

type Phase = "creating" | "waiting" | "paired" | "expired" | "cancelled" | "loopback" | "full" | "error";

export interface PairPanelProps {
  /** The most keys allowed (the full state's sentence). */
  maxKeys: number;
  /** The key's name once the list has it (`Whisper Dictate — Studio Mac`); null until then. */
  keyName: (keyId: string) => string | null;
  /** A device traded the code: the card re-reads its key list. */
  onPaired: (keyId: string) => void;
  /** Cancel / Done / Close: the card unmounts the panel (and moves focus back to the Pair button). */
  onClose: () => void;
}

export function PairPanel({ maxKeys, keyName, onPaired, onClose }: PairPanelProps) {
  const [phase, setPhase] = useState<Phase>("creating");
  const [pairing, setPairing] = useState<DictatePairing | null>(null);
  const [deadline, setDeadline] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const [device, setDevice] = useState<DictatePairingStatus["device"]>(null);
  const [err, setErr] = useState("");
  const [urls, setUrls] = useState<string[]>([]);
  const box = useRef<HTMLDivElement>(null);
  /** The id still worth a DELETE (waiting); cleared once it is paired / expired / cancelled. */
  const liveId = useRef<string | null>(null);
  const alive = useRef(true);
  const polling = useRef(false);
  const gen = useRef(0);
  const onPairedRef = useRef(onPaired);
  onPairedRef.current = onPaired;
  const phaseRef = useRef<Phase>(phase);
  phaseRef.current = phase;

  const cancelLive = useCallback(() => {
    const id = liveId.current;
    liveId.current = null;
    if (id) void api.cancelDictatePairing(id).catch(() => undefined);
  }, []);

  const create = useCallback(async () => {
    const my = ++gen.current;
    cancelLive();
    setPhase("creating");
    setPairing(null);
    setDevice(null);
    setErr("");
    setUrls([]);
    try {
      const p = await api.createDictatePairing({});
      if (!alive.current || my !== gen.current) {
        // The panel closed (or asked again) while the code was being made: it must not stay valid.
        void api.cancelDictatePairing(p.id).catch(() => undefined);
        return;
      }
      liveId.current = p.id;
      const ttl = typeof p.expires_in_s === "number" && p.expires_in_s > 0 ? p.expires_in_s : 600;
      setPairing(p);
      setDeadline(Date.now() + ttl * 1000);
      setNow(Date.now());
      setPhase("waiting");
    } catch (e) {
      if (!alive.current || my !== gen.current) return;
      const r = pairRefusal(e);
      if (r === "full") setPhase("full");
      else if (r === "loopback") {
        setUrls(refusalUrls(e));
        setPhase("loopback");
      } else {
        setErr(pairErrorText(e));
        setPhase("error");
      }
    }
  }, [cancelLive]);

  useEffect(() => {
    alive.current = true;
    void create();
    later(() => box.current?.focus());
    const away = () => cancelLive();
    // Back from the back/forward cache (or a parked mobile tab): pagehide already cancelled the code, so the
    // "Waiting…" card would wait forever. Say so instead and offer a new code.
    const back = (e: PageTransitionEvent) => {
      if (e.persisted && phaseRef.current === "waiting" && !liveId.current) setPhase("cancelled");
    };
    window.addEventListener("pagehide", away);
    window.addEventListener("pageshow", back);
    return () => {
      alive.current = false;
      gen.current += 1;
      window.removeEventListener("pagehide", away);
      window.removeEventListener("pageshow", back);
      cancelLive();
    };
  }, [create, cancelLive]);

  /** New code / Try again: the clicked button goes away, so focus the box once the new state shows (S1). */
  const again = useCallback(async () => {
    later(() => box.current?.focus());
    await create();
    if (alive.current) later(() => box.current?.focus());
  }, [create]);

  const poll = useCallback(async () => {
    const id = liveId.current;
    if (!id || polling.current) return;
    polling.current = true;
    try {
      const s = await api.dictatePairing(id);
      if (!alive.current || liveId.current !== id) return;
      if (s.status === "paired") {
        liveId.current = null;
        setDevice(s.device ?? null);
        setPhase("paired");
        if (s.device?.key_id) onPairedRef.current(s.device.key_id);
        later(() => box.current?.focus());
      } else if (s.status === "expired" || s.status === "cancelled") {
        liveId.current = null;
        setPhase(s.status);
      }
    } catch (e) {
      // 404: the server no longer knows the code (restarted, or it expired and was dropped).
      // Anything else (a 500, the network) is passing: keep waiting and ask again on the next tick.
      if (alive.current && liveId.current === id && e instanceof ApiError && e.status === 404) {
        liveId.current = null;
        setPhase("expired");
      }
    } finally {
      polling.current = false;
    }
  }, []);

  const waiting = phase === "waiting";
  // 1 s poll (#50i) and the countdown tick, only while waiting.
  useEffect(() => {
    if (!waiting) return;
    const p = setInterval(() => void poll(), PAIR_POLL_MS);
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      clearInterval(p);
      clearInterval(t);
    };
  }, [waiting, poll]);
  // #69: the pair makes a key — the `api_keys` event says so before the next poll.
  useChange("api_keys", () => (waiting ? poll() : undefined));

  const left = Math.max(0, Math.ceil((deadline - now) / 1000));
  useEffect(() => {
    if (waiting && deadline && left <= 0) {
      liveId.current = null;
      setPhase("expired");
    }
  }, [waiting, deadline, left]);

  const cancel = () => {
    cancelLive();
    onClose();
  };
  const head = (title: React.ReactNode, right: React.ReactNode) => (
    <div className="akp-h">
      <b><Icon name="device" />{title}</b>
      <span className="end">{right}</span>
    </div>
  );
  const close = <button type="button" className="btn sm ghost" onClick={onClose}>Close</button>;

  // S2: one persistent polite region for the whole panel; its words change, the boxes are not live regions.
  // The refusals (loopback / full / error) are role="alert" boxes, so the region stays quiet for them.
  const name = device?.name?.trim() || "the device";
  const live =
    phase === "creating" ? "Making a pairing code…"
    : phase === "waiting" ? "Pairing code ready. Waiting for the other computer."
    : phase === "paired" ? `Paired with ${name}. Its key was added.`
    : phase === "expired" ? "The pairing code expired. Nothing was paired."
    : phase === "cancelled" ? "Pairing cancelled. Nothing was paired."
    : "";
  return (
    <>
      {body()}
      <span className="sr akp-live" role="status" aria-live="polite">{live}</span>
    </>
  );

  function body() {
    if (phase === "paired") {
      const keyN = (device?.key_id && keyName(device.key_id)) || (device?.name ? `${PAIRED_PREFIX}${device.name}` : null);
      return (
        <div className="akp done" ref={box} tabIndex={-1} role="group" aria-label={`Paired with ${name}`}>
          {head(`Paired with ${name}`, <button type="button" className="btn sm" onClick={onClose}>Done</button>)}
          <p className="akp-msg">
            {keyN ? <>Key <b>“{keyN}”</b> was added below.</> : "Its key was added below."} That device can dictate to this machine now; revoke the key to stop it.
          </p>
        </div>
      );
    }
    if (phase === "expired" || phase === "cancelled") {
      const title = phase === "expired" ? "The code expired" : "Pairing cancelled";
      return (
        <div className="akp off" ref={box} tabIndex={-1} role="group" aria-label={title}>
          {head(title, <>{close}<button type="button" className="btn sm primary" onClick={() => void again()}>New code</button></>)}
          <p className="akp-msg">{phase === "expired" ? "Codes work for 10 minutes and only once. Nothing was paired." : "The code no longer works. Nothing was paired."}</p>
        </div>
      );
    }
    if (phase === "loopback") {
      const here = typeof location !== "undefined" ? location.hostname : "localhost";
      return (
        <div className="akp bad" ref={box} tabIndex={-1} role="alert">
          {head("Open this page by its network address first", close)}
          <p className="akp-msg">
            This page is open as <code>{here}</code>, so the other computer couldn&apos;t use the address.{" "}
            {urls.length ? (
              <>Open it as {urls.map((u, i) => <span key={u}>{i ? (i === urls.length - 1 ? " or " : ", ") : ""}<code>{u}</code></span>)}, then pair.</>
            ) : (
              <>Open it by this machine&apos;s network address (its IP or name, as the other computer reaches it), then pair.</>
            )}
          </p>
        </div>
      );
    }
    if (phase === "full") {
      return (
        <div className="akp bad" ref={box} tabIndex={-1} role="alert">
          {head("No room for another key", close)}
          <p className="akp-msg">You have {maxKeys} keys, the most allowed. Delete revoked keys, then pair again.</p>
        </div>
      );
    }
    if (phase === "error") {
      return (
        <div className="akp bad" ref={box} tabIndex={-1} role="alert">
          {head("Couldn't make a pairing code", <>{close}<button type="button" className="btn sm" onClick={() => void again()}>Try again</button></>)}
          <p className="akp-msg">{err}</p>
        </div>
      );
    }

    const p = pairing;
    const fp = p?.tls?.short ?? null;
    return (
      <div className="akp" ref={box} tabIndex={-1} role="group" aria-labelledby="akp-title">
        {head(
          <span id="akp-title">Pair Whisper Dictate on another computer</span>,
          <>
            {/* The countdown ticks every second: plain text, never a live region (spec §5). */}
            {p && <span className="akp-left">Expires in {countdown(left)}</span>}
            <button type="button" className="btn sm ghost" onClick={cancel}>Cancel</button>
          </>,
        )}
        <div className="akp-grid">
          <div className="akp-c">
            {p ? (
              <div className="akp-code" role="img" aria-label={`Pairing code ${spellCode(p.code)}`}>
                <span aria-hidden="true">{p.code}</span>
              </div>
            ) : (
              <div className="akp-code wait" aria-hidden="true">····-····</div>
            )}
            <p className="akp-codeh">On the other computer: Whisper Dictate → Settings → Server → <b>Pair with a code</b>. Works once, for 10 minutes.</p>
          </div>
          <dl className="akp-kv">
            <dt>Server</dt>
            <dd>
              {p ? (
                <>
                  <code>{p.app_url}</code>
                  <CopyButton text={p.app_url} label="Copy" icon={false} ariaLabel="Copy the server address" />
                </>
              ) : (
                <span className="sub">…</span>
              )}
            </dd>
            {p && (p.plain_http || fp) && (
              <>
                <dt>Certificate</dt>
                <dd>
                  {p.plain_http ? (
                    <span className="akp-amber">
                      <Icon name="alert" />None — plain http. The key travels unencrypted on this network. Run <code>make tls</code> for HTTPS.
                    </span>
                  ) : (
                    <>
                      <span className="akp-fpw">
                        <Icon name="lock" />
                        <span className="akp-fp" role="img" aria-label={`Certificate fingerprint ${spellFingerprint(fp!)}`}>
                          <span aria-hidden="true">{fp}</span>
                        </span>
                      </span>
                      <span className="sub">the device shows the same — compare before you trust it</span>
                    </>
                  )}
                </dd>
              </>
            )}
            <dt>Status</dt>
            <dd>
              {/* Visible words only: the panel's one live region (below) announces the state. */}
              <span className="akp-wait">
                <span className="akp-spin" aria-hidden="true" />
                {p ? "Waiting for the device…" : "Making a code…"}
              </span>
            </dd>
          </dl>
        </div>
      </div>
    );
  }
}

const later = (fn: () => void) => setTimeout(fn, 0);
