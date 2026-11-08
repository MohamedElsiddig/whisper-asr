/**
 * GS-7 (design #58e, approved 2026-10-29): **GPU sharing** on the Wording card's LM Studio panel. It replaces the
 * #54 "Unload Whisper while cleaning up" switch in the same `.p44tick` slot: Off · Smart · Always swap (the one app
 * setting, `gpu_share_policy`), the memory-domain line with `Change`, `Models we may unload`, `Loaded in LM Studio
 * now` with Unload / Force unload (the approved 56d4 confirm) and the last three decisions (#56i wording).
 *
 * Bug batch (31 Oct, owner Q5 — mockup waived): "Models we may unload" became the idle rule — any idle model may
 * be unloaded except the ones the owner protects (`rule`, `protected`); a saved explicit list (`allow_list`) is
 * shown read-only with a way back to the idle rule. BUG-12: "Share memory with" offers the backend's
 * `worker_options` (never an offline worker, never "This Mac" on Linux) and says "same machine" only when detected.
 *
 * Reads `GET /api/gpu-share` and `GET /api/gpu-share/lmstudio` once on mount (the worker's /health and LM Studio's
 * list — never a model call). Writes are `PUT /api/gpu-share` (policy, rule, protected, worker) and the unload POST.
 * Shown by the card under the same conditions as the old switch (LM Studio running, 0.4.0+, worker online).
 */
import { DEFER, useChange } from "../api/changes";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import type { GpuShareLmModel, GpuSharePatch, GpuSharePolicy, GpuShareState, WorkerInfo } from "../api/types";
import { useHostPlatform } from "../lib/platform";
import {
  ALLOW_LIST_LEAD,
  AUTO_OPTION,
  FOOTER,
  GPU_INTRO,
  HINT_ORDER,
  IDLE_RULE_LINE,
  NONE_WORKER_OPTION,
  OURS_LINE,
  PROTECT_LABEL,
  PROTECT_WAIT,
  PROTECTED_MAX,
  SWITCH_RULE,
  WORKER_HINT,
  POLICIES,
  answering,
  clock,
  eventLine,
  freeLine,
  normaliseLm,
  normaliseShare,
  sizeLabel,
  smallCard,
  taskLabel,
  unloadChoices,
  workerChoices,
  workerOption,
  workerStateLine,
} from "../lib/gpuShare";
import { ProtectPicker } from "./ProtectPicker";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const Info = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="8.6" fill="none" stroke="currentColor" strokeWidth="2" />
    <path d="M12 11v5.2M12 7.6v.2" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
  </svg>
);

const Close = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
  </svg>
);

type Confirm = { instance: string; model: string; busy: boolean };

export function GpuSharing() {
  const [share, setShare] = useState<GpuShareState | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [lm, setLm] = useState<GpuShareLmModel[] | null>(null);
  const [lmErr, setLmErr] = useState<{ code: string | null; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState("");
  const [changing, setChanging] = useState(false);
  const [workers, setWorkers] = useState<WorkerInfo[] | null>(null);
  const storeWorkers = useStore((s) => s.workers);
  /** Review W5: every instance with an unload in flight (two rows can be unloaded at once). */
  const [acting, setActing] = useState<ReadonlySet<string>>(new Set());
  /** Review W4: where focus goes once the list is read again after an unload (the next row, else the policy). */
  const focusAfter = useRef<number | null>(null);
  const [rowErr, setRowErr] = useState<{ instance: string; text: string } | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  /** 63a: the inline "How this works" panel under "Share memory with". */
  const [howOpen, setHowOpen] = useState(false);
  const howBtn = useRef<HTMLButtonElement>(null);
  const alive = useRef(true);
  const forceBtns = useRef<Record<string, HTMLButtonElement | null>>({});
  const changeBtn = useRef<HTMLButtonElement>(null);
  const unloadBtns = useRef<Record<string, HTMLButtonElement | null>>({});
  const groupRef = useRef<HTMLDivElement>(null);
  const platform = useHostPlatform();
  /** Review S4: only the newest LM Studio read may land (an unload's re-read can overtake the mount read). */
  const lmTicket = useRef(0);
  /** Writes run one at a time; only the newest answer may settle (a slow PUT must not undo a newer pick). */
  const ticket = useRef(0);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const loadShare = useCallback(async () => {
    try {
      const s = normaliseShare(await api.gpuShare());
      if (!alive.current) return;
      if (!s) throw new Error("the answer was not the GPU sharing state");
      setShare(s);
      setLoadErr("");
    } catch (e) {
      if (alive.current) setLoadErr(errText(e));
    }
  }, []);

  const loadLm = useCallback(async () => {
    const t = ++lmTicket.current;
    try {
      const rows = normaliseLm(await api.gpuShareLmStudio());
      if (!alive.current || t !== lmTicket.current) return;
      setLm(rows);
      setLmErr(null);
    } catch (e) {
      if (!alive.current || t !== lmTicket.current) return;
      const body = e instanceof ApiError && e.body && typeof e.body === "object" ? (e.body as Record<string, unknown>) : null;
      setLmErr({ code: typeof body?.code === "string" ? body.code : null, text: errText(e) });
    }
  }, []);

  useEffect(() => {
    void loadShare();
    void loadLm();
  }, [loadShare, loadLm]);
  // #69: the policy, the worker or the keep-list changed elsewhere, or an eviction happened (the LM Studio list moves
  // with it). Writes save on change here (no draft), so a fresh read never overwrites an edit; a write in flight wins.
  useChange("gpu_share", () => (saving ? DEFER : Promise.all([loadShare(), loadLm()])), { skipOwn: true });
  useChange("workers", () => (saving ? DEFER : loadShare()));

  async function save(patch: GpuSharePatch, optimistic: Partial<GpuShareState>) {
    if (!share) return;
    const before = share;
    const t = ++ticket.current;
    setShare({ ...share, ...optimistic });
    setSaveErr("");
    setSaving(true);
    try {
      const next = normaliseShare(await api.saveGpuShare(patch));
      if (!alive.current || t !== ticket.current) return;
      if (next) setShare(next);
    } catch (e) {
      if (!alive.current || t !== ticket.current) return;
      setShare(before);
      setSaveErr(`Couldn't save GPU sharing. ${errText(e)}`);
    } finally {
      if (alive.current && t === ticket.current) setSaving(false);
    }
  }

  async function openChange() {
    if (changing) {
      setChanging(false);
      setHowOpen(false);
      return;
    }
    setChanging(true);
    // BUG-12: the backend's own choices; only an older backend without them falls back to the worker list.
    if (workers || share?.worker_options) return;
    try {
      const r = await api.workers();
      if (alive.current) setWorkers(r.workers);
    } catch {
      if (alive.current) setWorkers([]);
    }
  }

  const setBusy = (instance: string, on: boolean) =>
    setActing((cur) => {
      const next = new Set(cur);
      if (on) next.add(instance);
      else next.delete(instance);
      return next;
    });

  async function unload(instance: string, model: string, force = false, row = 0) {
    setBusy(instance, true);
    setRowErr(null);
    try {
      await api.gpuShareUnload(instance, force);
      if (!alive.current) return;
      setConfirm(null);
      focusAfter.current = row;
      await Promise.all([loadLm(), loadShare()]);
    } catch (e) {
      if (!alive.current) return;
      const text =
        e instanceof ApiError && e.status === 409
          ? e.message || `LM Studio is answering with ${model} — use Force unload to stop it.`
          : e instanceof ApiError && e.status === 404
            ? `${model} is no longer loaded.`
            : errText(e);
      setRowErr({ instance, text });
      setConfirm(null);
      // W4: the row stays, so focus goes back to its Force unload (where the owner was, or one step away) — once
      // the button is enabled again, i.e. after the busy flag below has rendered.
      setTimeout(() => forceBtns.current[instance]?.focus(), 0);
      if (e instanceof ApiError && e.status === 404) void loadLm();
    } finally {
      if (alive.current) setBusy(instance, false);
    }
  }

  // W4: after a successful unload the row is gone — focus the row now in its place, else the policy group.
  useEffect(() => {
    const n = focusAfter.current;
    if (n == null || lm == null) return;
    focusAfter.current = null;
    const ids = lm.flatMap((r) => r.loaded.map((i) => i.instance_id));
    const target = ids.length ? unloadBtns.current[ids[Math.min(n, ids.length - 1)]] : null;
    (target ?? groupRef.current)?.focus();
  }, [lm]);

  const closeConfirm = () => {
    const id = confirm?.instance;
    setConfirm(null);
    if (id) forceBtns.current[id]?.focus();
  };

  if (!share) {
    return (
      <div className="p44tick p58gpu" id="gpu-sharing">
        <div className="p58h">
          <span className="p58l">GPU sharing</span>
          {loadErr ? (
            <>
              <span className="msg err" role="alert">Couldn&apos;t read GPU sharing. {loadErr}</span>
              <button type="button" className="btn sm" onClick={() => void loadShare()}>Retry</button>
            </>
          ) : (
            <span className="p58fh" aria-busy="true">Reading GPU sharing…</span>
          )}
        </div>
      </div>
    );
  }

  const d = share.domain;
  const shared = !!d?.shared;
  const policy = share.policy;
  const free = freeLine(share.memory);
  const card8 = smallCard(share.memory);
  const loadedRows = (lm ?? []).flatMap((r) => r.loaded.map((i) => ({ row: r, inst: i })));
  const choices = unloadChoices(lm ?? []);
  const may = share.may_unload;
  const prot = share.protected;
  /** Models this app or the proxy loaded: always freeable, so protecting them changes nothing (said on the row). */
  const oursKeys = new Set((lm ?? []).filter((r) => r.loaded.some((i) => i.ours)).map((r) => r.key));
  /** Every model the picker lists: LM Studio's chat models, then any saved key LM Studio no longer lists. */
  const protRows = [...choices.map((r) => r.key), ...prot.filter((k) => !choices.some((r) => r.key === k))];
  const toggleProtect = (key: string, on: boolean) => {
    const next = on ? [...prot, key] : prot.filter((k) => k !== key);
    void save({ protected: next }, { protected: next });
  };
  const lmTooOld = lmErr?.code === "lmstudio_too_old";
  const events = share.events.slice(0, 3);

  const domainLine = share.worker === "none" && !shared ? (
    <span><span className="p58dot n" aria-hidden="true" />Set to share with no worker — nothing is freed for LM Studio.</span>
  ) : !d || (!d.shared && !d.worker_id) ? (
    // QA: the backend's "no worker is set up" domain has no worker id — never "Whisper runs on another worker"
    <span><span className="p58dot n" aria-hidden="true" />No worker is set up — nothing to share.</span>
  ) : !shared ? (
    share.worker === "none" ? (
      <span><span className="p58dot n" aria-hidden="true" />Set to share with no worker — nothing is freed for LM Studio.</span>
    ) : (
      <span>
        <span className="p58dot n" aria-hidden="true" />
        Whisper runs on <b>{d.worker_name ?? "another worker"}</b> and LM Studio on <b>{d.lm_host ?? "another machine"}</b> — different machines, nothing to share.
      </span>
    )
  ) : (
    <span>
      <span className="p58dot" aria-hidden="true" />
      Shares memory with LM Studio on <b>{d.why === "same machine" ? "this machine" : (d.worker_name ?? "the worker")}</b>
      {free ? (
        <> · {free}</>
      ) : (
        <> · <b>free memory unknown</b> — Smart frees only Whisper.</>
      )}
    </span>
  );

  // P6: a cloud worker has no GPU to share — never offered, whichever list the choices come from.
  const cloudIds = new Set([...(workers ?? []), ...(storeWorkers ?? [])].filter((w) => w.kind === "cloud").map((w) => w.id));
  const options = (share.worker_options ?? workerChoices((workers ?? []).filter((w) => w.kind !== "cloud"))).filter((o) => !cloudIds.has(o.id));
  const names = Object.fromEntries([...(workers ?? []), ...options].map((w) => [w.id, w.name]));
  // Platform-dynamic (BUG-12): Linux reads "This machine"; a Mac (or a platform not reported yet) keeps "This Mac".
  const Here = platform === "linux" ? "This machine" : "This Mac";
  const st = workerStateLine(share, names);
  const closeHow = () => {
    setHowOpen(false);
    howBtn.current?.focus();
  };
  const escHow = (e: KeyboardEvent) => {
    if (e.key === "Escape" && howOpen) {
      e.stopPropagation();
      closeHow();
    }
  };

  const workerChoice = (
    <div className="p58row p63row">
      <span className="p63lab">
        <label className="lab" htmlFor="gpu-worker">Share memory with</label>
        <button
          ref={howBtn}
          type="button"
          className="p63i"
          aria-label="How Share memory with works"
          aria-expanded={howOpen}
          aria-controls="gpu-worker-how"
          onClick={() => setHowOpen((o) => !o)}
          onKeyDown={escHow}
        >
          <Info />
        </button>
      </span>
      <select
        id="gpu-worker"
        className="sel"
        value={share.worker}
        disabled={saving}
        aria-describedby={st ? "gpu-worker-state gpu-worker-hint" : "gpu-worker-hint"}
        onChange={(e) => void save({ worker: e.target.value }, { worker: e.target.value })}
      >
        <option value="auto">{AUTO_OPTION}</option>
        {options.map((w) => (
          <option key={w.id} value={w.id}>{workerOption(w.name, w.same_machine)}</option>
        ))}
        {share.worker !== "auto" && share.worker !== "none" && !options.some((w) => w.id === share.worker) && (
          // BUG-12: a saved worker that is offline or does not apply here is shown, never offered
          <option value={share.worker} disabled>{`${workerOption(names[share.worker] ?? d?.worker_name ?? share.worker)} (not available)`}</option>
        )}
        <option value="none">{NONE_WORKER_OPTION}</option>
      </select>
      <button
        type="button"
        className="link"
        onClick={() => {
          setChanging(false);
          setHowOpen(false);
          changeBtn.current?.focus();
        }}
      >
        Done
      </button>
      {st && (
        <div className="p63state" id="gpu-worker-state" role="status">
          <span className={`p58dot${st.on ? "" : " n"}`} aria-hidden="true" />
          {st.lead}
          {st.name != null && <b>{st.name}</b>}
          {st.tail}
        </div>
      )}
      <div className="p63hint" id="gpu-worker-hint">{WORKER_HINT}</div>
      <div className="p63how" id="gpu-worker-how" role="region" aria-labelledby="gpu-worker-how-h" hidden={!howOpen} onKeyDown={escHow}>
        <h4 id="gpu-worker-how-h">
          How this works
          <button type="button" className="p63close" aria-label="Close" onClick={closeHow}>
            <Close />
          </button>
        </h4>
        <p>
          Whisper and LM Studio both need graphics memory. On one machine they share it, so the app can unload Whisper for a moment while
          the text model runs. The next transcription reloads it (about 4 s).
        </p>
        <ul>
          <li>
            <span className="p58dot" aria-hidden="true" />
            <span><b>Same machine</b> — Whisper on {Here}, LM Studio on {Here}: memory is shared, Whisper can be unloaded.</span>
          </li>
          <li>
            <span className="p58dot n" aria-hidden="true" />
            <span><b>Another machine</b> — Whisper on {platform === "linux" ? "another computer" : "gpu-laptop"}, LM Studio on {Here}: separate memory, nothing to unload.</span>
          </li>
        </ul>
        <p>
          <b>Automatic</b> takes your default worker and compares its address with LM Studio&apos;s. Pick a worker only if it guesses wrong;{" "}
          <b>None</b> never unloads Whisper.
        </p>
      </div>
    </div>
  );

  return (
    <div className="p44tick p58gpu" id="gpu-sharing">
      <div className="p58h">
        <span className="p58l" id="gpu-gl">GPU sharing</span>
        <div ref={groupRef} tabIndex={-1} className={`seg${shared ? "" : " p58dis"}`} role="group" aria-labelledby="gpu-gl">
          {POLICIES.map((p) => (
            <button
              key={p.id}
              type="button"
              aria-pressed={policy === p.id}
              disabled={!shared || saving}
              onClick={() => policy !== p.id && void save({ policy: p.id as GpuSharePolicy }, { policy: p.id })}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>
      <p className="p63intro">{GPU_INTRO}</p>
      <div className="p58in">
        {shared && (
          <ul className="p58gh">
            {HINT_ORDER.map((id) => {
              const p = POLICIES.find((x) => x.id === id)!;
              return (
                <li key={id} className={policy === id ? "on" : ""}>
                  <b>{p.label}</b>
                  {p.hint}
                </li>
              );
            })}
          </ul>
        )}
        {saveErr && <span className="errline" role="alert">{saveErr}</span>}
        <div className="p58row">
          {domainLine}
          <button ref={changeBtn} type="button" className="link" aria-expanded={changing} onClick={() => void openChange()}>
            Change
          </button>
        </div>
        {changing && workerChoice}

        {shared && !lmTooOld && (
          <>
            {/* Bug batch (owner Q5): the idle rule + the protected list replace "Models we may unload" */}
            <div className="p58rule" role="group" aria-labelledby="gpu-rule-l">
              <span className="lab" id="gpu-rule-l">Unloading other models</span>
              {share.rule === "allow_list" ? (
                <div className="p58row">
                  <span id="gpu-rule-old">
                    {ALLOW_LIST_LEAD}: {may.length ? <b className="mono">{may.join(", ")}</b> : <b>none</b>}
                    {may.length ? " (and the ones this app loaded)." : " — only the ones this app loaded."}
                  </span>
                  <button
                    type="button"
                    className="btn sm"
                    disabled={saving}
                    aria-describedby="gpu-rule-old"
                    onClick={() => void save({ rule: "idle" }, { rule: "idle" })}
                  >
                    {SWITCH_RULE}
                  </button>
                </div>
              ) : (
                <p className="p58rl">{IDLE_RULE_LINE}</p>
              )}
              {/* Owner (1 Nov): one compact dropdown with a checkbox per model, not an inline list */}
              {lm === null && !lmErr ? (
                <div className="p58prot">
                  <span className="lab">{PROTECT_LABEL}</span>
                  <span aria-busy="true">Reading LM Studio's models…</span>
                </div>
              ) : protRows.length === 0 ? (
                <div className="p58prot">
                  <span className="lab">{PROTECT_LABEL}</span>
                  <span>{lmErr ? "LM Studio's models couldn't be read." : "LM Studio lists no chat models."}</span>
                </div>
              ) : (
                <ProtectPicker
                  rows={protRows.map((key) => ({ key, ours: oursKeys.has(key), missing: !choices.some((r) => r.key === key) }))}
                  selected={prot}
                  max={PROTECTED_MAX}
                  busy={saving}
                  label={PROTECT_LABEL}
                  hintId="gpu-prot-hint"
                  onToggle={toggleProtect}
                />
              )}
              <div className="p63hint" id="gpu-prot-hint">
                {PROTECT_WAIT} {OURS_LINE}
              </div>
            </div>

            {lmErr ? (
              <div className="p58row">
                <span className="lab">Loaded in LM Studio now</span>
                <span className="msg err">{lmErr.text}</span>
                <button type="button" className="btn sm" onClick={() => void loadLm()}>Retry</button>
              </div>
            ) : lm === null ? (
              <div className="p58row"><span className="lab">Loaded in LM Studio now</span><span aria-busy="true">Reading…</span></div>
            ) : loadedRows.length === 0 ? (
              <div className="p58row"><span className="lab">Loaded in LM Studio now</span><span>Nothing is loaded.</span></div>
            ) : (
              loadedRows.map(({ row, inst }, n) => {
                const size = sizeLabel(row.size_bytes);
                const ans = answering(inst);
                const open = confirm?.instance === inst.instance_id;
                const busyRow = acting.has(inst.instance_id);
                return (
                  <div key={inst.instance_id} className="p58lm">
                    <div className="p58row">
                      {n === 0 ? <span className="lab">Loaded in LM Studio now</span> : <span className="lab" aria-hidden="true" />}
                      <span>
                        <b className="mono">{row.key}</b>
                        {size && <> · {size}</>}
                        {ans && <> · <span className="p56-ans">answering</span></>}
                        {inst.ours && <> · loaded by this app</>}
                      </span>
                      <button
                        type="button"
                        className="btn sm"
                        ref={(el) => {
                          unloadBtns.current[inst.instance_id] = el;
                        }}
                        disabled={busyRow}
                        aria-label={`Unload ${row.key}`}
                        onClick={() => void unload(inst.instance_id, row.key, false, n)}
                      >
                        {busyRow && !open ? "Unloading…" : "Unload"}
                      </button>
                      <button
                        type="button"
                        className="btn sm ghost danger"
                        ref={(el) => {
                          forceBtns.current[inst.instance_id] = el;
                        }}
                        disabled={busyRow}
                        aria-expanded={open}
                        aria-label={`Force unload ${row.key}`}
                        onClick={() => (open ? closeConfirm() : setConfirm({ instance: inst.instance_id, model: row.key, busy: ans }))}
                      >
                        Force unload
                      </button>
                    </div>
                    {rowErr?.instance === inst.instance_id && <span className="errline" role="alert">{rowErr.text}</span>}
                    {open && (
                      <div
                        className="confirm"
                        role="alertdialog"
                        aria-labelledby={`gpu-cf-${n}`}
                        onKeyDown={(e) => {
                          if (e.key === "Escape") {
                            e.stopPropagation();
                            closeConfirm();
                          }
                        }}
                      >
                        <p id={`gpu-cf-${n}`}>
                          {confirm!.busy ? (
                            <><b>LM Studio is answering with {row.key} — force unload?</b> The reply in progress will stop.</>
                          ) : (
                            <><b>Force unload {row.key}?</b> If LM Studio is answering with it, the reply in progress will stop.</>
                          )}
                        </p>
                        <div className="cbtns">
                          <button type="button" className="btn sm" autoFocus onClick={closeConfirm}>Cancel</button>
                          <button
                            type="button"
                            className="btn sm dangerfill"
                            disabled={busyRow}
                            onClick={() => void unload(inst.instance_id, row.key, true, n)}
                          >
                            {busyRow ? "Unloading…" : "Force unload"}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}

            {events.length > 0 && (
              <div>
                <span className="lab">Recent GPU swaps</span>
                <ul className="p58sw">
                  {events.map((e, i) => (
                    <li key={`${e.at}-${i}`}>
                      <span className="mono">{clock(e.at)}</span>
                      {taskLabel(e.task)} · {eventLine(e)}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {card8 != null && (
              <div className="p58tip">
                <Info />
                <span>
                  A 2B text model (e.g. qwen3.5-2b) fits next to Whisper on this {card8} GB card, so dictation doesn&apos;t swap on every take.
                </span>
              </div>
            )}
          </>
        )}
        <span className="p58fh">{FOOTER}</span>
      </div>
    </div>
  );
}
