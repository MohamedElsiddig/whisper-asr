import type { SearchHit } from "../api/types";
import { fmtChip } from "../lib/format";
import { hrefFor } from "../lib/router";
import { markedSnippet, rememberJump, viaOf } from "../lib/search";
import { hitClass, hitName } from "../lib/speakers";
import { textDir } from "./Transcript";

/** Change 35b (approved): 3 snippets per recording; the rest behind "Show N more". */
export const SNIPPETS_PER_GROUP = 3;

/** Change 41b: why this line is in the list. Text, not colour alone (`word` / `meaning`). */
const BADGE = {
  word: { label: "word", hint: "Contains your words" },
  meaning: { label: "meaning", hint: "Found by meaning — no words in common with your search" },
} as const;

/**
 * One snippet link (#35b anatomy): the timestamp, the words with the match marked, and — when a mixed list
 * holds both kinds — the word/meaning badge. Shared by History's search row (change 52b folded the Search
 * page into it); the markup and its accessible name are the ones #35b/#41b shipped.
 */
export function Snippet({ hit, query, mixed }: { hit: SearchHit; query: string; mixed: boolean }) {
  const dir = textDir(hit.snippet);
  const at = fmtChip(hit.start);
  const parts = markedSnippet(hit.snippet);
  const via = viaOf(hit);
  // The link's name carries the line itself: a bare "Open {file} at 13:32" would tell a screen
  // reader nothing about the match it just searched for. With badges it also says why it is here.
  // 78-14: who said it — a name chip before the words (and in the link's name).
  const who = hitName(hit.speaker);
  const label = `Open ${hit.filename} at ${at}${mixed ? `, ${BADGE[via].hint.toLowerCase()}` : ""}: ${who ? `${who} — ` : ""}${parts.map((p) => p.text).join("")}`;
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
        {who && <span className={`spk snspk ${hitClass(who)}`} dir="ltr" aria-hidden="true">{who}</span>}
        {parts.map((p, i) => (p.mark ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}
      </span>
    </a>
  );
}
