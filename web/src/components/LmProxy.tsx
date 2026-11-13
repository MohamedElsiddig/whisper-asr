/**
 * #56n + #56n3 + #64a–h (approved 2026-10-29/30) + #66 (approved 2026-10-31): System → Connections → **LM Studio proxy**.
 * Home Assistant's Local LLMs and other LM Studio / OpenAI clients talk to LM Studio through this app (`:10320`), so
 * speech and chat take turns on the GPU. #66: the proxy serves as LM Studio — the `Serves` row (66b) is three plain
 * lines plus the grouped route list from `GET /api/lm-proxy` `routes.table` (an older backend without it gets the old
 * "Passed through" lines), the switch is "Manage models" (66c), and the footer has an "Other apps" address (66f).
 *
 *   64a the port is fixed (no Edit)            64e Recent requests (no text kept)
 *   64b a not-listening strip per reason       64f refused callers as counts
 *   64c key made on the first switch-on,       64g warnings (Wording source, credentials, token host, network off)
 *       shown once; Rotate asks first          64h host:port, Always-use list from LM Studio, 422 words, HA URL
 *   64d Test + one result line
 *
 * Reads `GET /api/lm-proxy` when the Connections tab opens and every 10 s while it is open. Writes: PATCH
 * `/api/lm-proxy`, POST `/api/lm-proxy/key`, POST `/api/lm-proxy/test` (docs/API-CONTRACT.md). The shown-once key lives
 * only in this component's state: never in the store or localStorage; it is masked by "Done — I've copied it", when
 * the Connections tab is left (the moment `active` turns false), after a saved switch-off, and when the card unmounts.
 * A key that arrives after the tab was left (a write still in flight) is kept on purpose until the next leave, so a
 * freshly made key is never lost unseen.
 *
 * Writes can overlap (MCP, then the switch): each control is disabled only while its own write runs, polls wait until
 * no write is in flight, and only the newest write's answer is applied (#64 review W2 / QA B6).
 */
import { ChangedElsewhere } from "./ChangedElsewhere";
import { RELOADED_TEXT } from "../lib/remoteDraft";
import { DEFER, useChange } from "../api/changes";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { ProxyRouteRow, ProxyState, ProxyTest } from "../api/types";
import { CopyButton } from "./ExportBar";
import { I } from "./WyomingForm";
import { useTileReport } from "./SystemLayout";
import { SkeletonRows, SysError } from "./SysStates";
import { hrefFor } from "../lib/router";
import { clockOf, errInfo, fmtMs, isIpOrCidr } from "../lib/wyoming";
import {
  createdText,
  haUrl,
  liveRouteStatus,
  maskedKey,
  otherAppsUrl,
  patchError,
  proxyLocalOnly,
  proxyOutcome,
  proxyPill,
  reasonStrip,
  refusedCounts,
  routeGroups,
  routeLabel,
  ROUTE_STATUS,
  shortKey,
  testLine,
  tokenText,
} from "../lib/lmproxy";

const WORDING = "#/system?tab=text";

type Props = {
  /** The Connections tab is open (poll only then). Leaving the tab also drops a shown-once key (W1). */
  active?: boolean;
  /** The address Home Assistant should use when the app listens on every address (from Network access). */
  hostForHa?: string | null;
  /** Addresses already allowed on the Home Assistant listeners (offered as "Add <ip>" and by "Limit to Home Assistant"). */
  haAddrs?: string[];
  /** Open the Network access panel above (64b `Change…`, 64g `Let Home Assistant reach this machine…`). */
  onNetwork?: () => void;
  /** S4: why Network access can't be opened right now (the buttons are disabled and say so); null when it can. */
  networkWhy?: string | null;
  /** The line shown in place of the URL when there is none (default: "Turn on Network access first…"). */
  noUrlText?: string;
};

type TestState = { busy: boolean; res?: ProxyTest; err?: string };
type FieldErr = { field: "model" | "allow" | null; text: string };
/** `limit`: opened by "Limit to Home Assistant" (W4). */
/** `from`: the saved allow-list the editor opened on (#69a: what changed elsewhere is measured against it). */
type Draft = { list: string[]; input: string; any: boolean; limit?: boolean; from?: { list: string[]; any: boolean } };

const BAD_ADDR = "Use an IP address or a range (CIDR), e.g. 192.168.1.60 or 192.168.1.0/24.";
const NO_NETWORK = "Network access isn't available right now — open Home Assistant and use Retry.";

function Why({ tone, icon, children, actions }: { tone: "red" | "amber"; icon: React.ReactNode; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className={`ha-why ${tone}`} role={tone === "red" ? "alert" : "status"}>
      {icon}
      <span>{children}</span>
      <span className="sp" />
      {actions}
    </div>
  );
}

/** W5 / B1: the one "Allow any address" confirm, used by the strip and by the editor's checkbox. */
function AnyConfirm({ id, busy, onCancel, onYes }: { id: string; busy?: boolean; onCancel: () => void; onYes: () => void }) {
  return (
    <div
      className="confirm lmp-conf"
      role="alertdialog"
      aria-labelledby={id}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onCancel();
        }
      }}
    >
      <p id={id}><b>Anyone on your network will be able to use the proxy.</b> Only on a network you trust. Allow?</p>
      <div className="cbtns">
        <button type="button" className="btn sm" autoFocus onClick={onCancel}>Cancel</button>
        <button type="button" className="btn sm dangerfill" disabled={busy} onClick={onYes}>Allow any address</button>
      </div>
    </div>
  );
}

const later = (f: () => void) => setTimeout(f, 0);

/** #66b: the "needs the switch" icon (a small toggle), next to the tick and the cross. */
const SWITCH_ICON = (
  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
    <rect x="1.5" y="4.5" width="13" height="7" rx="3.5" />
    <circle cx="11" cy="8" r="2" fill="currentColor" />
  </svg>
);
const statusIcon = (st: ProxyRouteRow["status"]) => (st === "forwarded" ? I.tick : st === "switch" ? SWITCH_ICON : I.x);
/** #66b: a status is always an icon and a word, never colour alone. */
function Status({ st, table }: { st: ProxyRouteRow["status"]; table?: boolean }) {
  const w = ROUTE_STATUS[st];
  return <span className={`lmp-st ${w.cls}`}>{statusIcon(st)}{table ? w.table : w.line}</span>;
}

/**
 * #66b: the `Serves` row — what is forwarded, what needs Manage models, what never passes — and the closed
 * disclosure with every route, grouped as the backend sends them (`routes.table`; the card never hardcodes the surface).
 */
function Serves({ table, uid, allowLoad }: { table: ProxyRouteRow[] | undefined; uid: string; allowLoad: boolean }) {
  const groups = routeGroups(table);
  if (!groups) {
    // An older backend (no `routes.table`): the surface it really has, in its own words.
    return (
      <>
        <dt>Passed through</dt>
        <dd className="block">
          <span>OpenAI 'Conversations' (<code>/v1/chat/completions</code>) · OpenAI 'Responses' (<code>/v1/responses</code>) · Anthropic 'Messages' (<code>/v1/messages</code>)</span>
          <span className="lmp-also">Plus the model list (<code>/v1/models</code>), <code>/v1/completions</code> and LM Studio's read-only model info.</span>
          <div className="sub" style={{ marginTop: 3 }}>Download, delete and settings are never passed through, and neither is LM Studio's own chat (<code>/api/v1/chat</code>).</div>
        </dd>
      </>
    );
  }
  const n = groups.reduce((a, g) => a + g.rows.length, 0);
  return (
    <>
      <dt className="lmp-top">Serves</dt>
      <dd className="block lmp-serves">
        <div className="lmp-ln">
          <Status st="forwarded" />
          <span>Everything LM Studio answers — OpenAI-compatible (<code>/v1/…</code>), Anthropic Messages and LM Studio's own API (<code>/api/v1/chat</code>, <code>/api/v0/…</code>), including any read.</span>
        </div>
        <div className="lmp-ln">
          <Status st="switch" />
          <span>Loading, unloading and downloading models — only while <b>Manage models</b> is on.</span>
        </div>
        <div className="lmp-ln">
          <Status st="never" />
          <span>Deleting anything, stored responses too, and changing LM Studio's settings.</span>
        </div>
        <details className="lmp-det">
          <summary>{I.chev}Show every route ({n})</summary>
          <div className="lmp-tw">
            {/* S3: explicit roles, because the phone layout restyles rows as grids (display:block drops native table semantics) */}
            <table className="lmp-rt" role="table" aria-describedby={`${uid}-rtf`}>
              <caption className="sr">What the proxy forwards to LM Studio</caption>
              <thead role="rowgroup">
                <tr role="row"><th scope="col" role="columnheader">What</th><th scope="col" role="columnheader">Route</th><th scope="col" role="columnheader">Passed to LM Studio</th></tr>
              </thead>
              {groups.map((g) => (
                <tbody key={g.name} role="rowgroup">
                  <tr className="g" role="row">
                    <th colSpan={3} scope="rowgroup" role="rowheader">{g.name}{g.hint && <small>{g.hint}</small>}</th>
                  </tr>
                  {g.rows.map((r, i) => (
                    <tr key={`${r.key ?? r.what}-${i}`} role="row">
                      <td className="w" role="cell">{r.what}</td>
                      <td className="r" role="cell"><span className="m">{r.method}</span><code>{r.path}</code></td>
                      <td className="s" role="cell"><Status st={liveRouteStatus(r.status, allowLoad)} table /></td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
            <div className="lmp-rtf" id={`${uid}-rtf`}>The caller's key is never sent to LM Studio and the query string is dropped.</div>
          </div>
        </details>
      </dd>
    </>
  );
}

export function LmProxyCard({ active = true, hostForHa = null, haAddrs = [], onNetwork, networkWhy = null, noUrlText }: Props) {
  const uid = useId();
  const [st, setSt] = useState<ProxyState | null>(null);
  const [loadErr, setLoadErr] = useState<{ missing: boolean; text: string } | null>(null);
  const [newKey, setNewKey] = useState<string | null>(null);
  /** W2: the writes in flight, by control ("toggle", "mcp", "load", "model", "allow", "retry", "create", "rotate"). */
  const [writing, setWriting] = useState<ReadonlySet<string>>(() => new Set());
  const [err, setErr] = useState<FieldErr | null>(null);
  const [test, setTest] = useState<TestState | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [fixedLocal, setFixedLocal] = useState(false);
  const [confirmRotate, setConfirmRotate] = useState(false);
  /** Which "Allow any address" confirm is open: the strip's (PATCHes at once) or the editor's (sets the draft). */
  const [confirmAny, setConfirmAny] = useState<"strip" | "edit" | null>(null);
  const [allowEdit, setAllowEdit] = useState<Draft | null>(null);
  const [allowNote, setAllowNote] = useState<string | null>(null);
  const alive = useRef(true);
  /** Every load and every write takes a ticket; a load answer older than the newest ticket is dropped. */
  const seq = useRef(0);
  /** W2: the newest write's ticket — an older write's answer never replaces the newer one's state. */
  const wseq = useRef(0);
  /** W2: writes in flight (polls are skipped, load answers dropped while > 0). */
  const inflight = useRef(0);
  /** A write was dropped or failed: read once more when the last write lands. */
  const refresh = useRef(false);
  /** W3: Test answers carry a ticket too; a switch-off/on in between drops the old answer. */
  const tseq = useRef(0);
  const rotateBtn = useRef<HTMLButtonElement>(null);
  const anyBtn = useRef<HTMLButtonElement>(null);
  const anyBox = useRef<HTMLInputElement>(null);
  const editBtn = useRef<HTMLButtonElement>(null);
  const modelSel = useRef<HTMLSelectElement>(null);
  const allowInput = useRef<HTMLInputElement>(null);
  const busy = (what: string) => writing.has(what);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    const my = ++seq.current;
    try {
      const r = await api.lmProxy();
      if (!alive.current || my !== seq.current || inflight.current > 0) return;
      if (!r || typeof r.enabled !== "boolean") throw new ApiError(404, "not found");
      setSt({ ...r, warnings: r.warnings ?? [], recent: r.recent ?? [], allow: r.allow ?? [] });
      setLoadErr(null);
    } catch (e) {
      if (!alive.current || my !== seq.current || inflight.current > 0) return;
      const i = errInfo(e);
      setLoadErr({ missing: i.status === 404, text: i.text });
    }
  }, []);

  useEffect(() => {
    if (active || !st) void load();
    // W1: leaving the Connections tab drops the shown-once key (it is masked from then on).
    if (!active) {
      setNewKey(null);
      setConfirmRotate(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, load]);
  // #69: the 10 s poll became events — the proxy switched, its model, key or allowed addresses changed elsewhere.
  // W1: a write in flight → DEFER: the event is read once the write settles (never dropped).
  // API keys per client: a proxy key made or revoked on the API keys card changes `key.set` here too.
  useChange(["lm_proxy", "api_keys"], () => (inflight.current === 0 ? load() : DEFER), { enabled: active, skipOwn: true });

  /** The field a write's own errors belong to (a write clears only those). */
  const fieldOf = (what: string): FieldErr["field"] => (what === "model" || what === "allow" ? what : null);
  /**
   * One write. It takes a load ticket (a poll answer still on its way is dropped) and a write ticket: only the newest
   * write's answer is applied, so a late answer from an older write (MCP, Load…) can't flip the switch back (W2/B6).
   * A dropped or failed answer is reconciled by one read once no write is in flight.
   */
  async function write(what: string, f: () => Promise<ProxyState | void>, onErr?: (e: FieldErr) => void) {
    seq.current += 1;
    const ticket = ++wseq.current;
    inflight.current += 1;
    setWriting((w) => new Set(w).add(what));
    setErr((e) => (e && e.field === fieldOf(what) ? null : e));
    try {
      const r = await f();
      if (!alive.current) return true;
      if (r) {
        if (ticket === wseq.current) setSt(r);
        else refresh.current = true;
      }
      return true;
    } catch (e) {
      if (!alive.current) return false;
      const i = errInfo(e);
      const fe = patchError(i.code, i.field, i.text);
      if (onErr) onErr(fe);
      else setErr(fe);
      refresh.current = true;
      return false;
    } finally {
      inflight.current -= 1;
      if (alive.current) {
        setWriting((w) => {
          const n = new Set(w);
          n.delete(what);
          return n;
        });
        if (inflight.current === 0 && refresh.current) {
          refresh.current = false;
          void load();
        }
      }
    }
  }
  const patch = (what: string, body: Parameters<typeof api.patchLmProxy>[0], onErr?: (e: FieldErr) => void) =>
    write(
      what,
      async () => {
        const r = await api.patchLmProxy(body);
        if (r.newKey && alive.current) {
          setNewKey(r.newKey);
          refresh.current = true; // created_at comes with the next read
        }
        return r.state;
      },
      onErr,
    );

  async function toggle(on: boolean) {
    if (!st) return;
    // W3: a Test still running belongs to the old state; its answer is dropped.
    tseq.current += 1;
    setTest(null);
    setSt((s) => (s ? { ...s, enabled: on } : s));
    const ok = await patch("toggle", { enabled: on });
    // W1 (QA): the shown-once key is dropped only once the switch-off is saved.
    if (ok && !on && alive.current) {
      setNewKey(null);
      setConfirmRotate(false);
      setConfirmAny(null);
      setAllowEdit(null);
    }
  }

  async function makeKey(rotate: boolean) {
    const ok = await write(rotate ? "rotate" : "create", async () => {
      const k = await api.rotateLmProxyKey();
      if (!alive.current) return;
      setNewKey(k.key);
      setConfirmRotate(false);
      setSt((s) => (s ? { ...s, key: { set: true, hint: k.key_hint, created_at: k.created_at } } : s));
      // S3: the key is made — a failing follow-up is not reported as a failed key.
      try {
        // A first key lets a "no key" listener start: apply the settings again (an empty PATCH re-applies).
        if (!rotate) return (await api.patchLmProxy({})).state;
        return await api.lmProxy();
      } catch (e) {
        if (!rotate && alive.current) setErr({ field: null, text: `The key is made, but the proxy didn't start again: ${errInfo(e).text}` });
        refresh.current = true;
        return;
      }
    });
    if (ok && rotate) later(() => rotateBtn.current?.focus());
  }
  /** W1: "Done — I've copied it" masks the shown-once key. */
  function doneKey() {
    setNewKey(null);
    later(() => rotateBtn.current?.focus());
  }

  async function runTest() {
    const my = ++tseq.current;
    setTest({ busy: true });
    try {
      const res = await api.testLmProxy();
      if (!alive.current || my !== tseq.current) return;
      setTest({ busy: false, res });
      if (res.upstream_ok) setModels(res.models);
      void load();
    } catch (e) {
      if (!alive.current || my !== tseq.current) return;
      setTest({ busy: false, err: errInfo(e).text });
    }
  }

  function chooseFixed() {
    setFixedLocal(true);
    if (!models.length && !test?.busy) void runTest();
    // 64h: without a model the server answers 422 model_required → "Pick the model to always use."
    void patch("model", { model_mode: "fixed" }, (e) => setErr(e));
  }

  /** The draft with the typed address added; a string when it is not an address. */
  function withInput(d: Draft): Draft | string {
    const v = d.input.trim();
    if (!v) return d;
    if (!isIpOrCidr(v)) return BAD_ADDR;
    return { ...d, list: d.list.includes(v) ? d.list : [...d.list, v], input: "" };
  }
  function addAllow() {
    if (!allowEdit || !allowEdit.input.trim()) return;
    const d = withInput(allowEdit);
    if (typeof d === "string") return setErr({ field: "allow", text: d });
    setErr(null);
    setAllowEdit(d);
  }
  async function saveAllow() {
    if (!allowEdit) return;
    // B2: an address typed but not yet added is added (or refused with words) — never dropped silently.
    const d = withInput(allowEdit);
    if (typeof d === "string") {
      setErr({ field: "allow", text: d });
      allowInput.current?.focus();
      return;
    }
    setAllowEdit(d);
    const ok = await patch("allow", { allow: d.list, allow_any: d.any });
    if (ok && alive.current) {
      setAllowEdit(null);
      later(() => editBtn.current?.focus());
    }
  }
  /**
   * W4: `limit` opens the editor limited to Home Assistant: Allow any off and only Home Assistant's own entries (its
   * listeners' allowlists, ranges included — the same set `allowLabel` calls "Home Assistant only"). Other entries go.
   */
  const openAllowEdit = (limit = false) => {
    if (!st) return;
    const list = limit ? [...new Set(haAddrs)] : st.allow;
    setErr(null);
    setAllowEdit({ list, input: "", any: limit ? false : st.allow_any, limit, from: { list: [...st.allow], any: st.allow_any } });
    setAllowNote(null);
    later(() => allowInput.current?.focus());
  };
  /** #69a: the allow-list changed elsewhere while the editor is open (your list is kept). */
  const allowClash = (() => {
    const f = allowEdit?.from;
    if (!allowEdit || !f || !st) return null;
    const sameList = (a: string[], b: string[]) => a.length === b.length && [...a].sort().join() === [...b].sort().join();
    const changed: string[] = [];
    const mine: string[] = [];
    if (!sameList(st.allow, f.list)) changed.push("Allowed addresses");
    if (st.allow_any !== f.any) changed.push("Allow any address");
    if (!changed.length) return null;
    if (!sameList(allowEdit.list, f.list) || allowEdit.input.trim()) mine.push("Allowed addresses");
    if (allowEdit.any !== f.any) mine.push("Allow any address");
    return { changed, overlap: changed.filter((c) => mine.includes(c)) };
  })();
  const reloadAllow = () => {
    if (!st) return;
    setAllowEdit({ list: [...st.allow], input: "", any: st.allow_any, from: { list: [...st.allow], any: st.allow_any } });
    setConfirmAny(null);
    setErr(null);
    setAllowNote(RELOADED_TEXT);
  };
  const cancelAllowEdit = () => {
    setAllowEdit(null);
    setConfirmAny(null);
    setErr(null);
    later(() => editBtn.current?.focus());
  };
  /** B3: Cancel / Escape on the strip's confirm puts focus back on "Allow any address…". */
  const closeStripAny = () => {
    setConfirmAny(null);
    later(() => anyBtn.current?.focus());
  };
  /** B4: the confirm stays open (with the reason above it) when the PATCH fails. */
  async function allowAnyNow() {
    const ok = await patch("allow", { allow_any: true });
    if (ok && alive.current) {
      setConfirmAny(null);
      later(() => editBtn.current?.focus());
    }
  }
  const closeEditAny = (yes: boolean) => {
    setConfirmAny(null);
    if (yes) setAllowEdit((d) => (d ? { ...d, any: true } : d));
    later(() => anyBox.current?.focus());
  };
  /** S4: the Network access buttons say why when they can't open it. */
  const netWhy = onNetwork ? networkWhy : (networkWhy ?? NO_NETWORK);
  const netBtn = (label: string) => (
    <>
      <button type="button" className="btn sm" disabled={!!netWhy} aria-describedby={netWhy ? `${uid}-netwhy` : undefined} onClick={() => onNetwork?.()}>{label}</button>
      {netWhy && <span className="lmp-netwhy" id={`${uid}-netwhy`}>{netWhy}</span>}
    </>
  );

  const head = (s: ProxyState | null) => {
    // S2: a neutral "Starting…" while the switch-on is being saved (not a red "Not listening" for a moment).
    const pill = s ? (s.enabled && busy("toggle") ? { tone: "neutral" as const, text: "Starting…" } : proxyPill(s)) : null;
    return (
      <div className="ch">
        <h2 id={`${uid}-h`}>LM Studio proxy</h2>
        <span className="note left">serves as LM Studio for Home Assistant and other apps</span>
        <span className="end">
          {pill && (
            <span className={`pill ${pill.tone}`}>
              {pill.tone === "bad" ? I.stop : <span className="dot" aria-hidden="true" />}
              {pill.text}
            </span>
          )}
          {s?.enabled && (
            <button type="button" className="btn sm" disabled={!!test?.busy} aria-busy={!!test?.busy} onClick={() => void runTest()}>
              {test?.busy ? "Testing…" : "Test"}
            </button>
          )}
          <span className="sw2">
            <input
              type="checkbox"
              checked={!!s?.enabled}
              disabled={!s || busy("toggle")}
              aria-label="LM Studio proxy on"
              onChange={(e) => void toggle(e.target.checked)}
            />
            <i />
          </span>
        </span>
      </div>
    );
  };

  // #71 S6: the proxy's own tile — its state and the real port (never a hard-coded 10320).
  useTileReport(
    "lm-proxy",
    !st
      ? loadErr
        ? loadErr.missing
          ? { tone: "off", word: "Not available" }
          : { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : {
          ...(!st.enabled
            ? { tone: "off" as const, word: "Off" }
            : busy("toggle")
              ? { tone: "busy" as const, word: "Starting…" }
              : st.state === "listening"
                ? { tone: "ok" as const, word: "Listening" }
                : { tone: "bad" as const, word: "Not listening" }),
          value: `port ${st.port}`,
        },
  );

  if (!st) {
    return (
      <section className="card ha" id="ha-proxy" aria-labelledby={`${uid}-h`}>
        {head(null)}
        {loadErr?.missing ? (
          <div className="hint" role="status">Not available in this app version. Update the app (make up) to use the LM Studio proxy.</div>
        ) : loadErr ? (
          <SysError onRetry={() => void load()}><b>Couldn't read the proxy.</b> {loadErr.text}</SysError>
        ) : (
          <SkeletonRows rows={3} label="Loading the LM Studio proxy…" />
        )}
      </section>
    );
  }

  // B4: an allowlist error from the strip (editor closed) shows here too.
  const errLine = err && err.field !== "model" && !(err.field === "allow" && allowEdit) && (
    <div className="ha-why red" role="alert">{I.stop}<span>{err.text}</span></div>
  );

  if (!st.enabled) {
    return (
      <section className="card ha" id="ha-proxy" aria-labelledby={`${uid}-h`}>
        {head(st)}
        {errLine && <div className="lmp-strips">{errLine}</div>}
        <div className="hint">Home Assistant talks to LM Studio through this app, so speech and chat take turns on the GPU. Off: Home Assistant calls LM Studio directly.</div>
      </section>
    );
  }

  const port = st.port;
  const localOnly = proxyLocalOnly(st);
  const url = haUrl(st, hostForHa);
  // S2: only when it differs from the Home Assistant URL (a url_hint without /v1 would print the same address twice)
  const otherUrl = (() => { const o = otherAppsUrl(url); return o && o !== url ? o : null; })();
  const lmHost = st.upstream.base_url;
  const fixed = st.model_mode === "fixed" || fixedLocal;
  const haAddr = haAddrs.find((a) => !a.includes("/") && !st.allow.includes(a)) ?? null;
  const counts = refusedCounts(st.counters);
  const reason = st.state === "error" && st.reason ? reasonStrip(st.reason, { port, host: st.bind }) : null;
  const tl = test?.res ? testLine(test.res, { port, fixedModel: st.model_mode === "fixed" ? st.model : null }) : null;
  const options = [...models];
  if (st.model && !options.includes(st.model)) options.unshift(st.model);
  const modelErr = err?.field === "model" ? err.text : null;
  const allowErr = err?.field === "allow" ? err.text : null;
  const openWording = (
    <a className="btn sm" href={WORDING}>Open Text model</a>
  );
  const allowLabel = st.allow_any
    ? "any address on your network"
    : st.allow.length && st.allow.every((a) => haAddrs.includes(a))
      ? "Home Assistant only"
      : st.allow.length
        ? "only these addresses"
        : "none";

  const strips: React.ReactNode[] = [];
  if (reason) {
    const act =
      reason.action === "retry" ? (
        <button type="button" className="btn sm" disabled={busy("retry")} onClick={() => void patch("retry", {})}>Try again</button>
      ) : reason.action === "wording" ? (
        openWording
      ) : reason.action === "network" ? (
        netBtn("Change…")
      ) : reason.action === "create_key" ? (
        <button type="button" className="btn sm" disabled={busy("create")} onClick={() => void makeKey(false)}>Create key</button>
      ) : (
        <>
          {haAddr ? (
            <button type="button" className="btn sm" disabled={busy("allow")} onClick={() => void patch("allow", { allow: [...st.allow, haAddr] })}>Add {haAddr}</button>
          ) : (
            <button type="button" className="btn sm" disabled={!!allowEdit} onClick={() => openAllowEdit()}>Add an address…</button>
          )}
          <button ref={anyBtn} type="button" className="btn sm ghost danger" aria-expanded={confirmAny === "strip"} disabled={busy("allow")} onClick={() => setConfirmAny("strip")}>Allow any address…</button>
        </>
      );
    strips.push(
      <Why key="reason" tone="red" icon={I.stop} actions={act}>
        <b>{reason.b}</b>
        {reason.rest}
      </Why>,
    );
  }
  if (confirmAny === "strip") {
    strips.push(<AnyConfirm key="any" id={`${uid}-any`} busy={busy("allow")} onCancel={closeStripAny} onYes={() => void allowAnyNow()} />);
  }
  if (st.warnings.includes("lan_open") && !reason) {
    strips.push(
      <Why key="lan" tone="red" icon={I.warn} actions={<button type="button" className="btn sm" disabled={!!allowEdit || busy("allow")} onClick={() => openAllowEdit(true)}>Limit to Home Assistant</button>}>
        <b>Any device on your network can use the proxy</b> and reach LM Studio through it.
      </Why>,
    );
  }
  if (counts) {
    strips.push(
      <Why key="refused" tone="amber" icon={I.warn}>
        <span className="lmp-count">
          {counts.unauthorized > 0 && <span><b>{counts.unauthorized} refused</b> · missing or wrong API key</span>}
          {counts.denied > 0 && <span><b>{counts.denied} blocked</b> · address not allowed</span>}
          {counts.busy > 0 && <span><b>{counts.busy} turned away</b> · {st.limits.max_concurrent} answers already running</span>}
          <span className="lmp-sub">since the app started · callers without the key aren't listed</span>
        </span>
      </Why>,
    );
  }
  if (st.warnings.includes("upstream_not_lmstudio")) {
    strips.push(
      <Why key="src" tone="amber" icon={I.warn} actions={openWording}>
        <b>The Text model uses another source now.</b> The proxy still sends Home Assistant to the saved LM Studio address{lmHost ? ` (${lmHost})` : ""}.
      </Why>,
    );
  }
  if (st.warnings.includes("upstream_has_credentials")) {
    strips.push(
      <Why key="cred" tone="amber" icon={I.warn} actions={openWording}>
        <b>The LM Studio address in the Text model has a user name and password in it.</b> The proxy leaves them out — use the LM Studio token instead.
      </Why>,
    );
  }
  if (localOnly) {
    strips.push(
      <Why key="local" tone="amber" icon={I.lock} actions={netBtn("Let Home Assistant reach this machine…")}>
        <b>Only this machine can reach port {port}.</b> Turn on Network access above so Home Assistant can connect.
      </Why>,
    );
  }

  const created = createdText(st.key.created_at);
  let keyRow: React.ReactNode;
  if (newKey) {
    keyRow = (
      <>
        <code className="lmp-key">{newKey}</code>
        <CopyButton text={newKey} label="Copy" icon={false} ariaLabel="Copy API key" />
        <button type="button" className="btn sm" onClick={doneKey}>Done — I've copied it</button>
        <button ref={rotateBtn} type="button" className="btn sm ghost" aria-expanded={confirmRotate} disabled={busy("rotate")} onClick={() => setConfirmRotate(true)}>Rotate key</button>
        <span className="lmp-once">{I.info}Shown once — copy it into Home Assistant now. After Done, or when you leave this tab, it is masked.</span>
      </>
    );
  } else if (st.key.set) {
    keyRow = (
      <>
        <code className="lmp-mask">{maskedKey(st.key.hint)}</code>
        <button ref={rotateBtn} type="button" className="btn sm ghost" aria-expanded={confirmRotate} disabled={busy("rotate")} onClick={() => setConfirmRotate(true)}>Rotate key</button>
        {created && <span className="sub">created {created}</span>}
      </>
    );
  } else {
    keyRow = (
      <>
        <span className="sub">No key yet</span>
        <button type="button" className="btn sm" disabled={busy("create")} onClick={() => void makeKey(false)}>Create key</button>
      </>
    );
  }

  return (
    <section className="card ha" id="ha-proxy" aria-labelledby={`${uid}-h`}>
      {head(st)}
      {/* B5 / S1: the live region is always there, so the result is announced when it arrives. */}
      <div className="lmp-live" role="status" aria-live="polite">
        {test && !test.busy && (test.res || test.err) && (
          <p className="wtest lmp-t">
            {tl ? (
              <>
                <span className={`tres ${tl.ok ? "ok" : "bad"}`}>{tl.ok ? I.tick : I.x}{tl.title}</span>
                <span>{tl.text}{tl.strong && <b>{tl.strong}</b>}{tl.after}</span>
                <span className="sp" />
                {tl.action === "wording" && openWording}
                {tl.action === "model" && (
                  <button type="button" className="btn sm" onClick={() => { setFixedLocal(true); modelSel.current?.focus(); later(() => modelSel.current?.focus()); }}>Pick a model</button>
                )}
              </>
            ) : (
              <>
                <span className="tres bad">{I.x}Test failed</span>
                <span>· couldn't run the test: {test.err}</span>
              </>
            )}
          </p>
        )}
      </div>
      {(strips.length > 0 || errLine) && <div className="lmp-strips">{errLine}{strips}</div>}
      <dl className="kv lmp-pkv">
        <dt>Port</dt>
        <dd>
          <span className="lmp-port">{port}</span>
          <span className="sub">fixed · outside the listener ports, never LM Studio's own</span>
        </dd>
        <dt>Allowed</dt>
        <dd>
          {allowEdit ? (
            <div className="lmp-allow">
              <ChangedElsewhere show={!!allowClash} changed={allowClash?.changed ?? []} overlap={allowClash?.overlap ?? []} onReload={reloadAllow} what="the allowed addresses" />
              {!allowClash && allowNote && <span className="smsg ok" role="status">{allowNote}</span>}
              <div className="ha-allow">
                {allowEdit.list.map((a) => (
                  <span className="chip" key={a}>
                    {a}
                    <button type="button" aria-label={`Remove ${a}`} onClick={() => setAllowEdit({ ...allowEdit, list: allowEdit.list.filter((x) => x !== a) })}>{I.x}</button>
                  </span>
                ))}
                <span className={`field${allowErr ? " bad" : ""}`}>
                  <input
                    ref={allowInput}
                    className="mono"
                    placeholder="IP or range, e.g. 192.168.1.0/24"
                    aria-label="Add an address"
                    aria-invalid={!!allowErr}
                    aria-describedby={`${uid}-allowh`}
                    value={allowEdit.input}
                    onChange={(e) => { setAllowEdit({ ...allowEdit, input: e.target.value }); if (allowErr) setErr(null); }}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addAllow(); } }}
                  />
                </span>
                <button type="button" className="btn sm" onClick={addAllow}>Add</button>
              </div>
              {allowEdit.limit && !allowEdit.any && !allowEdit.list.length && (
                <span className="lmp-ferr lmp-warn" role="status">{I.warn}Add Home Assistant's address — with none, the proxy stops listening.</span>
              )}
              {allowErr ? (
                <span className="lmp-ferr" role="alert" id={`${uid}-allowh`}>{I.warn}{allowErr}</span>
              ) : (
                <span className="sub" id={`${uid}-allowh`}>This machine is always allowed, so Test works.</span>
              )}
              <div className="ha-checks">
                <label className="chk any">
                  {/* W5 / B1: ticking it asks first, like the strip's "Allow any address…" and the listener form (56f). */}
                  <input
                    ref={anyBox}
                    type="checkbox"
                    checked={allowEdit.any}
                    aria-expanded={confirmAny === "edit"}
                    aria-label="Allow any address on my network"
                    aria-describedby={`${uid}-anyh`}
                    onChange={(e) => (e.target.checked ? setConfirmAny("edit") : setAllowEdit({ ...allowEdit, any: false }))}
                  />
                  <span>
                    {allowEdit.any ? <b>Allow any address on my network</b> : "Allow any address on my network"}
                    <small id={`${uid}-anyh`}>{allowEdit.any ? "Any device on your network can use the proxy and reach LM Studio through it." : "Only on a network you trust."}</small>
                  </span>
                </label>
              </div>
              {confirmAny === "edit" && <AnyConfirm id={`${uid}-anye`} onCancel={() => closeEditAny(false)} onYes={() => closeEditAny(true)} />}
              <div className="lmp-abtns">
                <button type="button" className="btn sm" onClick={cancelAllowEdit}>Cancel</button>
                <button type="button" className="btn sm primary" disabled={busy("allow") || confirmAny === "edit"} onClick={() => void saveAllow()}>{busy("allow") ? "Saving…" : "Save"}</button>
              </div>
            </div>
          ) : (
            <>
              {st.allow_any ? <span className="chip ha-any">Any address</span> : st.allow.map((a) => <span className="chip" key={a}>{a}</span>)}
              <span className="sub">{allowLabel}</span>
              <button ref={editBtn} type="button" className="btn sm ghost" disabled={busy("allow")} onClick={() => openAllowEdit()}>Edit</button>
            </>
          )}
        </dd>
        <dt>API key</dt>
        <dd>
          {keyRow}
          {/* API keys per client: the proxy takes any active key with the LM Studio proxy scope; Rotate here keeps
              rotating the original key. */}
          {/* #71: the link opens the API keys section itself (the page follows `hashchange`), no scroll hack. */}
          <a className="link lmp-keys" href={hrefFor.systemSection("api-keys")}>
            Manage proxy keys in System → Storage &amp; access → API keys
          </a>
          {confirmRotate && (
            <div
              className="confirm lmp-conf"
              role="alertdialog"
              aria-labelledby={`${uid}-rk`}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  setConfirmRotate(false);
                  setTimeout(() => rotateBtn.current?.focus(), 0);
                }
              }}
            >
              <p id={`${uid}-rk`}><b>Make a new key?</b> The old key stops working at once — Home Assistant gets “invalid API key” until you paste the new one.</p>
              <div className="cbtns">
                <button type="button" className="btn sm" autoFocus onClick={() => { setConfirmRotate(false); setTimeout(() => rotateBtn.current?.focus(), 0); }}>Cancel</button>
                <button type="button" className="btn sm dangerfill" disabled={busy("rotate")} onClick={() => void makeKey(true)}>Make a new key</button>
              </div>
            </div>
          )}
        </dd>
        <dt>LM Studio</dt>
        <dd>
          <span>Uses your LM Studio settings from System → Text model</span>
          <code className="lmp-ro">{lmHost ?? "not set"}</code>
          <a className="link" href={WORDING}>Open Text model</a>
          <span className="lmp-tokl">
            <span>Token: from System → Text model <b>{tokenText(st.upstream, test?.res?.auth)}</b></span>
            <span className="sub">Home Assistant's key is never sent to LM Studio.</span>
          </span>
        </dd>
        <dt>Model</dt>
        <dd className="lmp-model">
          <label className="radio">
            <input type="radio" name={`${uid}-pm`} checked={!fixed} disabled={busy("model")} onChange={() => { setFixedLocal(false); setErr(null); void patch("model", { model_mode: "passthrough" }); }} />
            <span>Use the model Home Assistant asks for</span>
          </label>
          <label className="radio">
            <input type="radio" name={`${uid}-pm`} checked={fixed} disabled={busy("model")} onChange={chooseFixed} />
            <span>Always use:</span>
          </label>
          <select
            ref={modelSel}
            className={`sel${modelErr ? " bad" : ""}`}
            aria-label="LM Studio model"
            aria-invalid={!!modelErr}
            aria-describedby={`${uid}-mh`}
            disabled={!fixed}
            value={st.model ?? ""}
            onChange={(e) => {
              const m = e.target.value;
              if (m) void patch("model", { model_mode: "fixed", model: m }, (fe) => setErr(fe)).then((ok) => ok && setFixedLocal(false));
            }}
          >
            {!st.model && <option value="">{fixed || options.length ? "Pick a model…" : "—"}</option>}
            {options.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
          {modelErr ? (
            <span className="lmp-ferr" role="alert" id={`${uid}-mh`}>{I.warn}{modelErr}</span>
          ) : (
            <span className="sub lmp-full" id={`${uid}-mh`}>
              {models.length ? "The list is LM Studio's own (refreshed by Test)." : "Press Test to load LM Studio's list."} Home Assistant still sees LM Studio's full list.
            </span>
          )}
        </dd>
        <dt>GPU</dt>
        <dd><span>Takes turns with the listeners (Smart): loads the model as soon as a transcript is ready, never unloads mid-answer.</span></dd>
        <Serves table={st.routes?.table} uid={uid} allowLoad={st.allow_load} />
        <dt><label htmlFor={`${uid}-load`}>Manage models</label></dt>
        <dd className="lmp-sw">
          <span className="sw2">
            <input id={`${uid}-load`} type="checkbox" checked={st.allow_load} disabled={busy("load")} aria-describedby={`${uid}-loadh`} onChange={(e) => { const v = e.target.checked; setSt((s) => (s ? { ...s, allow_load: v } : s)); void patch("load", { allow_load: v }); }} />
            <i />
          </span>
          <span><b>Let callers load, unload and download models</b></span>
          <span className="sub" id={`${uid}-loadh`}>Off: these are refused. A download uses disk space on LM Studio's machine. Nothing is unloaded mid-answer.</span>
        </dd>
        <dt><label htmlFor={`${uid}-mcp`}>MCP servers</label></dt>
        <dd className="lmp-sw">
          <span className="sw2">
            <input id={`${uid}-mcp`} type="checkbox" checked={st.allow_mcp} disabled={busy("mcp")} aria-describedby={`${uid}-mcph`} onChange={(e) => { const v = e.target.checked; setSt((s) => (s ? { ...s, allow_mcp: v } : s)); void patch("mcp", { allow_mcp: v }); }} />
            <i />
          </span>
          <span><b>Let Home Assistant use MCP servers</b></span>
          <span className="sub" id={`${uid}-mcph`}>Off: tools that point at outside servers are removed from requests. Home Assistant's own tools still work.</span>
        </dd>
      </dl>
      <div className="lmp-pfoot">
        <div>
          <div className="subh">In Home Assistant → Local LLMs → LM Studio service</div>
          <span className="lmp-be">In Home Assistant choose: <b>OpenAI Compatible 'Conversations' API</b></span>
          {url ? (
            <>
              <span className="ha-cp"><span className="lab">URL</span><code>{url}</code><CopyButton text={url} label="Copy" icon={false} ariaLabel="Copy URL" /></span>
              {otherUrl && (
                <>
                  <span className="ha-cp"><span className="lab">Other apps</span><code>{otherUrl}</code><CopyButton text={otherUrl} label="Copy" icon={false} ariaLabel="Copy the LM Studio address" /></span>
                  <span className="lmp-oth">Point any LM Studio or OpenAI client here (OpenAI clients add /v1). Same API key.</span>
                </>
              )}
            </>
          ) : (
            <span className="lmp-nourl">{noUrlText ?? "Turn on Network access first — until then only this machine can use the proxy."}</span>
          )}
          {newKey ? (
            <span className="ha-cp"><span className="lab">API key</span><code>{shortKey(newKey)}</code><CopyButton text={newKey} label="Copy" icon={false} ariaLabel="Copy API key" /></span>
          ) : st.key.set ? (
            <span className="ha-cp"><span className="lab">API key</span><code>the key you saved (ends {st.key.hint})</code></span>
          ) : (
            <span className="ha-cp"><span className="lab">API key</span><code>create a key first</code></span>
          )}
        </div>
        <div>
          <div className="subh">Recent requests</div>
          {st.recent.length ? (
            <div className="tw">
              <table className="dt lmp-rq">
                <thead>
                  <tr><th>Time</th><th>From</th><th>Request</th><th>Model</th><th className="num">First word</th><th className="num">Total</th><th>Result</th></tr>
                </thead>
                <tbody>
                  {st.recent.map((r, i) => {
                    const o = proxyOutcome(r, st.limits);
                    return (
                      <tr key={`${r.at}-${i}`}>
                        <td className="mono">{clockOf(r.at)}</td>
                        <td className="mono">{r.peer ?? "–"}</td>
                        <td>{routeLabel(r.route)}</td>
                        <td className="mono">{r.model || "–"}{r.model_from === "fixed" && <span className="tag lmp-fx">always use</span>}</td>
                        <td className="num mono" data-l="first word">{fmtMs(r.first_byte_ms)}</td>
                        <td className="num mono" data-l="total">{fmtMs(r.duration_ms)}</td>
                        <td className="lmp-res">
                          <span className={`tres ${o.ok ? "ok" : "bad"}`}>{o.text}</span>
                          {r.mcp_removed > 0 && <span className="tag lmp-mcp" title="An MCP tool pointing at an outside server was removed from this request">MCP tool removed</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="lmp-none">No requests yet. Home Assistant's turns show here.</div>
          )}
          <div className="hint" style={{ padding: "6px 0 0" }}>Last 20, memory only. What was said is never kept or logged.</div>
        </div>
      </div>
    </section>
  );
}
