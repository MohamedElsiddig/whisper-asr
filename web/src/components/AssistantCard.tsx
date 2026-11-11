import { useCallback, useEffect, useId, useRef, useState } from "react";
import { DEFER, useChange } from "../api/changes";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import type { AssistantSettings, AssistantView, DictateInfo, TextModelState } from "../api/types";
import {
  ASSISTANT_DEFAULT,
  assistantChangeCount,
  assistantModelView,
  assistantTile,
  commandsOf,
  longMinError,
  LONG_MAX,
  LONG_MIN,
  normaliseAssistantView,
  sameAssistantSettings,
  voiceView,
} from "../lib/assistant";
import { linuxChord, macChord } from "../lib/dictate";
import { hrefFor } from "../lib/router";
import { CloudIcon } from "./Cloud";
import { Icon } from "./Icons";
import { Switch } from "./Switch";
import { SkeletonRows, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

/** How long `✓ Saved` stays (the #73 pattern). */
export const ASSISTANT_SAVED_MS = 2000;

/** The keys as the owner presses them on each platform; this machine's own chord wins over the default. */
function keyWords(info: DictateInfo | null, host: string | undefined): { mac: string; linux: string; here: string } {
  const own = info?.shortcuts?.assistant?.trim() || null;
  const plat = info?.platform && info.platform !== "unknown" ? info.platform : host;
  const mac = macChord(plat === "darwin" && own ? own : ASSISTANT_DEFAULT.mac);
  const linux = linuxChord(plat === "linux" && own ? own : ASSISTANT_DEFAULT.linux);
  return { mac, linux, here: plat === "linux" ? linux : mac };
}

/**
 * #75-3 A (owner-approved 10 Nov): System → Machines & models → Assistant, its own tile after Dictation. One card,
 * one Save (the #73 pattern): the Assistant switch, the model it answers with (the Text model, read-only — owner A2:
 * a cloud Text model is used too, so its privacy note shows here), Read answers aloud (disabled until a voice is
 * downloaded, A9), Long summaries, Documents by voice, and the commands it understands (EN + AR).
 */
export function AssistantCard() {
  const uid = useId();
  const providers = useStore((s) => s.providers);
  const host = useStore((s) => s.host?.platform);
  /** The saved settings the draft started from, and the newest view (model, voices, commands). */
  const [data, setData] = useState<AssistantSettings | null>(null);
  const [view, setView] = useState<AssistantView | null>(null);
  const [draft, setDraft] = useState<AssistantSettings | null>(null);
  /** The Long summaries box as typed (validated before it reaches the draft). */
  const [longText, setLongText] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveErr, setSaveErr] = useState<string | null>(null);
  const [tm, setTm] = useState<TextModelState | null>(null);
  const [info, setInfo] = useState<DictateInfo | null>(null);
  const [cmdsOpen, setCmdsOpen] = useState(true);
  const savedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const busy = useRef(false);
  const seq = useRef(0);

  const dirty = !!data && !!draft && !sameAssistantSettings(data, draft);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;

  const load = useCallback(async () => {
    const mine = ++seq.current;
    busy.current = true;
    setLoading(true);
    try {
      const v = normaliseAssistantView(await api.assistantSettings());
      if (mine !== seq.current) return;
      if (!v) throw new Error("the app sent an answer this page can't read");
      setLoadErr("");
      setView(v);
      // a clean form follows the server; a dirty one keeps the owner's edits
      if (!dirtyRef.current) {
        setData(v.settings);
        setDraft(v.settings);
        setLongText(String(v.settings.confirm_long_min));
      }
    } catch (e) {
      if (mine === seq.current) setLoadErr(e instanceof Error ? e.message : String(e));
    } finally {
      if (mine === seq.current) {
        busy.current = false;
        setLoading(false);
      }
    }
  }, []);
  // the Text model's source and its cloud provider's label (the view names only the model)
  const loadTm = useCallback(() => {
    api
      .textModel()
      .then((r) => setTm(r && typeof r === "object" ? r : null))
      .catch(() => setTm(null));
  }, []);
  const loadInfo = useCallback(() => {
    // the dictation app's own chord, only where there is one (the helper answers on a Mac or Linux host)
    if (host !== "darwin" && host !== "linux") return;
    api
      .dictate()
      .then((r) => setInfo(r && typeof r === "object" && "shortcuts" in r ? r : null))
      .catch(() => setInfo(null));
  }, [host]);

  useEffect(() => {
    void load();
    loadTm();
    loadInfo();
  }, [load, loadTm, loadInfo]);
  useEffect(() => () => clearTimeout(savedTimer.current), []);
  // #69: a save elsewhere (settings), a new Text model, a voice downloaded, a new chord in the app
  useChange("settings", () => (busy.current || saving ? DEFER : load()), { skipOwn: true });
  // a new Text model or a voice downloaded changes the view's model / speech: read it again (and the source)
  useChange(["textmodel", "voices"], () => {
    loadTm();
    return busy.current || saving ? DEFER : load();
  });
  useChange("dictate", loadInfo);

  const model = assistantModelView(view?.model, tm, providers);
  const voice = voiceView(view?.speech);
  const commands = commandsOf(view?.commands);
  const keys = keyWords(info, host);
  const savedS = data;
  useTileReport(
    "assistant",
    savedS
      ? (() => {
          const t = assistantTile(savedS, model, keys.here);
          return { tone: t.tone, word: t.word, value: t.value };
        })()
      : loadErr
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true },
  );

  const head = (bar?: React.ReactNode) => (
    <div className="ch">
      <h2 id={`${uid}-h`}>Assistant</h2>
      <span className="note left">ask about your recordings with {keys.here}</span>
      {bar}
    </div>
  );

  if (!data || !draft) {
    return (
      <section className="card asst" aria-labelledby={`${uid}-h`} aria-busy={!loadErr || undefined}>
        {head()}
        {loadErr ? (
          <SysError onRetry={() => void load()} busy={loading}>
            Couldn&apos;t load the Assistant settings: {loadErr}{/[.!?]$/.test(loadErr) ? "" : "."}
          </SysError>
        ) : (
          <SkeletonRows rows={5} label="Loading the Assistant settings…" />
        )}
      </section>
    );
  }

  const n = assistantChangeCount(data, draft);
  const longErr = longMinError(longText);
  const edit = (next: AssistantSettings) => {
    setDraft(next);
    setSaved(false);
    setSaveErr(null);
  };

  function save() {
    if (!draft || !dirty || saving || longErr) return;
    seq.current++; // a read still in flight is older than this save
    busy.current = false;
    setLoading(false);
    setSaving(true);
    setSaveErr(null);
    setSaved(false);
    api
      .saveAssistantSettings(draft)
      .then((raw) => {
        const v = normaliseAssistantView(raw);
        const r = v?.settings ?? draft;
        seq.current++;
        if (v) setView(v);
        setData(r);
        setDraft(r);
        setLongText(String(r.confirm_long_min));
        setSaved(true);
        clearTimeout(savedTimer.current);
        savedTimer.current = setTimeout(() => setSaved(false), ASSISTANT_SAVED_MS);
      })
      .catch((e) => {
        const why = e instanceof ApiError && e.detail ? e.detail : e instanceof Error ? e.message : String(e);
        setSaveErr(`Couldn't save: ${why}${/[.!?]$/.test(why) ? "" : "."}`);
      })
      .finally(() => setSaving(false));
  }

  function cancel() {
    if (!data) return;
    setDraft(data);
    setLongText(String(data.confirm_long_min));
    setSaveErr(null);
  }

  const bar = (
    <span className="end asst-bar">
      {saving ? (
        <span className="asst-msg">Saving…</span>
      ) : saved ? (
        <span className="smsg ok" role="status">✓ Saved</span>
      ) : dirty ? (
        <span className="asst-msg">{n === 1 ? "1 change" : `${n} changes`}</span>
      ) : null}
      {dirty && !saving && (
        <button type="button" className="btn sm ghost" onClick={cancel}>
          Cancel
        </button>
      )}
      <button
        type="button"
        className="btn sm primary"
        disabled={!dirty || saving || !!longErr}
        title={!dirty && !saving ? "No changes" : longErr ? longErr : undefined}
        onClick={save}
      >
        {saving ? "Saving…" : "Save"}
      </button>
    </span>
  );

  const on = draft.enabled;
  const speakId = `${uid}-sp`;

  return (
    <section className="card asst" aria-labelledby={`${uid}-h`}>
      {head(bar)}
      {saveErr && (
        <p className="asst-err" role="alert">
          {saveErr}
        </p>
      )}
      <dl className="kv">
        <dt id={`${uid}-on`}>Assistant</dt>
        <dd>
          <Switch checked={on} labelledBy={`${uid}-on`} describedBy={`${uid}-on-sub`} onChange={(v) => edit({ ...draft, enabled: v })} />
          <span className="sub" id={`${uid}-on-sub`}>
            {on
              ? `${keys.mac} on Mac · ${keys.linux} on Linux`
              : `the ${keys.here} key is hidden on Mac and Linux · history keeps past answers`}
          </span>
        </dd>

        {on && (
          <>
            <dt>Model</dt>
            <dd className={model.kind === "cloud" ? "asst-model cloud" : "asst-model"}>
              {model.kind === "cloud" ? (
                <span className="pill warn"><CloudIcon className="i" />Cloud</span>
              ) : model.kind === "none" ? (
                <span className="pill warn">No text model</span>
              ) : model.kind === "local" ? (
                <span className="pill ok">{model.pill}</span>
              ) : (
                <span className="pill neutral">Text model</span>
              )}
              <span className="sub">{model.line}</span>
              <a className="link" href={hrefFor.systemSection("text-model")}>
                {model.kind === "none" ? "Set up in Text model" : "Text model"}
              </a>
              {model.kind === "cloud" && (
                // owner A2: the Text model's own note — the transcript text leaves this machine
                <div className="tmwarn asst-wrap" role="note">
                  <b><Icon name="alert" />The transcript text leaves this machine</b>
                  <p>
                    Summaries and answers send the matching transcript lines to {model.provider}. Audio stays here. Open, copy, status and help
                    never use the model.
                  </p>
                </div>
              )}
            </dd>

            <dt id={speakId}>Read answers aloud</dt>
            <dd>
              {voice.any ? (
                <>
                  <Switch checked={draft.speak_answers} labelledBy={speakId} describedBy={`${speakId}-sub`} onChange={(v) => edit({ ...draft, speak_answers: v })} />
                  <span className="sub" id={`${speakId}-sub`}>{voice.line}</span>
                </>
              ) : (
                <>
                  {/* A9: no voice is downloaded — the switch can't turn on, and the reason stays as visible text */}
                  <button
                    type="button"
                    role="switch"
                    aria-checked={false}
                    aria-disabled="true"
                    aria-labelledby={speakId}
                    aria-describedby={`${speakId}-sub`}
                    className="lswitch asst-off"
                    onClick={(e) => e.preventDefault()}
                  >
                    <span className="ltrack" aria-hidden="true"><i /></span>
                    <span className="lstate" aria-hidden="true">Off</span>
                  </button>
                  <span className="sub" id={`${speakId}-sub`}>
                    {voice.offline ? (
                      <>The voice companion isn&apos;t running — <a className="link" href={hrefFor.systemSection("voices")}>see Voices</a></>
                    ) : (
                      <>No voice installed — <a className="link" href={hrefFor.systemSection("voices")}>download one in Voices</a></>
                    )}
                  </span>
                </>
              )}
            </dd>

            <dt>
              <label htmlFor={`${uid}-long`}>Long summaries</label>
            </dt>
            <dd className="asst-long">
              <span className="sub">Ask first above</span>
              <input
                id={`${uid}-long`}
                className="asst-num"
                type="number"
                inputMode="numeric"
                min={LONG_MIN}
                max={LONG_MAX}
                step={1}
                value={longText}
                aria-invalid={!!longErr || undefined}
                aria-describedby={`${uid}-long-hint`}
                onChange={(e) => {
                  const v = e.target.value;
                  setLongText(v);
                  if (!longMinError(v)) edit({ ...draft, confirm_long_min: Number(v.trim()) });
                  else {
                    setSaved(false);
                    setSaveErr(null);
                  }
                }}
              />
              <span className="sub">minutes</span>
              <span className={`rowhint${longErr ? " warn" : ""}`} id={`${uid}-long-hint`} role={longErr ? "alert" : undefined}>
                {longErr ?? (model.kind === "cloud" ? "a long summary sends more of the transcript to the provider" : "about 1 minute per 20 minutes on the local model")}
              </span>
            </dd>

            <dt>
              <label htmlFor={`${uid}-docs`}>Documents by voice</label>
            </dt>
            <dd>
              <select
                id={`${uid}-docs`}
                className="sel"
                value={draft.documents}
                aria-describedby={`${uid}-docs-hint`}
                onChange={(e) => edit({ ...draft, documents: e.target.value === "off" ? "off" : "confirm" })}
              >
                <option value="confirm">Ask first</option>
                <option value="off">Off</option>
              </select>
              <span className="rowhint" id={`${uid}-docs-hint`}>
                {draft.documents === "off" ? "“make meeting notes” is refused — generate documents in the console" : "always names the provider — it may be a paid cloud call"}
              </span>
            </dd>

            <dt>What you can ask</dt>
            <dd className="block">
              <button type="button" className="asst-disc" aria-expanded={cmdsOpen} aria-controls={`${uid}-cmds`} onClick={() => setCmdsOpen((o) => !o)}>
                <Icon name="chev" className={cmdsOpen ? "" : "asst-rot"} />
                {commands.length} commands, English and Arabic
              </button>
              {cmdsOpen && (
                <div id={`${uid}-cmds`}>
                  <table className="asst-cmds">
                    <thead>
                      <tr>
                        <th scope="col">Command</th>
                        <th scope="col">Say</th>
                        <th scope="col" lang="ar">بالعربية</th>
                        <th scope="col"><span className="sr">Note</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      {commands.map((c) => (
                        <tr key={c.intent}>
                          <th scope="row">{c.command}</th>
                          <td>“{c.en}”</td>
                          <td className="ar" dir="rtl" lang="ar">«{c.ar}»</td>
                          <td className="n">{c.intent === "summarise" ? `asks first above ${draft.confirm_long_min} min` : c.intent === "documents" && draft.documents === "off" ? "off" : c.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="asst-no">
                    Not in v1: sending, deleting, changing settings and general questions — the assistant says “I can&apos;t do that”.
                  </p>
                </div>
              )}
            </dd>
          </>
        )}
      </dl>
    </section>
  );
}
