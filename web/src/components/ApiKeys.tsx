/**
 * API keys per client (owner, 8 Nov; mockup waived): System → Storage & access → API keys, under the access password.
 *
 * Each app gets its own revocable key (`wak_…`, shown once at create and rotate) with one or more scopes: the
 * transcription API (`v1`), MCP (`mcp`) and the LM Studio proxy (`lm_proxy`). Two switches ask for a key on /v1 and
 * on MCP. Legacy rows (the env `API_KEY`, the proxy's original key) can be revoked and renamed only.
 *
 * Data: `/api/keys` (docs/API-CONTRACT.md "API keys per client"). #69: refetches on the `api_keys` topic; its own
 * writes apply the answer and skip their echo. The edit form keeps its draft when the same key changes elsewhere (#69a).
 * The shown-once key lives only in this component's state and is dropped when the Storage & access tab is left.
 *
 * P8.1 item 6 (#77-1 A / #77-2, owner-approved 11 Nov): `Pair Whisper Dictate` before Create key opens the pairing
 * code card (PairPanel; one panel at a time with the create form and the shown-once key); a key made by pairing
 * (`paired`) shows the device glyph, a `Paired` chip, the app version on its usage line and no Rotate.
 *
 * #95 (owner-approved 15 Dec): `iPhone share` opens the "Send from iPhone" steps (IphonePanel); Copy setup code makes
 * an upload-only key ("iPhone share", "iPhone share 2", …) and copies `<address>|<key>` for the iCloud shortcut. The
 * code lives only in the panel: "Copy again" while it is open, gone once it closes. Its row: phone glyph, Upload
 * only, no Rotate. Plain http only for now (Q1 B): no certificate step.
 */
import { useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { DEFER, PanelActive, useChange } from "../api/changes";
import { useStore } from "../api/store";
import type { ApiKey, ApiKeyRequire, ApiKeyScope, ApiKeysState } from "../api/types";
import { iphoneKeyName, isUploadKey, keyErrorText, legacyChip, maskedPrefix, nameError, normaliseKeys, NOT_AVAILABLE, revokedLine, SCOPE_CHOICE, SCOPE_LABEL, SCOPE_ORDER, sortKeys, usageLine } from "../lib/apiKeys";
import { RELOADED_TEXT, useRemoteDraft } from "../lib/remoteDraft";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { CopyButton } from "./ExportBar";
import { copyText } from "../lib/clipboard";
import { Icon } from "./Icons";
import { PairPanel } from "./PairPanel";
import { pairedAppWord } from "../lib/remoteServer";
import { SkeletonRows, SysEmpty, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

type Confirm = { kind: "rotate" | "revoke" | "purge"; id: string };
type Shown = { name: string; key: string; rotated: boolean };

const later = (fn: () => void) => setTimeout(fn, 0);
const focusId = (id: string) => later(() => document.getElementById(id)?.focus());

export function ApiKeysCard() {
  const uid = useId();
  const panel = useContext(PanelActive);
  const pwSet = useStore((s) => s.settings?.access_password_set === true);
  const [st, setSt] = useState<ApiKeysState | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const busyRef = useRef<string | null>(null);
  const inflight = useRef(0);
  const alive = useRef(true);
  const [creating, setCreating] = useState(false);
  /** #77-1: the pairing code card is open (its code lives only inside PairPanel). */
  const [pairing, setPairing] = useState(false);
  /** #95: the Send from iPhone steps are open (the setup code lives only inside IphonePanel). */
  const [iphone, setIphone] = useState(false);
  const [shown, setShown] = useState<Shown | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [rowErr, setRowErr] = useState<{ id: string; text: string } | null>(null);
  const [reqErr, setReqErr] = useState<string | null>(null);
  const newBox = useRef<HTMLDivElement>(null);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    inflight.current += 1;
    try {
      const s = normaliseKeys(await api.apiKeys());
      if (!alive.current) return;
      if (!s) {
        setLoadErr(NOT_AVAILABLE);
        return;
      }
      setSt(s);
      setLoadErr(null);
    } catch (e) {
      if (alive.current) setLoadErr(keyErrorText(e));
    } finally {
      inflight.current -= 1;
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // #69: a key made, rotated or revoked elsewhere (or the switches, or the minute's usage flush) re-reads the list.
  useChange("api_keys", () => (inflight.current > 0 || busyRef.current ? DEFER : load()), { skipOwn: true });

  // Leaving the tab masks the shown-once key (as the LM Studio proxy card does).
  useEffect(() => {
    if (!panel) {
      setShown(null);
      // #77-1: leaving the tab closes the code card; its unmount cancels the code (DELETE).
      setPairing(false);
      setIphone(false);
    }
  }, [panel]);

  /** One write at a time; the answer is applied by `apply`; the error goes to `onErr` in plain words. */
  async function write<T>(tag: string, fn: () => Promise<T>, apply: (v: T) => void, onErr: (t: string) => void): Promise<boolean> {
    if (busyRef.current) return false;
    busyRef.current = tag;
    setBusy(tag);
    try {
      const v = await fn();
      if (alive.current) apply(v);
      return true;
    } catch (e) {
      if (alive.current) onErr(keyErrorText(e));
      return false;
    } finally {
      busyRef.current = null;
      if (alive.current) setBusy(null);
    }
  }

  const upsert = (item: ApiKey) =>
    setSt((s) => (s ? { ...s, keys: s.keys.some((k) => k.id === item.id) ? s.keys.map((k) => (k.id === item.id ? item : k)) : [...s.keys, item] } : s));
  const drop = (id: string) => setSt((s) => (s ? { ...s, keys: s.keys.filter((k) => k.id !== id) } : s));
  const showKey = (v: Shown) => {
    setShown(v);
    later(() => newBox.current?.focus());
  };
  const btnId = (kind: string, id: string) => `${uid}-${kind}-${id}`;
  const closeConfirm = () => {
    if (confirm) focusId(btnId(confirm.kind, confirm.id));
    setConfirm(null);
  };

  async function create(name: string, scopes: ApiKeyScope[]): Promise<string | null> {
    let err: string | null = null;
    const ok = await write("create", () => api.createApiKey({ name, scopes }), (r) => {
      upsert(r.item);
      setCreating(false);
      showKey({ name: r.item.name, key: r.key, rotated: false });
    }, (t) => (err = t));
    return ok ? null : err;
  }

  async function doConfirm() {
    if (!confirm) return;
    const { kind, id } = confirm;
    setRowErr(null);
    const onErr = (text: string) => setRowErr({ id, text });
    if (kind === "rotate") {
      await write(`rotate:${id}`, () => api.rotateApiKey(id), (r) => {
        upsert(r.item);
        setConfirm(null);
        showKey({ name: r.item.name, key: r.key, rotated: true });
      }, onErr);
    } else if (kind === "revoke") {
      const ok = await write(`revoke:${id}`, () => api.revokeApiKey(id), (item) => {
        upsert(item);
        setConfirm(null);
        if (editing === id) setEditing(null);
      }, onErr);
      if (ok) focusId(btnId("purge", id));
    } else {
      const ok = await write(`purge:${id}`, () => api.purgeApiKey(id), () => {
        drop(id);
        setConfirm(null);
      }, onErr);
      if (ok) focusId(`${uid}-create`);
    }
  }

  async function save(id: string, patch: { name?: string; scopes?: ApiKeyScope[] }): Promise<string | null> {
    let err: string | null = null;
    const ok = await write(`edit:${id}`, () => api.patchApiKey(id, patch), (item) => {
      upsert(item);
      setEditing(null);
      focusId(btnId("edit", id));
    }, (t) => (err = t));
    return ok ? null : err;
  }

  async function setRequire(scope: "v1" | "mcp", on: boolean) {
    setReqErr(null);
    await write(`req:${scope}`, () => api.setKeyRequire({ [scope]: on }), (r) => {
      const s = normaliseKeys(r);
      if (s) setSt(s);
      else void load();
    }, setReqErr);
  }

  const keys = st ? sortKeys(st.keys) : [];
  const active = keys.filter((k) => !k.revoked_at);
  const full = !!st && st.keys.length >= st.limits.max_keys;
  const opens = (scope: ApiKeyScope) => active.some((k) => k.scopes.includes(scope));
  // #71-8/71-11: the tile — how many keys work, and whether /v1 asks for one.
  useTileReport(
    "api-keys",
    !st
      ? loadErr
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : { tone: "off", word: active.length ? `${active.length} active` : "No keys", value: `/v1 key ${st.require.v1.on ? "required" : "not required"}` },
  );
  const openCreate = () => {
    setCreating(true);
    setPairing(false);
    setIphone(false);
    setShown(null);
    later(() => document.getElementById(`${uid}-name`)?.focus());
  };

  const openPair = () => {
    if (pairing) {
      document.getElementById(`${uid}-pairp`)?.querySelector<HTMLElement>("[tabindex='-1']")?.focus();
      return;
    }
    setPairing(true);
    setIphone(false);
    setCreating(false);
    setShown(null);
  };
  const openIphone = () => {
    setIphone(true);
    setPairing(false);
    setCreating(false);
    setShown(null);
  };
  const closeIphone = () => {
    setIphone(false);
    focusId(`${uid}-iphone`);
  };
  /** #95: the upload-only key for the shortcut; the key itself goes to the panel only, never to `shown`. */
  async function createUpload(): Promise<{ key: string } | { err: string }> {
    let out: { key: string } | { err: string } = { err: "" };
    await write("create", () => api.createApiKey({ name: iphoneKeyName(st?.keys.map((k) => k.name) ?? []), scopes: ["upload"] }), (r) => {
      upsert(r.item);
      out = { key: r.key };
    }, (t) => (out = { err: t }));
    return out;
  }
  const closePair = () => {
    setPairing(false);
    // S3: after a pair the list may be full (both buttons disabled): fall back to Create key, then the heading.
    later(() => {
      const next = [`${uid}-pair`, `${uid}-create`]
        .map((id) => document.getElementById(id) as HTMLButtonElement | null)
        .find((b) => b && !b.disabled);
      (next ?? document.getElementById(`${uid}-h`))?.focus();
    });
  };

  return (
    <section className="card ak" id="api-keys" aria-labelledby={`${uid}-h`}>
      <div className="ch">
        <h2 id={`${uid}-h`} tabIndex={-1}>API keys</h2>
        {st && <span className="note left">{active.length} active</span>}
        <span className="end">
          {/* #77-1 A: the one code works for the Mac and the Linux Whisper Dictate; other apps keep using Create key. */}
          <button
            id={`${uid}-pair`}
            type="button"
            className="btn sm"
            aria-expanded={pairing}
            aria-controls={pairing ? `${uid}-pairp` : undefined}
            disabled={!st || full}
            title={full ? "Delete revoked keys to make room" : undefined}
            onClick={openPair}
          >
            <Icon name="device" />Pair Whisper Dictate
          </button>
          <button
            id={`${uid}-iphone`}
            type="button"
            className="btn sm"
            aria-expanded={iphone}
            aria-controls={iphone ? `${uid}-iphonep` : undefined}
            disabled={!st || full}
            title={full ? "Delete revoked keys to make room" : undefined}
            onClick={openIphone}
          >
            <Icon name="phone" />iPhone share
          </button>
          <button
            id={`${uid}-create`}
            type="button"
            className="btn sm"
            aria-expanded={creating}
            aria-controls={creating ? `${uid}-form` : undefined}
            disabled={!st || full || creating}
            title={full ? "Delete revoked keys to make room" : undefined}
            onClick={openCreate}
          >
            Create key
          </button>
        </span>
      </div>

      {!st && !loadErr && <SkeletonRows rows={3} label="Loading API keys…" />}
      {loadErr && <SysError onRetry={() => void load()}>{st ? `Couldn't refresh the keys: ${loadErr}` : loadErr}</SysError>}

      {st && (
        <>
          <p className="ak-lead">Give each app its own key, so you can revoke one without touching the others. The console itself never needs a key.</p>
          {full && <p className="ak-warn" role="status">You have {st.limits.max_keys} keys, the most allowed. Delete revoked keys to make room.</p>}

          {pairing && (
            <div id={`${uid}-pairp`}>
              <PairPanel
                maxKeys={st.limits.max_keys}
                keyName={(id) => st.keys.find((k) => k.id === id)?.name ?? null}
                onPaired={() => void load()}
                onClose={closePair}
              />
            </div>
          )}

          {iphone && <IphonePanel id={`${uid}-iphonep`} busy={busy === "create"} onCreate={createUpload} onClose={closeIphone} />}

          {shown && (
            <div className="ak-new" ref={newBox} tabIndex={-1} role="group" aria-labelledby={`${uid}-newh`}>
              <div className="ak-newh">
                <b id={`${uid}-newh`}>{shown.rotated ? "New key for" : "Key for"} “{shown.name}”</b>
                <span className="end">
                  <CopyButton text={shown.key} label="Copy" />
                  <button type="button" className="btn sm ghost" onClick={() => { setShown(null); focusId(`${uid}-create`); }}>Done</button>
                </span>
              </div>
              <code className="ak-secret">{shown.key}</code>
              <p className="ak-once">Shown once. Store it in the client now.{shown.rotated ? " The old key has stopped working." : ""}</p>
            </div>
          )}

          {creating && (
            <CreateForm
              id={`${uid}-form`}
              nameId={`${uid}-name`}
              max={st.limits.max_name}
              busy={busy === "create"}
              onCancel={() => { setCreating(false); focusId(`${uid}-create`); }}
              onCreate={create}
            />
          )}

          <div className="ak-req">
            <RequireSwitch
              label="Require a key on the transcription API (/v1)"
              state={st.require.v1}
              busy={busy === "req:v1"}
              onChange={(on) => void setRequire("v1", on)}
              hint={st.require.v1.source === "env" ? "On because API_KEY is set in .env; turning it off here overrides it." : null}
              warn={st.require.v1.on && !opens("v1") ? "No active key opens /v1 yet: create one, or apps need the access password." : null}
            />
            <RequireSwitch
              label="Require a key for MCP"
              state={st.require.mcp}
              busy={busy === "req:mcp"}
              onChange={(on) => void setRequire("mcp", on)}
              hint={null}
              warn={st.require.mcp.on && !opens("mcp") ? "No active key opens MCP yet: create one, or apps need the access password." : null}
            />
            <p className="ak-reqh">{requireHint(st.require.v1, st.require.mcp, pwSet)}</p>
            {/* Owner, 9 Nov (review C1 accepted as is): without a console password the keys only guard against apps, not people. */}
            {!pwSet && <p className="ak-reqh ak-nopw" role="note">{NO_PASSWORD_LINE}</p>}
            {reqErr && <p className="ak-err" role="alert">{reqErr}</p>}
          </div>

          {keys.length === 0 ? (
            !creating && (
              <SysEmpty title="No keys yet" action={<button type="button" className="btn sm primary" disabled={full} onClick={openCreate}>Create key</button>}>
                Create one for each app that calls this machine (Home Assistant, a script, an MCP client).
              </SysEmpty>
            )
          ) : (
            <ul className="ak-list" aria-label="API keys">
              {keys.map((k) => (
                <KeyRow
                  key={k.id}
                  k={k}
                  btnId={btnId}
                  busy={busy}
                  confirm={confirm?.id === k.id ? confirm.kind : null}
                  err={rowErr?.id === k.id ? rowErr.text : null}
                  onAsk={(kind) => { setRowErr(null); setEditing(null); setConfirm({ kind, id: k.id }); }}
                  onCancel={closeConfirm}
                  onYes={() => void doConfirm()}
                  onEdit={() => { setRowErr(null); setConfirm(null); setEditing(k.id); }}
                  editing={editing === k.id}
                  editForm={
                    editing === k.id ? (
                      <EditForm
                        uid={`${uid}-ed-${k.id}`}
                        row={st.keys.find((x) => x.id === k.id) ?? null}
                        max={st.limits.max_name}
                        busy={busy === `edit:${k.id}`}
                        onSave={(p) => save(k.id, p)}
                        onClose={() => { setEditing(null); focusId(btnId("edit", k.id)); }}
                      />
                    ) : null
                  }
                />
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

/** Owner decision (9 Nov): shown, always visible, while no console password is set. */
export const NO_PASSWORD_LINE =
  "Keys only protect the API when a console password is set — without one, anyone on your network can open this page and manage keys.";

/** The sentence under the two switches. */
export function requireHint(v1: ApiKeyRequire, mcp: ApiKeyRequire, pwSet: boolean): string {
  if (v1.on || mcp.on) {
    // Contract: while only the env API_KEY asks for a key and no password is set, even loopback needs the key.
    if (v1.on && v1.source === "env" && !pwSet) return "The access password always still works. While only API_KEY in .env asks for a key, this computer needs one too.";
    return "The access password always still works, and this computer (loopback) is trusted.";
  }
  return pwSet
    ? "Both off: the access password is set, so apps on the network still need it or a key."
    : "Both off: apps that can reach this machine use /v1 and MCP without a key.";
}

function RequireSwitch({ label, state, busy, onChange, hint, warn }: { label: string; state: ApiKeyRequire; busy: boolean; onChange: (on: boolean) => void; hint: string | null; warn: string | null }) {
  const id = useId();
  return (
    <div className="ak-sw">
      <button
        type="button"
        role="switch"
        aria-checked={state.on}
        aria-describedby={hint || warn ? `${id}-d` : undefined}
        className={`lswitch${state.on ? " on" : ""}`}
        disabled={busy}
        onClick={() => onChange(!state.on)}
      >
        <span className="ltrack" aria-hidden="true"><i /></span>
        <span className="ak-swl">{label}</span>
      </button>
      {(hint || warn) && (
        <span className="ak-swd" id={`${id}-d`}>
          {hint && <span className="sub">{hint}</span>}
          {warn && <span className="ak-amber">{warn}</span>}
        </span>
      )}
    </div>
  );
}

function ScopeBoxes({ value, onChange, disabled, legendId }: { value: ApiKeyScope[]; onChange: (v: ApiKeyScope[]) => void; disabled?: boolean; legendId: string }) {
  return (
    <fieldset className="ak-scopes" aria-labelledby={legendId} disabled={disabled}>
      <legend id={legendId} className="ak-lab">Opens</legend>
      {SCOPE_ORDER.map((s) => (
        <label className="chk ak-chk" key={s}>
          <input
            type="checkbox"
            checked={value.includes(s)}
            onChange={(e) => onChange(e.target.checked ? SCOPE_ORDER.filter((x) => x === s || value.includes(x)) : value.filter((x) => x !== s))}
          />
          <span>{SCOPE_CHOICE[s].label} <span className="sub">· {SCOPE_CHOICE[s].hint}</span></span>
        </label>
      ))}
    </fieldset>
  );
}

function CreateForm({ id, nameId, max, busy, onCancel, onCreate }: { id: string; nameId: string; max: number; busy: boolean; onCancel: () => void; onCreate: (name: string, scopes: ApiKeyScope[]) => Promise<string | null> }) {
  // The draft is this form's own state: a list refresh from elsewhere never resets it.
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<ApiKeyScope[]>(["v1"]);
  const [err, setErr] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const bad = nameError(name, max) ?? (scopes.length ? null : "Pick at least one place the key opens.");
    if (bad) return setErr(bad);
    setErr(null);
    setErr(await onCreate(name.trim(), scopes));
  }
  return (
    <form className="ak-form" id={id} onSubmit={submit} noValidate aria-labelledby={`${id}-t`} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <div className="ak-formh">
        <b id={`${id}-t`}>New key</b>
        <span className="end">
          <button type="button" className="btn sm" onClick={onCancel}>Cancel</button>
          <button type="submit" className="btn sm primary" disabled={busy}>{busy ? "Creating…" : "Create"}</button>
        </span>
      </div>
      <label className="ak-lab" htmlFor={nameId}>Name</label>
      <span className="field">
        <input id={nameId} type="text" value={name} maxLength={max} autoComplete="off" spellCheck={false} placeholder="e.g. Home Assistant, Hermes, laptop script"
          aria-invalid={!!err && !!nameError(name, max)} aria-describedby={err ? `${id}-e` : undefined}
          onChange={(e) => { setName(e.target.value); setErr(null); }} />
      </span>
      <ScopeBoxes value={scopes} onChange={(v) => { setScopes(v); setErr(null); }} legendId={`${id}-sc`} />
      {err && <p className="ak-err" id={`${id}-e`} role="alert">{err}</p>}
    </form>
  );
}

const EDIT_FIELDS = { name: "Name", scopes: "Opens" };

function EditForm({ uid, row, max, busy, onSave, onClose }: { uid: string; row: ApiKey | null; max: number; busy: boolean; onSave: (p: { name?: string; scopes?: ApiKeyScope[] }) => Promise<string | null>; onClose: () => void }) {
  const [name, setName] = useState(row?.name ?? "");
  const [scopes, setScopes] = useState<ApiKeyScope[]>(row?.scopes ?? []);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const patchFrom = (b: ApiKey | null) => {
    const p: { name?: string; scopes?: ApiKeyScope[] } = {};
    if (!b) return p;
    if (name.trim() !== b.name) p.name = name.trim();
    if (!b.legacy && !isUploadKey(b) && scopes.join(",") !== b.scopes.join(",")) p.scopes = scopes;
    return p;
  };
  // #69a: a clean form follows the key; a dirty one keeps your draft and says what changed elsewhere.
  const rd = useRemoteDraft<ApiKey>(row, (b) => Object.keys(patchFrom(b)).length > 0, { fields: EDIT_FIELDS, edited: (b: ApiKey) => Object.keys(patchFrom(b)), removable: true });
  const base = rd.base;
  useEffect(() => {
    if (!base) return;
    setName(base.name);
    setScopes(base.scopes);
  }, [base]);
  const patch = patchFrom(base);
  const dirty = Object.keys(patch).length > 0;
  const legacy = !!base?.legacy;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (rd.removed) return;
    const bad = nameError(name, max) ?? (scopes.length ? null : "Pick at least one place the key opens.");
    if (bad) return setErr(bad);
    if (!dirty) return onClose();
    setErr(null);
    setMsg(null);
    setErr(await onSave(patch));
  }
  return (
    <form className="ak-form ak-edit" onSubmit={submit} noValidate aria-labelledby={`${uid}-t`} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="ak-formh">
        <b id={`${uid}-t`}>Edit key</b>
        <span className="end">
          {msg && <span className="smsg ok" role="status">{msg}</span>}
          <button type="button" className="btn sm" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn sm primary" disabled={busy || rd.removed || !dirty}>{busy ? "Saving…" : "Save"}</button>
        </span>
      </div>
      <ChangedElsewhere
        show={rd.removed || rd.changed.length > 0}
        changed={rd.changed}
        overlap={rd.overlap}
        removed={rd.removed}
        removedText="This key was deleted, so it can't be saved."
        onReload={() => { rd.reload(); setMsg(RELOADED_TEXT); setErr(null); }}
        onClose={onClose}
        what="this key"
        noun="fields"
        thing="key"
      />
      <label className="ak-lab" htmlFor={`${uid}-n`}>Name</label>
      <span className="field">
        <input id={`${uid}-n`} type="text" value={name} maxLength={max} autoComplete="off" spellCheck={false} autoFocus
          aria-describedby={err ? `${uid}-e` : undefined}
          onChange={(e) => { setName(e.target.value); setErr(null); setMsg(null); }} />
      </span>
      {/* #95: an iPhone share key only ever uploads; Edit renames it. */}
      {!(base && isUploadKey(base)) && <ScopeBoxes value={scopes} onChange={(v) => { setScopes(v); setErr(null); setMsg(null); }} disabled={legacy} legendId={`${uid}-sc`} />}
      {legacy && <p className="sub ak-note">An original key keeps its scope. To change it, create a new key, then revoke this one.</p>}
      {err && <p className="ak-err" id={`${uid}-e`} role="alert">{err}</p>}
    </form>
  );
}

function KeyRow({
  k, btnId, busy, confirm, err, onAsk, onCancel, onYes, onEdit, editing, editForm,
}: {
  k: ApiKey;
  btnId: (kind: string, id: string) => string;
  busy: string | null;
  confirm: Confirm["kind"] | null;
  err: string | null;
  onAsk: (kind: Confirm["kind"]) => void;
  onCancel: () => void;
  onYes: () => void;
  onEdit: () => void;
  editing: boolean;
  editForm: React.ReactNode;
}) {
  const chip = legacyChip(k);
  const revoked = !!k.revoked_at;
  const cid = btnId("confirm", k.id);
  const working = busy === `${confirm}:${k.id}`;
  const paired = k.paired ?? null;
  const upload = isUploadKey(k);
  const text =
    confirm === "revoke"
      ? paired
        ? `Revoke '${k.name}'? That device stops dictating to this machine at once; pair it again to undo.`
        : upload ? `Revoke '${k.name}'? The shortcut stops sending at once; set it up again to undo.`
        : `Revoke '${k.name}'? Apps using it get 401 at once.`
      : confirm === "rotate" ? `Rotate '${k.name}'? The old key stops working at once; you'll see the new one once.`
        : `Delete '${k.name}' for good? Its usage counts go too.`;
  const yes = confirm === "revoke" ? (working ? "Revoking…" : "Revoke") : confirm === "rotate" ? (working ? "Rotating…" : "Rotate") : working ? "Deleting…" : "Delete";
  return (
    <li className={`ak-row${revoked ? " revoked" : ""}`} aria-label={`${k.name}${revoked ? " (revoked)" : ""}`}>
      <div className="ak-top">
        <div className="ak-main">
          <div className="ak-l1">
            {paired && <span className="ak-dev"><Icon name="device" /></span>}
            {upload && <span className="ak-dev"><Icon name="phone" /></span>}
            <b className="ak-name">{k.name}</b>
            {chip && <span className="ak-legacy">{chip}</span>}
            {!k.legacy && <code className="ak-prefix">{maskedPrefix(k.prefix)}</code>}
          </div>
          {/* #77-2: the Paired chip sits after the scope chips, outside the "Opens" group (it is not a scope). */}
          <div className="ak-l2w">
            <div className="ak-l2" aria-label="Opens">
              {k.scopes.map((s) => <span className="ak-scope" key={s}>{SCOPE_LABEL[s] ?? s}</span>)}
            </div>
            {paired && <span className="ak-paired" title="Made by pairing: the device received the key, nobody saw it">Paired</span>}
          </div>
          <div className="ak-l3">{revoked ? revokedLine(k.revoked_at!) : paired ? `${usageLine(k)} · ${pairedAppWord(paired)}` : usageLine(k)}</div>
        </div>
        <div className="ak-acts">
          {!revoked && (
            <>
              <button id={btnId("edit", k.id)} type="button" className="btn sm ghost" aria-label={`Edit ${k.name}`} aria-expanded={editing} disabled={!!busy} onClick={onEdit}>Edit</button>
              {/* #77-2: a paired device can't receive a rotated key — pair it again instead (no Rotate). */}
              {/* #95: neither can the iPhone shortcut — set it up again instead. */}
              {!k.legacy && !paired && !upload && (
                <button id={btnId("rotate", k.id)} type="button" className="btn sm" aria-label={`Rotate ${k.name}`} aria-expanded={confirm === "rotate"} disabled={!!busy} onClick={() => onAsk("rotate")}>Rotate</button>
              )}
              <button id={btnId("revoke", k.id)} type="button" className="btn sm ghost danger" aria-label={`Revoke ${k.name}`} aria-expanded={confirm === "revoke"} disabled={!!busy} onClick={() => onAsk("revoke")}>Revoke</button>
            </>
          )}
          {revoked && !k.legacy && (
            <button id={btnId("purge", k.id)} type="button" className="btn sm ghost danger" aria-label={`Delete ${k.name}`} aria-expanded={confirm === "purge"} disabled={!!busy} onClick={() => onAsk("purge")}>Delete</button>
          )}
        </div>
      </div>
      {k.legacy && !revoked && <p className="ak-note sub">Made before API keys: it can't be rotated. Create a new key, then revoke this one.</p>}
      {k.legacy && revoked && <p className="ak-note sub">Stays listed: an original key can't be deleted.</p>}
      {confirm && (
        <div
          className="confirm ak-conf"
          role="alertdialog"
          aria-labelledby={cid}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              onCancel();
            }
          }}
        >
          <p id={cid}>{text}</p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={onCancel}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={working} onClick={onYes}>{yes}</button>
          </div>
        </div>
      )}
      {err && <p className="ak-err" role="alert">{err}</p>}
      {editForm}
    </li>
  );
}

/** #95: set this to the owner's published iCloud link. */
// shortcut: placeholder until the owner publishes the iCloud shortcut, replace with his link
const IPHONE_SHORTCUT_URL = "";

const LOOPBACK = /^(localhost|127\.\d+\.\d+\.\d+|\[::1\])$/i;

/** #95-1: the inline "Send from iPhone" steps (prototype changes/95-iphone-share.js). */
function IphonePanel({ id, busy, onCreate, onClose }: { id: string; busy: boolean; onCreate: () => Promise<{ key: string } | { err: string }>; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [code, setCode] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // Plain http on the LAN (owner Q1 B): the code carries this page's own address, which the iPhone reaches too.
  const origin = location.origin;
  const http = location.protocol === "http:";
  const loop = LOOPBACK.test(location.hostname);
  useEffect(() => box.current?.focus(), []);

  async function copySetup() {
    setErr(null);
    const r = await onCreate();
    if ("err" in r) return setErr(r.err);
    const c = `${origin}|${r.key}`;
    setCode(c);
    setCopied(await copyText(c));
  }
  const again = async () => code && setCopied(await copyText(code));

  const head = (title: string, right: React.ReactNode) => (
    <div className="akp-h">
      <b><Icon name="phone" /><span id={`${id}-t`}>{title}</span></b>
      <span className="end">{right}</span>
    </div>
  );
  const keyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      onClose();
    }
  };
  if (loop) {
    return (
      <div className="akp bad" id={id} ref={box} tabIndex={-1} role="alert" onKeyDown={keyDown}>
        {head("Open this page by its network address first", <button type="button" className="btn sm ghost" onClick={onClose}>Close</button>)}
        <p className="akp-msg">This page is open as <code>{location.hostname}</code>, so the iPhone couldn&apos;t use the address. Open it by this machine&apos;s network address (its IP or name, as the iPhone reaches it), then set up iPhone share.</p>
      </div>
    );
  }
  const steps: { ok?: boolean; title: string; sub: React.ReactNode; extra?: React.ReactNode; act?: React.ReactNode }[] = [
    {
      title: "Copy the setup code",
      ok: !!code,
      sub: code
        ? copied ? "Copied. Shown once — the shortcut keeps it." : "Couldn’t copy. Press Copy again, or select the code."
        : "Makes an upload-only key named “iPhone share”.",
      extra: code ? <code className="ak-secret" aria-label="Setup code">{code}</code> : null,
      act: (
        // Not `disabled` while busy: that would drop focus to the page (the card's write() already refuses a second click).
        <button type="button" className={`btn sm${code ? "" : " primary"}`} aria-disabled={busy || undefined} onClick={() => void (code ? again() : copySetup())}>
          <Icon name={code ? "check" : "copy"} />{code ? "Copy again" : busy ? "Making the key…" : "Copy setup code"}
        </button>
      ),
    },
    {
      title: "Add the shortcut",
      sub: <>When it asks for <b>Setup code</b>, paste.{IPHONE_SHORTCUT_URL ? "" : " Link coming soon."}</>,
      act: IPHONE_SHORTCUT_URL ? (
        <a className={`btn sm${code ? " primary" : ""}`} href={IPHONE_SHORTCUT_URL} target="_blank" rel="noopener noreferrer"><Icon name="ext" />Add the shortcut</a>
      ) : (
        <button type="button" className="btn sm" disabled><Icon name="ext" />Add the shortcut</button>
      ),
    },
    { title: "Share a file", sub: <>In Voice Memos, Files or Photos: Share → <b>Send to Whisper</b>. It shows up in History.</> },
  ];
  return (
    <div className="akp" id={id} ref={box} tabIndex={-1} role="group" aria-labelledby={`${id}-t`} onKeyDown={keyDown}>
      {head("Send from iPhone", code ? <button type="button" className="btn sm" onClick={onClose}>Done</button> : <button type="button" className="btn sm ghost" onClick={onClose}>Close</button>)}
      <p className="akq-where">Do these steps on the iPhone, in Safari, at <code>{origin}</code>.</p>
      <ol className="akq-steps" aria-label="Setup steps">
        {/* Owner Q1 B: no certificate step for now; on plain http it is this amber line (on https it is left out). */}
        {http && (
          <li>
            <span className="akq-n" aria-hidden="true">1</span>
            <span className="akq-t"><b>No certificate — plain http</b><span className="akp-amber"><Icon name="alert" />Your recordings travel unencrypted on this network. Run <code>make tls</code> for HTTPS.</span></span>
          </li>
        )}
        {steps.map((s, i) => (
          <li key={s.title} className={s.ok ? "ok" : undefined}>
            <span className="akq-n" aria-hidden="true">{s.ok ? "✓" : i + (http ? 2 : 1)}</span>
            <span className="akq-t"><b>{s.title}</b><span className="sub">{s.sub}</span>{s.extra}</span>
            {s.act && <span className="akq-a">{s.act}</span>}
          </li>
        ))}
      </ol>
      {err && <p className="ak-err" role="alert">{err}</p>}
      <span className="sr" role="status" aria-live="polite">{copied ? "Setup code copied" : ""}</span>
    </div>
  );
}
