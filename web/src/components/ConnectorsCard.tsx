import { useCallback, useEffect, useId, useState } from "react";
import { api, ApiError } from "../api/client";
import type { Connector, ConnectorKind, ConnectorTarget, ConnectorTest } from "../api/types";
import { codeOf } from "../lib/meetings";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { SaveButton } from "./Buttons";
import { Icon } from "./Icons";
import { Switch } from "./Switch";
import { SkeletonRows, SysEmpty, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";

/**
 * #92-1 (approved 17 Nov): System → Connections → Connectors. The Cloud AI providers row layout (`.prov`/`.prow`):
 * one row per Slack webhook / GitHub / Linear connector with its masked secret, target, On switch, Test, Edit and
 * Remove. The secret is sent on Save only and never comes back (`secret_hint`). Data: `/api/connectors*`.
 */

const KIND: Record<ConnectorKind, { pic: string; name: string; sub: string; what: string; field: string; ph: string; hint: string; vendor: string; verb: string }> = {
  slack_webhook: {
    pic: "SL", name: "Slack", sub: "Slack · incoming webhook", what: "webhook", field: "Webhook URL", ph: "https://hooks.slack.com/services/…", vendor: "Slack", verb: "remove",
    hint: "Slack → Apps → Incoming Webhooks → Add to a channel, then paste the URL. The URL is the secret: anyone with it can post there.",
  },
  github: {
    pic: "GH", name: "GitHub", sub: "GitHub · fine-grained token", what: "token", field: "Token", ph: "github_pat_…", vendor: "GitHub", verb: "revoke",
    hint: "Fine-grained token · Only select repositories · Issues: read & write. Nothing else is needed.",
  },
  linear: { pic: "LN", name: "Linear", sub: "Linear · personal API key", what: "key", field: "API key", ph: "lin_api_…", vendor: "Linear", verb: "revoke", hint: "Linear → Settings → API → Personal API keys. Save, then Test to pick the team." },
};
const ADD: ConnectorKind[] = ["slack_webhook", "github", "linear"];
const ADD_LABEL: Partial<Record<ConnectorKind, string>> = { slack_webhook: "Slack webhook", github: "GitHub", linear: "Linear" };
/** The backend's webhook check (docs/API-CONTRACT.md "Egress"). */
const WEBHOOK_RE = /^https:\/\/hooks\.slack\.com\/services\/[A-Za-z0-9/_-]+$/;
const REPO_RE = /^[A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100}$/;
const MAX_REPOS = 10;
/** The backend's GitHub issue label check (config.label): <= 50, no commas or control characters; empty = none. */
const ISSUE_LABEL_RE = /^[^\x00-\x1f\x7f,]{0,50}$/;
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** A saved secret is never prefilled: the field starts empty, and empty on Edit keeps the saved one. */
function SecretField({ id, label, value, onChange, placeholder, invalid, describedBy }: { id: string; label: string; value: string; onChange: (v: string) => void; placeholder: string; invalid: boolean; describedBy: string }) {
  const [show, setShow] = useState(false);
  return (
    <label className="field" htmlFor={id}>
      <span className="sr">{label}</span>
      <input id={id} type={show ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} autoComplete="off" spellCheck={false} autoFocus placeholder={placeholder} aria-invalid={invalid} aria-describedby={describedBy} />
      <button type="button" className="show" aria-controls={id} aria-pressed={show} onClick={() => setShow((s) => !s)}>
        {show ? "Hide" : "Show"}
      </button>
    </label>
  );
}

function TestResult({ c, res, busy }: { c: Pick<Connector, "kind" | "has_secret" | "config" | "last_test">; res: ConnectorTest | null; busy: boolean }) {
  const k = KIND[c.kind];
  if (!c.has_secret) return <span className="tres none">add the {k.what} first</span>;
  if (busy) return <span className="tres none">testing…</span>;
  const t = res ?? c.last_test;
  if (!t) return <span className="tres none">not tested</span>;
  if (t.ok) {
    if (c.kind === "slack_webhook") return <span className="tres ok" title="Slack answered no_text: the webhook is live and nothing was posted">✓ ok · nothing posted</span>;
    if (c.kind === "github") {
      const n = c.config.repos?.length ?? 0;
      return <span className="tres ok" title="Found with issues on. Write access is only proven by the first send.">✓ {n} repo{n === 1 ? "" : "s"} found</span>;
    }
    return <span className="tres ok">✓ ok</span>;
  }
  const text = t.error === "secret_rejected" ? (c.kind === "slack_webhook" ? "webhook not found" : `${k.what} rejected`) : t.error === "rate_limited" ? "too many tests · wait a minute" : "test failed";
  return <span className="tres bad" title={t.error ?? undefined}>✗ {text}</span>;
}

function target(c: Connector | null, kind: ConnectorKind, teams: ConnectorTarget[] | null): [string, string] {
  if (kind === "slack_webhook") return c ? ["Webhook channel", "the channel is fixed by the webhook"] : ["—", "set by the webhook"];
  if (kind === "github") {
    const repos = c?.config.repos ?? [];
    const lbl = c?.config.label ? ` · label ${c.config.label}` : "";
    return [repos.length ? repos.join(", ") : "no repos yet", `${repos.length} repo${repos.length === 1 ? "" : "s"}${lbl}`];
  }
  const team = c?.config.team_id;
  return [team ? teams?.find((t) => t.id === team)?.name ?? "Team set" : "no team yet", "team picked after Test"];
}

/** One connector row; `c` null = the not-yet-saved row of `kind` (the Add form). */
function ConnectorRow({ c, kind, onSaved, onRemoved, onCancelAdd }: { c: Connector | null; kind: ConnectorKind; onSaved: (n: Connector) => void; onRemoved?: () => void; onCancelAdd?: () => void }) {
  const uid = useId();
  const k = KIND[kind];
  const [editing, setEditing] = useState(!c);
  const [confirming, setConfirming] = useState(false);
  const [label, setLabel] = useState(c?.label ?? "");
  const [issueLabel, setIssueLabel] = useState(c?.config.label ?? "");
  const [secret, setSecret] = useState("");
  const [repos, setRepos] = useState<string[]>(c?.config.repos ?? []);
  const [repo, setRepo] = useState("");
  const [team, setTeam] = useState(c?.config.team_id ?? "");
  const [teams, setTeams] = useState<ConnectorTarget[] | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "test" | "remove" | "toggle">("");
  const [res, setRes] = useState<ConnectorTest | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function run<T>(what: typeof busy, fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(what);
    setErr(null);
    try {
      return await fn();
    } catch (e) {
      setErr(errText(e));
      return undefined;
    } finally {
      setBusy("");
    }
  }

  const close = () => {
    setEditing(false);
    setSecret("");
    setRepo("");
    setErr(null);
    setRepos(c?.config.repos ?? []);
    setTeam(c?.config.team_id ?? "");
    setLabel(c?.label ?? "");
    setIssueLabel(c?.config.label ?? "");
    if (!c) onCancelAdd?.();
  };

  const badHook = kind === "slack_webhook" && !!secret.trim() && !WEBHOOK_RE.test(secret.trim());
  const pending = REPO_RE.test(repo.trim()) && !repos.includes(repo.trim()) && repos.length < MAX_REPOS ? [repo.trim()] : [];
  const nextRepos = [...repos, ...pending];
  const badLabel = kind === "github" && !ISSUE_LABEL_RE.test(issueLabel.trim());
  const reposChanged = kind === "github" && (nextRepos.join() !== (c?.config.repos ?? []).join() || issueLabel.trim() !== (c?.config.label ?? ""));
  const teamChanged = kind === "linear" && !!team && team !== (c?.config.team_id ?? "");
  const labelChanged = !!c && label.trim() !== c.label;
  const dirty = c ? !!secret.trim() || reposChanged || teamChanged || labelChanged : !!secret.trim();

  function addRepo() {
    if (!pending.length) return;
    setRepos(nextRepos);
    setRepo("");
  }

  async function save() {
    // config is replaced whole: no `label` clears the issue label
    const config = kind === "github" ? { repos: nextRepos, ...(issueLabel.trim() ? { label: issueLabel.trim() } : {}) } : kind === "linear" && team ? { team_id: team } : undefined;
    const n = await run("save", () =>
      c
        ? api.updateConnector(c.id, { ...(labelChanged ? { label: label.trim() } : {}), ...(secret.trim() ? { secret: secret.trim() } : {}), ...((reposChanged || teamChanged) && config ? { config } : {}) })
        : api.addConnector({ kind, secret: secret.trim(), ...(label.trim() ? { label: label.trim() } : {}), ...(config ? { config } : {}) }),
    );
    if (!n) return;
    setLabel(n.label);
    setIssueLabel(n.config.label ?? "");
    setSecret("");
    setRepo("");
    setEditing(false);
    onSaved(n);
  }

  async function test() {
    if (!c) return;
    setBusy("test");
    setErr(null);
    let r: ConnectorTest;
    try {
      r = await api.testConnector(c.id);
    } catch (e) {
      // 429 rate_limited and friends read as a failed test, not a broken row
      r = { ok: false, error: codeOf(e) ?? (e instanceof ApiError ? "send_failed" : errText(e)) };
    }
    setRes(r);
    setBusy("");
    onSaved({ ...c, last_test: { ok: r.ok, at: new Date().toISOString(), error: r.error } });
    if (r.ok && kind === "linear") {
      try {
        setTeams(await api.connectorTargets(c.id));
      } catch (e) {
        setErr(errText(e));
      }
    }
  }

  async function toggle(on: boolean) {
    if (!c) return;
    const n = await run("toggle", () => api.updateConnector(c.id, { enabled: on }));
    if (n) onSaved(n);
  }

  async function remove() {
    if (!c) return;
    const ok = await run("remove", () => api.removeConnector(c.id).then(() => true));
    if (ok) onRemoved?.();
  }

  const [tg, tgs] = target(c, kind, teams);
  const name = c?.label ?? k.name;
  const hintId = `${uid}-hint`;
  return (
    <li className={editing ? "editing" : undefined}>
      <div className="prow">
        <div className="pname">
          <span className="pic" aria-hidden="true">{k.pic}</span>
          <div>
            <b>{name}</b>
            <small>{k.sub}</small>
          </div>
        </div>
        {c?.has_secret ? (
          <span className="kst on"><span className="dot" />{k.what} saved <code>{c.secret_hint ?? "••••"}</code></span>
        ) : (
          <span className="kst off"><span className="dot" />no {k.what}</span>
        )}
        <div className="cn-tg">{tg}<small>{tgs}</small></div>
        <Switch className="cn-sw" checked={!!c?.enabled} disabled={!c || busy === "toggle"} onChange={(v) => void toggle(v)} label={`${name} on`} />
        <div className="ptest">
          <button type="button" className="btn sm" disabled={!c?.has_secret || busy === "test"} onClick={() => void test()}>
            {busy === "test" && <span className="spin" aria-hidden="true" />}Test
          </button>
          <span aria-live="polite"><TestResult c={c ?? { kind, has_secret: false, config: {}, last_test: null }} res={res} busy={busy === "test"} /></span>
        </div>
        <div className="pacts">
          <button type="button" className="btn sm ghost" aria-expanded={editing} onClick={() => (editing ? close() : setEditing(true))} style={editing ? { color: "var(--primary)" } : undefined}>
            Edit
          </button>
          {c && <button type="button" className="btn sm ghost danger" aria-expanded={confirming} onClick={() => setConfirming(true)}>Remove</button>}
        </div>
      </div>
      {editing && (
        <div className="pedit">
          <label className="field narrow"><span className="sr">Label</span><input value={label} onChange={(e) => setLabel(e.target.value)} placeholder={k.name} maxLength={80} /></label>
          <span className="lab">{c?.has_secret ? `New ${k.what}` : k.field}</span>
          <SecretField id={`${uid}-sec`} label={`${name} ${k.field}`} value={secret} onChange={setSecret} placeholder={c?.has_secret ? `${k.ph} (leave empty to keep ${c.secret_hint ?? "it"})` : k.ph} invalid={badHook} describedBy={hintId} />
          {kind === "github" && (
            <>
              <span id={hintId} className="cn-hint">{k.hint}</span>
              <span className="lab">Repos</span>
              <span className="cn-repos">
                {repos.map((r) => (
                  <span className="nt-chip" key={r}>{r} <button type="button" aria-label={`Remove ${r}`} onClick={() => setRepos((l) => l.filter((x) => x !== r))}>×</button></span>
                ))}
                {repos.length < MAX_REPOS && (
                  <label className="field narrow">
                    <span className="sr">Add a repo</span>
                    <input value={repo} onChange={(e) => setRepo(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addRepo(); } }} onBlur={addRepo} placeholder="owner/repo" spellCheck={false} aria-invalid={!!repo.trim() && !REPO_RE.test(repo.trim())} />
                  </label>
                )}
              </span>
              <span className="lab">Label</span>
              <label className="field narrow">
                <span className="sr">Issue label</span>
                <input value={issueLabel} onChange={(e) => setIssueLabel(e.target.value)} placeholder="from-notes" maxLength={50} spellCheck={false} aria-invalid={badLabel} />
              </label>
            </>
          )}
          {kind === "linear" && teams && teams.length > 0 && (
            <>
              <span className="lab" id={`${uid}-team`}>Team</span>
              <select className="sel" aria-labelledby={`${uid}-team`} value={team} onChange={(e) => setTeam(e.target.value)}>
                {!team && <option value="">Pick a team</option>}
                {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </>
          )}
          <SaveButton dirty={dirty} busy={busy === "save"} invalid={badHook || badLabel} cleanLabel="Save" onClick={() => void save()} />
          <button type="button" className="btn sm" onClick={close}>Cancel</button>
          {kind === "github" ? (
            <span className={`cn-hint${badLabel ? " bad" : ""}`} role={badLabel ? "alert" : undefined}>
              {badLabel ? "The issue label is one GitHub label: no commas or control characters." : `Up to ${MAX_REPOS} repos. Send refuses any repo not listed here.`}
            </span>
          ) : (
            <span id={hintId} className={`cn-hint${badHook ? " bad" : ""}`} role={badHook ? "alert" : undefined}>
              {badHook ? "That isn't a Slack webhook — it must start with https://hooks.slack.com/services/" : k.hint}
            </span>
          )}
        </div>
      )}
      {confirming && c && (
        <div className="cn-del" role="alert">
          <span><b>Remove {c.label}?</b> The {k.what} is deleted from this app. {k.vendor} keeps it — {k.verb} it there too if it leaked.</span>
          <span className="end">
            <button type="button" className="btn sm" autoFocus onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy === "remove"} onClick={() => void remove()}>Remove</button>
          </span>
        </div>
      )}
      {err && <div className="perr" role="alert">{err}</div>}
    </li>
  );
}

function AddMenu({ onPick }: { onPick: (k: ConnectorKind) => void }) {
  const m = useProviderMenu();
  return (
    <span ref={m.wrap}>
      <button ref={m.toggle} type="button" className="btn sm addbtn" aria-haspopup="menu" aria-expanded={m.open} onClick={() => m.setOpen((o) => !o)}>
        <span aria-hidden="true">+</span>Add connector ▾
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={220} align="start">
          <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="Add connector">
            {ADD.map((k) => (
              <button key={k} type="button" role="menuitem" onClick={() => { m.setOpen(false); onPick(k); }}>{ADD_LABEL[k]}</button>
            ))}
          </div>
        </PortalMenu>
      )}
    </span>
  );
}

/** System page › Connections › Connectors. */
export function ConnectorsCard() {
  const [list, setList] = useState<Connector[] | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [adding, setAdding] = useState<ConnectorKind | null>(null);

  const load = useCallback(async () => {
    try {
      setList(await api.connectors());
      setLoadErr(null);
    } catch (e) {
      // An older app has no connectors: no tile, no card.
      if (e instanceof ApiError && e.status === 404) setMissing(true);
      else setLoadErr(errText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const on = list?.filter((c) => c.enabled).length ?? 0;
  const names = [...new Set(list?.map((c) => KIND[c.kind].name))].join(" · ");
  useTileReport(
    "connectors",
    missing ? "hidden"
    : !list ? (loadErr ? { tone: "bad", word: "Couldn't load" } : { loading: true })
    : list.length ? { tone: on ? "ok" : "off", word: `${on} on`, value: names }
    : { tone: "off", word: "None", value: "send notes to Slack or issues" },
  );

  const put = (n: Connector) => setList((l) => (l?.some((x) => x.id === n.id) ? l.map((x) => (x.id === n.id ? n : x)) : [...(l ?? []), n]));

  if (missing) return null;
  return (
    <section className="card" aria-labelledby="h-conn" style={{ gridColumn: "1 / -1" }}>
      <div className="ch">
        <h2 id="h-conn">Connectors</h2>
        <span className="note left">send a note to Slack, GitHub or Linear — only when you press Send</span>
      </div>
      {loadErr && <SysError onRetry={() => void load()}>Couldn't load connectors: {loadErr}</SysError>}
      {!list && !loadErr ? (
        <SkeletonRows rows={3} label="Loading connectors…" />
      ) : list && !list.length && !adding ? (
        <SysEmpty
          title="No connectors yet"
          icon={<Icon name="ext" />}
          action={ADD.map((k) => <button key={k} type="button" className="btn" onClick={() => setAdding(k)}>+ {ADD_LABEL[k]}</button>)}
        >
          Send a note's summary to a Slack channel, or turn its to-dos into GitHub or Linear issues. Nothing is sent until you press Send on a note.
        </SysEmpty>
      ) : list ? (
        <ul className="prov">
          {adding && <ConnectorRow key={`new:${adding}`} c={null} kind={adding} onSaved={(n) => { put(n); setAdding(null); }} onCancelAdd={() => setAdding(null)} />}
          {list.map((c) => (
            <ConnectorRow key={c.id} c={c} kind={c.kind} onSaved={put} onRemoved={() => setList((l) => l?.filter((x) => x.id !== c.id) ?? l)} />
          ))}
          <li className="padd"><AddMenu onPick={setAdding} /></li>
        </ul>
      ) : null}
      <div className="foot">Secrets stay in the app's local volume and are never shown again in full. Test never posts. A note leaves this machine only from its Send dialog, after you see exactly what goes.</div>
    </section>
  );
}
