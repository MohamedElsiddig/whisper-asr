# #66 — The LM Studio proxy serves as LM Studio (proposed 2026-10-31)

Owner, 31 Oct: *"Expose /chat api endpoint in lmstudio in the lm proxy. And expose all other lm studio endpoints so it can
serve as lm studio."* Backend plan: `docs/HANDOFF.md` → "Mac task (owner, 31 Oct) — make the proxy serve **as** LM Studio"
(six groups, invariants). **Design only.** No backend or web code is written yet. Owner decisions in `../decisions.md` override this spec.

- Sheet: `p66-proxy-serve-lmstudio.html` (self-contained; toggles for theme, width, both choices, disclosure)
- Prototype: `../changes/66-proxy-serves-lmstudio.js` (`P66.apply({ steps, stored, read, open, recent })`)
- Captures: `../review-out/p66-proxy-serve-lmstudio/`, from `../tools/p66-review.cjs`, which is read-only against :8010 with addresses replaced by placeholders

## Purpose
The card today says **"Conversation proxy (LM Studio) · for Home Assistant's Local LLMs"** and lists, in one dense paragraph,
three passed-through APIs plus "…and neither is LM Studio's own chat". After the backend change, the proxy is the
LM Studio endpoint for the whole LAN. The card must say so at a glance, with three plain-language lines:
- what is forwarded;
- what needs the switch;
- what never passes.

The full route list sits behind a disclosure.

## Who / glance
The owner, on System → Connections. At a glance he needs to see:
1. It acts as LM Studio.
2. Loading, unloading and downloading need the switch.
3. Deleting never passes.

The route list is secondary.

## Changes (one at a time, each a separate yes/no)

| # | Change | Effort |
|---|---|---|
| 66a | **Header:** `Conversation proxy (LM Studio)` → **`LM Studio proxy`**. The note `for Home Assistant's Local LLMs` → **`serves as LM Studio for Home Assistant and other apps`** (the note stays hidden at phone width, as it is today). The switch's aria-label becomes `LM Studio proxy on`. | S |
| 66b | **`Passed through` row → `Serves` row:** three lines, each with an icon + word (colour is never the only signal) in a 150 px status column, plus a closed disclosure `Show every route (N)` holding a grouped table (What · Route · Passed to LM Studio). The full line copy and the table layout are below the table. | M |
| 66c | **Switch row covers download:** dt `Load and unload` → **`Manage models`**. Label: **`Let callers load, unload and download models`**. Hint: **`Off: these are refused. A download uses disk space on LM Studio's machine. Nothing is unloaded mid-answer.`** Same `allow_load` field; no new setting. | S |
| 66d | **Owner choice: stored responses.** This is one table row plus the Never line's wording. | — |
| 66e | **Owner choice: read surface.** This changes the read rows and the Forwarded line's wording. | — |
| 66f | **Footer and request names.** See the details below the table. | S |

**66b — the three lines**

| Status word | Line |
|---|---|
| ✓ **Forwarded** (`--green-ink`) | `Everything LM Studio answers — OpenAI-compatible (/v1/…), Anthropic Messages and LM Studio's own API (/api/v1/chat, /api/v0/…), including any read.` |
| ⬭ **With Manage models** (`--amber`) | `Loading, unloading and downloading models — only while Manage models is on.` |
| ✕ **Never** (`--red`) | `Deleting anything, stored responses too, and changing LM Studio's settings.` |

**66b — the route table**

- **Groups:** Chat and text (they take turns on the GPU) · Stored responses · Looking things up · Managing models · Never.
- **Status words in the table:** `Forwarded` / `Needs switch` / `Never`.
- **Footer line:** `The caller's key is never sent to LM Studio and the query string is dropped.`
- **Phone:** the table stacks to What + status on one line, with the route below. The summary is ≥ 44 px tall on a phone and ≥ 32 px on desktop.

**66f — footer and request names**

- **Other apps row:** a second copy row `Other apps  http://<host>:10320  Copy` under the Home Assistant URL, with the hint `Point any LM Studio or OpenAI client here (OpenAI clients add /v1). Same API key.`
- **Recent requests names:** new route keys get words:

  | Route key | Name shown |
  |---|---|
  | `native_chat` | LM Studio chat |
  | `v0_chat` | Chat (v0) |
  | `v0_completions` | Completions (v0) |
  | `embeddings` | Embeddings |
  | `v0_embeddings` | Embeddings (v0) |
  | `response_get` | Read response |
  | `response_cancel` | Stop response |
  | `response_delete` | Delete response |
  | `download` | Download model |
  | `native_read` | Model info |

  Today all of them show as `Other`.
- **Refused result:** the `load_disabled` result text becomes `Refused · Manage models is off`.

The route keys are proposals for the backend; whatever it ships, the label map follows it.

Recommended order: 66b → 66c → 66a → 66f, with choices 66d and 66e answered before 66b is built.

## Owner choices (plain options)

**Choice 1 — Stored responses** (answers LM Studio keeps, `/v1/responses/{id}`)
- **A (recommended):** apps can read a stored answer and stop one that is running; deleting one stays blocked. The Never line reads
  "Deleting anything, stored responses too…". Why: deleting is destructive, and today every DELETE is blocked by one rule.
- **B:** deleting a stored answer is forwarded too. Any allowed app holding the key can delete answers on LM Studio. The Never line reads
  "Deleting (except stored responses)…"; the table row turns ✓ Forwarded.

**Choice 2 — LM Studio's read (look-up) routes**
- **A (recommended):** every `GET` under `/api/v0/` and `/api/v1/` is forwarded as a passthrough, including reads that LM Studio adds later.
  The table shows one row: "Anything LM Studio lets you look at" (19 routes in total). Why: reads change nothing, and a new LM Studio version keeps
  working without an app update. Writes stay on the explicit list, so a management action cannot open up by accident.
- **B:** only a fixed list of reads is forwarded: models, model details and download progress. Any other LM Studio read gets "not found" until we add it.
  The table shows the three rows plus "Any other LM Studio read · Never" (21 routes in total).

**Where download sits:** under the existing switch (66c). There is no new switch.

## States
- **Proxy off:** the one-line hint stays. Proposed copy: `Apps on your network talk to LM Studio through this app, so speech and chat take turns on the GPU. Off: they call LM Studio directly.` This is not drawn, because the live proxy is on.
- **Not listening, loading, error, key, test:** no change (#64b–d).
- **Manage models on:** the amber line stays, because it describes what the switch controls, not its state. The switch shows the state.
- **Long content:** route paths wrap (`overflow-wrap:anywhere`), and the table never scrolls the page. Measured `scrollWidth == 390` at 390 px for every capture.

## Accessibility
- **Status:** every status is an icon + word, never colour alone.
  - Light: `--green-ink` (#0b7a53), `--amber` (#b54708) and `--red` (#c4320a) on white are all ≥ 4.5:1.
  - Dark: the dark tokens are ≥ 7:1.
- **Disclosure:** a native `<details>/<summary>` (keyboard and screen reader for free), with a visible focus ring.
- **Table:** has a caption, `scope=col` and `scope=colgroup` group headers.
- **Review-only markers:** the violet dashed "new" marker is for review only and **must not be built**.

## Implementation checklist (frontend, after approval)
- **`web/src/components/LmProxy.tsx` (`head`):**
  - h2/note copy (66a);
  - replace the `Passed through` dt/dd with the `Serves` row (66b);
  - relabel the `allow_load` row (66c);
  - add the Other apps copy row from `url` minus `/v1` (66f).
- **Drive the table from `GET /api/lm-proxy` `routes`:** today these are `always`, `switch_load` and `blocked` strings. Ask the backend for grouped rows, `{ group, what, method, path, status: "forwarded"|"switch"|"never" }`, so the UI never hardcodes the surface. Fall back to the three lines if the field is missing.
- **`web/src/lib/lmproxy.ts`:**
  - add the `ROUTE_WORDS` keys (66f);
  - `proxyOutcome("load_disabled")` → `Refused · Manage models is off`.
- **CSS:** reuse `.kv`, `.tres` colours, `.tw`, `.subh` and `.tag`. The new rules are the `p66-*` block in the prototype. **Do not** use the class `sw`: it collides with the global `.sw` toggle.
- **Tests:**
  - `lm-proxy*.test.tsx` pin the old "Passed through" copy and "Load and unload"; update them;
  - add a disclosure open/close test and a 390 px overflow test;
  - the route-table rows come from the API, not from constants.
- **Backend and docs (not UI):** L7 in `docs/HANDOFF.md` / `docs/plans/LAPTOP-GUIDE.md` expects `POST /api/v1/chat → 404`; that becomes "forwarded" (see HANDOFF).
