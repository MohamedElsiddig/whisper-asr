import type { SearchHit } from "../api/types";
import { fmtChip } from "../lib/format";
import { hrefFor } from "../lib/router";
import {
  PER_RECORDING_MAX,
  groupHits,
  hitMeta,
  isMixed,
  markedSnippet,
  mergeHits,
  rememberJump,
  viaOf,
  type SearchGroup,
} from "../lib/search";
import { Icon } from "./Icons";
import { textDir } from "./Transcript";

/** Change 35b (approved): 3 snippets per recording, the rest behind "Show N more". */
export const SNIPPETS_PER_GROUP = 3;

/** Change 41b: why this line is in the list. Text, not colour alone (`word` / `meaning`). */
const BADGE = {
  word: { label: "word", hint: "Contains your words" },
  meaning: { label: "meaning", hint: "Found by meaning — no words in common with your search" },
} as const;

function Snippet({ hit, query, mixed }: { hit: SearchHit; query: string; mixed: boolean }) {
  const dir = textDir(hit.snippet);
  const at = fmtChip(hit.start);
  const parts = markedSnippet(hit.snippet);
  const via = viaOf(hit);
  // The link's name carries the line itself: a bare "Open {file} at 13:32" would tell a screen
  // reader nothing about the match it just searched for. With badges it also says why it is here.
  const label = `Open ${hit.filename} at ${at}${mixed ? `, ${BADGE[via].hint.toLowerCase()}` : ""}: ${parts.map((p) => p.text).join("")}`;
  return (
    <a
      className="snip"
      href={hrefFor.job(hit.job_id, hit.start)}
      aria-label={label}
      title={`Open ${hit.filename} at ${at}`}
      // The URL only carries ?t=; this leaves the query for the note bar on the job page.
      onClick={() => rememberJump(query, hit.start)}
    >
      {mixed && (
        <span className={`mk ${via === "meaning" ? "sem" : "word"}`} title={BADGE[via].hint}>
          {BADGE[via].label}
        </span>
      )}
      <span className="tchip" aria-hidden="true">{at}</span>
      <span className="stxt" dir={dir} lang={dir === "rtl" ? "ar" : undefined}>
        {parts.map((p, i) => (p.mark ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}
      </span>
    </a>
  );
}

interface GroupProps {
  group: SearchGroup;
  query: string;
  /** Change 41b: the whole list holds both kinds, so every row says which one it is. */
  mixed: boolean;
  /** The rest of this recording's matches, once "Show N more" loaded them. */
  extra?: SearchHit[];
  busy?: boolean;
  error?: string;
  onShowMore: (jobId: string) => void;
}

function Group({ group, query, mixed, extra, busy, error, onShowMore }: GroupProps) {
  const all = mergeHits(group.hits, extra ?? []);
  const open = extra != null;
  const shown = open ? all : all.slice(0, SNIPPETS_PER_GROUP);
  // The control goes away once every match this API can return is on screen.
  const remaining = Math.max(0, group.matched - all.length);
  const canShowMore = remaining > 0 && all.length < PER_RECORDING_MAX;
  // The API caps one recording at PER_RECORDING_MAX snippets: say how many the chip counts but the
  // list cannot show, rather than hiding the control as if everything were on screen.
  const notShown = canShowMore ? 0 : remaining;
  return (
    <article className="sg" aria-label={group.filename}>
      <div className="sg-h">
        <a className="sg-f" href={hrefFor.job(group.job_id)} title={group.filename}>
          <Icon name="doc" />
          <span dir="auto">{group.filename}</span>
        </a>
        <span className="sg-n">{group.matched} {group.matched === 1 ? "match" : "matches"}</span>
        <span className="sg-m">{hitMeta(group)}</span>
      </div>
      <div className={`snips${mixed ? " mixed" : ""}`}>
        {shown.map((h, i) => <Snippet key={`${h.job_id}-${h.start}-${i}`} hit={h} query={query} mixed={mixed} />)}
      </div>
      {error ? (
        <div className="sg-err" role="alert">
          <span>Couldn't load the rest: {error}</span>
          <button type="button" className="btn sm" onClick={() => onShowMore(group.job_id)}>Retry</button>
        </div>
      ) : canShowMore ? (
        <button
          type="button"
          className="sg-more"
          aria-expanded={open}
          aria-busy={busy || undefined}
          disabled={busy}
          onClick={() => onShowMore(group.job_id)}
        >
          {busy ? "Loading…" : <>Show {remaining} more in this recording <Icon name="chev" /></>}
        </button>
      ) : notShown > 0 ? (
        <span className="sg-note">+{notShown} not shown</span>
      ) : null}
    </article>
  );
}

/** The result groups; the page owns the `.sres` box and the per-recording "show more" requests. */
export function SearchResults({
  hits,
  query,
  expanded = {},
  busy = {},
  errors = {},
  onShowMore,
}: {
  hits: SearchHit[];
  query: string;
  expanded?: Record<string, SearchHit[]>;
  busy?: Record<string, boolean>;
  errors?: Record<string, string>;
  onShowMore: (jobId: string) => void;
}) {
  // Change 41 review: the badge decision is taken from the initial page only. Including "Show N more"
  // hits flipped the grid from 2 to 3 columns mid-click; a group that only starts mixing after an
  // expansion keeps its layout (the 2-line clamp still hides nothing that was visible before).
  const mixed = isMixed(hits);
  return (
    <>
      {groupHits(hits).map((g) => (
        <Group
          key={g.job_id}
          group={g}
          query={query}
          mixed={mixed}
          extra={expanded[g.job_id]}
          busy={busy[g.job_id]}
          error={errors[g.job_id]}
          onShowMore={onShowMore}
        />
      ))}
    </>
  );
}
