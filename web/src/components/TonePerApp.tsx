import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { DEFER, useChange } from "../api/changes";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import type { Tone, ToneAnswer, ToneCategory, ToneResolve, ToneRule, ToneSettings, ToneValue } from "../api/types";
import {
  CATEGORIES,
  CATEGORY_LABEL,
  DEFAULT_TONES,
  TONES,
  TONE_WORD,
  addRuleError,
  categoryApps,
  changeCount,
  knownName,
  normaliseMatch,
  resolveTone,
  resolvedWhy,
  isToneAnswer,
  rebaseTones,
  ruleName,
  rulesWord,
  sameSettings,
  saveRefusal,
  seenMatch,
  seenName,
  siteKeyOf,
  siteOf,
  tileSummary,
  tryTarget,
  valueWord,
} from "../lib/tones";
import { ChangedElsewhere } from "./ChangedElsewhere";
import { Icon } from "./Icons";
import { SkeletonRows, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

/** How long `✓ Saved` stays (spec §4 states). */
export const TONE_SAVED_MS = 2000;
/** Try an app asks the server this long after the last keystroke. */
export const TONE_TRY_MS = 300;
/** Past this many rules the list scrolls inside its box. */
const RULES_SCROLL = 12;
const MAX_RULES = 200;

const fold = (s: string) => s.trim().toLowerCase();

/** A tone as a neutral tag: the word carries it (Off adds a dashed outline, never colour alone). */
function ToneTag({ tone, label }: { tone: Tone | "default"; label?: string }) {
  return <span className={`tpa-tone${tone === "off" ? " off" : ""}`}>{label ?? (tone === "default" ? "Default" : TONE_WORD[tone])}</span>;
}

function ToneSelect({
  value,
  onChange,
  def,
  label,
  withDefault = true,
  noOff = false,
  id,
  invalid,
  selRef,
}: {
  value: ToneValue;
  onChange: (v: ToneValue) => void;
  def: ToneSettings["default"];
  label: string;
  withDefault?: boolean;
  noOff?: boolean;
  id?: string;
  invalid?: boolean;
  selRef?: (el: HTMLSelectElement | null) => void;
}) {
  return (
    <select
      ref={selRef}
      id={id}
      className="sel tpa-sel"
      aria-label={label}
      aria-invalid={invalid || undefined}
      value={value}
      onChange={(e) => onChange(e.target.value as ToneValue)}
    >
      {withDefault && <option value="default">Default ({TONE_WORD[def]})</option>}
      {TONES.filter((t) => !(noOff && t === "off")).map((t) => (
        <option key={t} value={t}>
          {TONE_WORD[t]}
        </option>
      ))}
    </select>
  );
}

const HOW: readonly [string, string][] = [
  ["Light", "Punctuation and capitals; removes um, uh and stutters. No rewording. Today's style."],
  ["Standard", "Light, plus false starts, repeats and “no, I mean…” fixes."],
  ["Formal", "Standard, plus complete, polished sentences. Never adds a greeting or sign-off. Arabic keeps your dialect."],
  ["Casual", "Keeps contractions and your phrasing; no full stop after a one-line message."],
  ["Plain", "Removes um, uh and repeated words only. No text model, instant — for code and terminals."],
  ["Off", "Pasted as spoken for this app."],
  ["Order", "your rule → built-in site or app category → default tone. Code, paths, URLs and e-mail addresses are never changed in any tone."],
];

/**
 * #73-1 A + #73-2 (owner-approved 10 Nov): System → Text & documents → Wording → Tone per app. The default tone,
 * the built-in categories (read-only, Change → a select + Reset), your rules (app id or `site:<key>`), the apps
 * dictated into in the last 90 days with one-click + Rule, and Try an app. One Save for the whole section (the PUT
 * is a full replace); a save elsewhere while you edit keeps your edits and offers Reload (#69).
 */
export function TonePerAppCard() {
  const uid = useId();
  const platform = useStore((s) => s.host?.platform);
  const plat = platform === "darwin" ? "mac" : platform === "linux" ? "linux" : null;
  /** The answer the draft started from (the saved settings). */
  const [data, setData] = useState<ToneAnswer | null>(null);
  /** The newest answer read (differs from `data` only while a dirty draft holds its base). */
  const [server, setServer] = useState<ToneAnswer | null>(null);
  const [draft, setDraft] = useState<ToneSettings | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  /** `match`: the refused rule (by id, so it still points at the right row after a rebase). */
  const [saveErr, setSaveErr] = useState<{ text: string; match: string | null } | null>(null);
  /** Built-in categories whose Change was pressed (a changed one stays open until Reset or Save). */
  const [opened, setOpened] = useState<ReadonlySet<ToneCategory>>(new Set());
  const [addMatch, setAddMatch] = useState("");
  const [addTone, setAddTone] = useState<ToneValue>("standard");
  const [addErr, setAddErr] = useState<string | null>(null);
  const [tryQ, setTryQ] = useState("");
  const [tryServer, setTryServer] = useState<{ q: string; r: ToneResolve } | null>(null);
  const savedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const ruleSels = useRef(new Map<string, HTMLSelectElement | null>());
  const catSels = useRef(new Map<ToneCategory, HTMLSelectElement | null>());
  const changeBtns = useRef(new Map<ToneCategory, HTMLButtonElement | null>());
  const [focus, setFocus] = useState<{ kind: "rule"; key: string } | { kind: "cat" | "chg"; key: ToneCategory } | null>(null);
  const busy = useRef(false);

  const dirty = !!data && !!draft && !sameSettings(data.settings, draft);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;

  /** Bumped by every read and every save: an answer that isn't the newest request's is dropped. */
  const seq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++seq.current;
    busy.current = true;
    setLoading(true);
    try {
      const r: unknown = await api.tones();
      if (mine !== seq.current) return; // a save (or a newer read) answered after this one started
      if (!isToneAnswer(r)) throw new Error("the app sent an answer this page can't read");
      setServer(r);
      setLoadErr("");
      // a clean form follows the server; a dirty one keeps its base (the Changed elsewhere note offers Reload)
      if (!dirtyRef.current) {
        setData(r);
        setDraft(r.settings);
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

  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => () => clearTimeout(savedTimer.current), []);
  // #69: a save in another tab (the `settings` topic, key `dictation_tone`) — our own save already shows its answer
  useChange("settings", () => (busy.current || saving ? DEFER : load()), { skipOwn: true });

  // focus a select the click just made (+ Rule, Change) once it is rendered
  useEffect(() => {
    if (!focus) return;
    const el =
      focus.kind === "rule" ? ruleSels.current.get(focus.key) : focus.kind === "cat" ? catSels.current.get(focus.key) : changeBtns.current.get(focus.key);
    if (el) {
      el.focus();
      setFocus(null);
    }
  });

  // Try an app: the draft answers at once; with nothing unsaved the server confirms (debounced)
  const tryKey = tryQ.trim();
  useEffect(() => {
    const target = tryTarget(tryKey);
    if (!target || dirty || !data) return;
    if (target.site && !siteOf(data.builtin.sites, target.site)) return;
    let live = true;
    const t = setTimeout(() => {
      api
        .resolveTone(target)
        .then((r) => live && setTryServer({ q: tryKey, r }))
        .catch(() => undefined);
    }, TONE_TRY_MS);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [tryKey, dirty, data]);

  const saved_ = data?.settings ?? null;
  const ruleCount = saved_?.rules.length ?? 0;
  useTileReport(
    "tone-per-app",
    saved_
      ? { tone: ruleCount ? "ok" : "off", word: ruleCount ? rulesWord(ruleCount) : "No rules", value: tileSummary(saved_) }
      : loadErr
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true },
  );

  const ids = useMemo(() => {
    if (!data) return [];
    const seen = new Set<string>();
    const out: string[] = [];
    const push = (v: string) => {
      if (v && !seen.has(fold(v))) {
        seen.add(fold(v));
        out.push(v);
      }
    };
    data.seen.forEach((s) => push(seenMatch(s)));
    data.builtin.apps.filter((a) => !a.prefix).forEach((a) => push(a.id));
    data.builtin.sites.forEach((s) => push(`site:${s.key}`));
    return out;
  }, [data]);

  const edit = (next: ToneSettings) => {
    setDraft(next);
    setSaved(false);
    setSaveErr(null);
  };

  const changedElsewhere = dirty && !!server && !!data && !sameSettings(server.settings, data.settings);

  // ------------------------------------------------------------------ states before the data
  if (!data || !draft) {
    return (
      <section className="card tpa" aria-labelledby={`${uid}-h`} aria-busy={!loadErr || undefined}>
        <div className="ch">
          <h2 id={`${uid}-h`}>Tone per app</h2>
          <span className="note left">how dictation clean-up sounds in each app</span>
        </div>
        {loadErr ? (
          <SysError onRetry={() => void load()} busy={loading}>
            Couldn't load Tone per app: {loadErr}.
          </SysError>
        ) : (
          <SkeletonRows rows={5} label="Loading Tone per app…" />
        )}
      </section>
    );
  }

  const base = data.settings;
  const def = draft.default;
  const n = changeCount(base, draft);
  const named = (r: Pick<ToneRule, "match" | "name">) => ruleName(r, data);

  function save() {
    if (!draft || !dirty || saving) return;
    // W3: saved elsewhere since this draft started — rebase it so their rules aren't wiped by the full replace
    const body = server && !sameSettings(server.settings, base) ? rebaseTones(base, draft, server.settings) : draft;
    seq.current++; // any read still in flight is older than this save
    busy.current = false;
    setLoading(false);
    setSaving(true);
    setSaveErr(null);
    setSaved(false);
    api
      .saveTones(body)
      .then((r) => {
        if (!isToneAnswer(r)) throw new Error("the app sent an answer this page can't read");
        seq.current++;
        setData(r);
        setServer(r);
        setDraft(r.settings);
        setOpened(new Set());
        setTryServer(null);
        setSaved(true);
        clearTimeout(savedTimer.current);
        savedTimer.current = setTimeout(() => setSaved(false), TONE_SAVED_MS);
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 422) {
          const r = saveRefusal(e.detail);
          setSaveErr({ text: r.text, match: r.rule != null ? body.rules[r.rule]?.match ?? null : null });
        } else setSaveErr({ text: `Couldn't save: ${e instanceof Error ? e.message : String(e)}`, match: null });
      })
      .finally(() => setSaving(false));
  }

  function cancel() {
    setDraft(base);
    setOpened(new Set());
    setSaveErr(null);
    setAddErr(null);
  }

  function reload() {
    if (!server) return;
    setTryServer(null);
    setData(server);
    setDraft(server.settings);
    setOpened(new Set());
    setSaveErr(null);
  }

  const setCat = (c: ToneCategory, v: ToneValue) => edit({ ...draft, categories: { ...draft.categories, [c]: v } });
  const resetCat = (c: ToneCategory) => {
    edit({ ...draft, categories: { ...draft.categories, [c]: base.categories[c] } });
    setOpened((o) => {
      const x = new Set(o);
      x.delete(c);
      return x;
    });
    setFocus({ kind: "chg", key: c });
  };
  const setRule = (i: number, tone: ToneValue) => edit({ ...draft, rules: draft.rules.map((r, k) => (k === i ? { ...r, tone } : r)) });
  const removeRule = (i: number) => edit({ ...draft, rules: draft.rules.filter((_, k) => k !== i) });
  const refused = (match: string) => !!saveErr?.match && fold(saveErr.match) === fold(match);
  const hasRule = (match: string) => draft.rules.some((r) => fold(r.match) === fold(match));

  function addRule(e?: FormEvent) {
    e?.preventDefault();
    if (!draft) return;
    const why = draft.rules.length >= MAX_RULES ? `${MAX_RULES} rules at most — remove one first.` : addRuleError(addMatch, draft.rules, data, def);
    if (why) {
      setAddErr(why);
      return;
    }
    const match = normaliseMatch(addMatch);
    const name = siteKeyOf(match) != null ? null : knownName(match, data);
    edit({ ...draft, rules: [...draft.rules, { match, name, tone: addTone }] });
    setAddMatch("");
    setAddErr(null);
  }

  function ruleFromSeen(match: string, name: string | null, tone: Tone) {
    if (!draft || hasRule(match)) return;
    if (draft.rules.length >= MAX_RULES) {
      setAddErr(`${MAX_RULES} rules at most — remove one first.`);
      return;
    }
    edit({ ...draft, rules: [...draft.rules, { match, name, tone }] });
    setFocus({ kind: "rule", key: fold(match) });
  }

  // ------------------------------------------------------------------ Try an app
  const target = tryTarget(tryKey);
  const tryView = (() => {
    if (!target) return null;
    if (target.site && !siteOf(data.builtin.sites, target.site)) return { unknown: true as const };
    const fromServer = !dirty && tryServer?.q === tryKey ? tryServer.r : null;
    if (fromServer && fromServer.tone.source !== "explicit") {
      return { tone: fromServer.style, why: resolvedWhy({ source: fromServer.tone.source, match: fromServer.tone.match }, data.builtin.sites) };
    }
    const r = resolveTone(draft, data.builtin, target.app_id, target.site);
    return { tone: r.tone, why: resolvedWhy(r, data.builtin.sites) };
  })();

  const seen = [...data.seen].filter((s) => seenMatch(s)).sort((a, b) => b.count - a.count);
  const changedCats = CATEGORIES.filter((c) => draft.categories[c] !== base.categories[c]);
  const addErrId = `${uid}-adderr`;
  const listId = `${uid}-ids`;

  return (
    <section className="card tpa" aria-labelledby={`${uid}-h`}>
      <div className="ch">
        <h2 id={`${uid}-h`}>Tone per app</h2>
        <span className="note left">how dictation clean-up sounds in each app</span>
        <span className="end tpa-bar">
          {saving ? (
            <span className="tpa-msg">Saving…</span>
          ) : saved ? (
            <span className="smsg ok" role="status">✓ Saved</span>
          ) : dirty ? (
            <span className="tpa-msg">{n === 1 ? "1 unsaved change" : `${n} unsaved changes`}</span>
          ) : null}
          {dirty && !saving && (
            <button type="button" className="btn sm ghost" onClick={cancel}>
              Cancel
            </button>
          )}
          <button type="button" className="btn sm primary" disabled={!dirty || saving} title={!dirty && !saving ? "No changes" : undefined} onClick={save}>
            {saving ? "Saving…" : "Save"}
          </button>
        </span>
      </div>
      {saveErr && (
        <p className="tpa-err tpa-saveerr" role="alert">
          {saveErr.text}
        </p>
      )}
      <ChangedElsewhere show={changedElsewhere} changed={["Tone per app"]} onReload={reload} what="Tone per app" />
      <div className="tpa-ed">
        <dl className="kv">
          <dt>
            <label htmlFor={`${uid}-def`}>Default tone</label>
          </dt>
          <dd>
            <ToneSelect
              id={`${uid}-def`}
              label="Default tone"
              value={draft.default}
              def={def}
              withDefault={false}
              noOff
              onChange={(v) => edit({ ...draft, default: (DEFAULT_TONES as readonly string[]).includes(v) ? (v as ToneSettings["default"]) : draft.default })}
            />
            <span className="sub">apps with no rule and no category · Light is today's style</span>
          </dd>

          <dt>Built-in</dt>
          <dd className="block">
            <div className="tpa-in">
              <div className="tpa-tbl tpa-cats" role="table" aria-label="Built-in categories">
                <div className="th" role="row">
                  <span role="columnheader">Category · apps</span>
                  <span role="columnheader">Tone</span>
                  <span role="columnheader"><span className="sr">Action</span></span>
                </div>
                {CATEGORIES.map((c) => {
                  const apps = categoryApps(c, data.builtin, plat);
                  const open = opened.has(c) || draft.categories[c] !== base.categories[c];
                  const v = draft.categories[c];
                  return (
                    <div role="row" key={c}>
                      <span className="nm" role="cell">
                        <b>{CATEGORY_LABEL[c]}</b>
                        <small title={apps.full}>{apps.short}</small>
                      </span>
                      <span role="cell">
                        {open ? (
                          <ToneSelect
                            label={`${CATEGORY_LABEL[c]} tone`}
                            value={v}
                            def={def}
                            onChange={(x) => setCat(c, x)}
                            selRef={(el) => void catSels.current.set(c, el)}
                          />
                        ) : (
                          <ToneTag tone={v === "default" ? "default" : v} label={valueWord(v, def)} />
                        )}
                      </span>
                      <span className="ac" role="cell">
                        {open ? (
                          <button type="button" className="btn sm ghost" aria-label={`Reset the ${CATEGORY_LABEL[c]} tone`} onClick={() => resetCat(c)}>
                            Reset
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="btn sm"
                            aria-label={`Change the ${CATEGORY_LABEL[c]} tone`}
                            ref={(el) => void changeBtns.current.set(c, el)}
                            onClick={() => {
                              setOpened((o) => new Set(o).add(c));
                              setFocus({ kind: "cat", key: c });
                            }}
                          >
                            Change
                          </button>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
              {changedCats.map((c) => (
                <div className="tpa-sub tpa-was" key={c}>
                  {CATEGORY_LABEL[c]}: <b>was {valueWord(base.categories[c], base.default)}</b> · not saved yet
                </div>
              ))}
            </div>
          </dd>

          <dt>Your rules</dt>
          <dd className="block">
            <div className="tpa-in">
              {draft.rules.length === 0 ? (
                <div className="tpa-empty">
                  <b>No rules yet.</b> The built-in categories and the default tone cover every app. Add one from <b>Recent apps</b> below, or type an app id.
                </div>
              ) : (
                <div className={`tpa-tbl tpa-rules${draft.rules.length > RULES_SCROLL ? " scroll" : ""}`} role="table" aria-label="Your rules">
                  <div className="th" role="row">
                    <span role="columnheader">App or site</span>
                    <span role="columnheader">Tone</span>
                    <span role="columnheader"><span className="sr">Remove</span></span>
                  </div>
                  {draft.rules.map((r, i) => {
                    const name = named(r);
                    return (
                      <div role="row" key={fold(r.match)} className={refused(r.match) ? "bad" : undefined}>
                        <span className="nm" role="cell">
                          <b title={name}>{name}</b>
                          <code title={r.match}>{r.match}</code>
                        </span>
                        <span role="cell">
                          <ToneSelect
                            label={`${name} tone`}
                            value={r.tone}
                            def={def}
                            invalid={refused(r.match)}
                            onChange={(t) => setRule(i, t)}
                            selRef={(el) => void ruleSels.current.set(fold(r.match), el)}
                          />
                        </span>
                        <span className="ac" role="cell">
                          <button type="button" className="iconbtn" aria-label={`Remove the rule for ${name}`} onClick={() => removeRule(i)}>
                            <Icon name="x" />
                          </button>
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
              <form className="tpa-add" onSubmit={addRule} noValidate>
                <input
                  className="tpa-input"
                  aria-label="App id or site"
                  placeholder="App id (com.apple.Notes) or site:gmail"
                  list={listId}
                  value={addMatch}
                  aria-invalid={addErr ? true : undefined}
                  aria-describedby={addErr ? addErrId : undefined}
                  autoComplete="off"
                  spellCheck={false}
                  onChange={(e) => {
                    setAddMatch(e.target.value);
                    setAddErr(null);
                  }}
                />
                <ToneSelect label="Tone for the new rule" value={addTone} def={def} onChange={setAddTone} />
                <button type="submit" className="btn sm">
                  <Icon name="check" />
                  Add rule
                </button>
                {addErr && (
                  <span className="tpa-err" id={addErrId} role="alert">
                    {addErr}
                  </span>
                )}
              </form>
            </div>
          </dd>

          <dt>Recent apps</dt>
          <dd className="block">
            <div className="tpa-in">
              {seen.length === 0 ? (
                <div className="tpa-empty">
                  No dictations in the last 90 days. Apps appear here after you dictate into them (with <b>Keep dictation history</b> on).
                </div>
              ) : (
                <div className="tpa-tbl tpa-rec" role="table" aria-label="Recent apps">
                  <div className="th" role="row">
                    <span role="columnheader">App · takes (90 days)</span>
                    <span role="columnheader">Gets today</span>
                    <span role="columnheader"><span className="sr">Action</span></span>
                  </div>
                  {seen.map((s) => {
                    const match = seenMatch(s);
                    const name = seenName(s, data.builtin.sites);
                    const now = resolveTone(base, data.builtin, s.app_id, s.site);
                    return (
                      <div role="row" key={fold(match)}>
                        <span className="nm" role="cell">
                          <b title={name}>{name}</b>
                          <small>
                            {s.count === 1 ? "1 take" : `${s.count} takes`} · <code>{match}</code>
                          </small>
                        </span>
                        <span role="cell" className="gets">
                          <ToneTag tone={now.tone} />
                          <span className="tpa-sub">{resolvedWhy(now, data.builtin.sites)}</span>
                        </span>
                        <span className="ac" role="cell">
                          {hasRule(match) ? (
                            <span className="tpa-sub">Has a rule</span>
                          ) : (
                            <button
                              type="button"
                              className="btn sm"
                              aria-label={`Add a rule for ${name}`}
                              onClick={() => ruleFromSeen(match, s.site ? null : s.name, now.tone)}
                            >
                              + Rule
                            </button>
                          )}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </dd>

          <dt>
            <label htmlFor={`${uid}-try`}>Try an app</label>
          </dt>
          <dd>
            <div className="tpa-try">
              <input
                id={`${uid}-try`}
                className="tpa-input"
                aria-label="App or site to try"
                placeholder="com.apple.mail or site:gmail"
                list={listId}
                value={tryQ}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => setTryQ(e.target.value)}
              />
              <span className="tpa-res" role="status">
                {tryView &&
                  ("unknown" in tryView ? (
                    <span className="tpa-sub">Unknown site — use one of {data.builtin.sites.map((s) => `site:${s.key}`).join(", ")}</span>
                  ) : (
                    <>
                      <span aria-hidden="true">→</span>
                      <ToneTag tone={tryView.tone} />
                      <span className="tpa-sub">{tryView.why}</span>
                    </>
                  ))}
              </span>
            </div>
          </dd>
        </dl>
        <datalist id={listId}>
          {ids.map((v) => (
            <option key={v} value={v} />
          ))}
        </datalist>
        <div className="hint tpa-hint">
          <span>
            Applies when Whisper Dictate's Style is <b>Per app</b> (Settings → Clean up), on the Mac and Linux. A rule never turns clean-up on.
          </span>
          <details>
            <summary>How tones work</summary>
            <dl className="tpa-how">
              {HOW.map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </details>
        </div>
      </div>
    </section>
  );
}

