/**
 * Change 49 (approved 2026-10-26, built as B2): **Add a model…** — one custom GGUF from Hugging Face.
 *
 * The dialog asks four questions, one per step (spec `p49-custom-models.md` §3): the source, the repository,
 * the file, and the licence + this card. Everything here is pure: the parsing of the field, the step gates,
 * the worker's `inspect` payload normalised, and the sentences the steps print. The dialog
 * (`components/AddModelDialog.tsx`) only holds state and renders this.
 *
 * Rules this module keeps:
 * - **The worker's sentence wins.** A refusal it can send is copied here character for character
 *   (`worker/cuda/textcustom.py`), so a client-side check and a 422 can never show two different sentences.
 * - **Nothing is downloaded or preferred here.** `Add model` never selects the model (49/Q3): adding is not
 *   switching.
 * - **No figure is invented.** The VRAM fit line uses the file's own size and the card's own total; a peak the
 *   worker cannot derive stays unsaid.
 */
import { fmtGB } from "./format";
import { mbGb } from "./vram";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);

const MB = 1024 ** 2;

// ------------------------------------------------------------------ sentences (the worker's own wording)

export const BAD_REPO = "That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.";
export const FILE_URL = "That's a file link. Open the repository page and paste its address instead.";
export const HOST_REFUSED = "That link isn't on huggingface.co — paste an owner/name or a huggingface.co address.";
export const FILE_GONE = "That file is not in the repository at this revision any more. Open the repository again.";
export const NO_LICENCE = "Hugging Face doesn't name a licence for this repository, so the model can't be added.";
/** Only for a payload that is not an `inspect` answer at all — the worker always sends one of its own. */
export const UNREADABLE = "Couldn't read the worker's answer — try again.";

/** `This model needs 16 GB VRAM — this card has 8.0 GB.` (the design's §6-10 refusal). */
export const tooBigForCard = (needMb: number, cardMb: number, memWord: string) =>
  `This model needs ${mbGb(needMb)} GB ${memWord} — this card has ${fmtGB(cardMb * MB)} GB.`;

/** `Custom models are using 24 GB of 24 GB — remove one to add another.` (§6-11). */
export const budgetFull = (usedMb: number, totalMb: number) =>
  `Custom models are using ${mbGb(usedMb)} GB of ${mbGb(totalMb)} GB — remove one to add another.`;

/** `You can add up to 5 custom models — remove one first.` (§6-12; singular at a cap of one). */
export const capSentence = (maxModels: number) =>
  maxModels === 1
    ? "You can add up to 1 custom model — remove one first."
    : `You can add up to ${maxModels} custom models — remove one first.`;

// ------------------------------------------------------------------ step 2 · the repository field

const HUB_HOSTS = ["huggingface.co", "www.huggingface.co"];
/** One path segment of a repository id — the worker's `_bad_segment`, mirrored so both refuse the same input. */
const SEGMENT = /^[\w.-]+$/;
const REVISION = /^[\w./-]+$/;
const FILE_MARKERS = new Set(["resolve", "blob", "raw"]);

export type RepoRefusalCode = "bad_repo" | "file_url" | "host";

export type RepoInput =
  | { ok: true; repo: string; revision: string | null }
  | { ok: false; error: string; code: RepoRefusalCode };

/**
 * The repository field, normalised the way the worker's `parse_repo` does it (49b + the owner's build note 3):
 * `owner/name`, a `huggingface.co` address, or `…/tree/<rev>`. A pasted `…/resolve/main/x.gguf` link is the
 * classic mistake and gets the file-link sentence; any other host is refused; anything else the id sentence.
 *
 * Deliberately not a URL builder: the console never fetches the Hub, it only tells the owner what it typed.
 */
export function parseRepoInput(value: string): RepoInput {
  const bad: RepoInput = { ok: false, error: BAD_REPO, code: "bad_repo" };
  const raw = String(value ?? "").trim().split("?")[0].split("#")[0].trim().replace(/\/+$/, "");
  if (!raw) return bad;

  let segments: string[];
  const cut = raw.indexOf("://");
  if (cut >= 0) {
    const scheme = raw.slice(0, cut).trim().toLowerCase();
    if (scheme !== "http" && scheme !== "https") return { ok: false, error: HOST_REFUSED, code: "host" };
    const rest = raw.slice(cut + 3);
    const slash = rest.indexOf("/");
    // `user:pass@host:port` is the worker's own order: last `@`, then the port.
    const host = (slash >= 0 ? rest.slice(0, slash) : rest).split("@").pop()!.split(":")[0].trim().toLowerCase();
    if (!HUB_HOSTS.includes(host)) return { ok: false, error: HOST_REFUSED, code: "host" };
    segments = (slash >= 0 ? rest.slice(slash + 1) : "").split("/").filter(Boolean);
  } else {
    segments = raw.split("/").filter(Boolean);
    // `huggingface.co/owner/name` typed without a scheme is the same address, not a two-word repo id.
    if (segments.length && HUB_HOSTS.includes(segments[0].trim().toLowerCase())) segments = segments.slice(1);
  }

  const lower = segments.map((s) => s.toLowerCase());
  const lastIsFile = lower.length > 0 && lower[lower.length - 1].endsWith(".gguf");
  if (lastIsFile || lower.slice(2).some((s) => FILE_MARKERS.has(s))) {
    return { ok: false, error: FILE_URL, code: "file_url" };
  }

  let revision: string | null = null;
  if (segments.length >= 4 && lower[2] === "tree") {
    revision = segments.slice(3).join("/").replace(/\/+$/, "");
    segments = segments.slice(0, 2);
    if (!revision || !validRevision(revision)) return bad;
  }

  if (segments.length !== 2) return bad;
  for (const seg of segments) {
    if (!seg || seg === "." || seg === ".." || seg.startsWith(".") || seg.includes("..") || seg.length > 96) return bad;
    if (!SEGMENT.test(seg)) return bad;
  }
  const owner = segments[0];
  let name = segments[1];
  if (name.toLowerCase().endsWith(".git")) {
    name = name.slice(0, -4);
    if (!name) return bad;
  }
  return { ok: true, repo: `${owner}/${name}`, revision };
}

/** A branch, tag or commit: no escaping, no query trick, no leading dash (the worker's `_validate_revision`). */
function validRevision(rev: string): boolean {
  return rev.length <= 200 && !rev.startsWith("-") && !rev.includes("..") && !rev.startsWith("/") && REVISION.test(rev);
}

// ------------------------------------------------------------------ the inspect payload

export interface CustomLicence {
  /** The Hub's licence id (`apache-2.0`); `other` is allowed when it also names itself (49c). */
  id: string | null;
  name: string | null;
  url: string | null;
  /** The worker's own answer to "may this be added at all" — the tick cannot override it. */
  named: boolean;
}

export interface CustomFile {
  name: string;
  sizeBytes: number;
  /** The worker's own MB figure for the file (`size_mb`), which step 4 quotes. */
  sizeMb: number;
  quant: string | null;
  arch: string | null;
  /** The trained context the GGUF header declares, in tokens. */
  contextLength: number | null;
  single: boolean;
  sha256: string | null;
  headerRead: boolean;
  /** The id the worker would mint for this file (`custom-<slug>-<sha8>`). */
  id: string | null;
  installed: boolean;
  blockedCode: string | null;
  /** The worker's own sentence for a file it would refuse — step 3 prints it verbatim. */
  blockedReason: string | null;
}

export interface CustomDisk {
  usedMb: number;
  /** The **cap** for all custom models (24 GiB by default), never the volume's free space. */
  totalMb: number;
  models: number;
  maxModels: number;
  maxFileMb: number;
  freeDiskMb: number | null;
}

export interface CustomInspect {
  repo: string;
  repoUrl: string | null;
  /** The commit this repository resolved to — what the entry and the download are pinned to (49f). */
  revision: string;
  /** Its first seven characters, the ones step 4 shows. */
  revisionShort: string;
  requestedRevision: string | null;
  licence: CustomLicence;
  files: CustomFile[];
  disk: CustomDisk;
  /** The worker's own notes (unread GGUF headers, only the first N files read). Printed, never reworded. */
  warnings: string[];
}

function normaliseFile(raw: Record<string, unknown>): CustomFile | null {
  const name = str(raw.name);
  if (!name) return null;
  const sizeBytes = num(raw.size) ?? 0;
  return {
    name,
    sizeBytes,
    sizeMb: num(raw.size_mb) ?? Math.round(sizeBytes / MB),
    quant: str(raw.quant),
    arch: str(raw.arch),
    contextLength: num(raw.context),
    single: raw.single !== false,
    sha256: str(raw.sha256),
    headerRead: raw.header_read === true,
    id: str(raw.id),
    installed: raw.installed === true,
    blockedCode: str(raw.blocked_code),
    blockedReason: str(raw.blocked_reason),
  };
}

/** `POST /api/textmodel/custom/inspect` normalised; `null` when this is not an inspect answer at all. */
export function normaliseInspect(raw: unknown): CustomInspect | null {
  if (!isObj(raw)) return null;
  const repo = str(raw.repo);
  const revision = str(raw.revision);
  if (!repo || !revision) return null;
  const lic = isObj(raw.licence) ? raw.licence : {};
  const disk = isObj(raw.disk) ? raw.disk : {};
  const files = Array.isArray(raw.files) ? raw.files.filter(isObj).flatMap((f) => {
    const row = normaliseFile(f);
    return row ? [row] : [];
  }) : [];
  const warnings = Array.isArray(raw.warnings)
    ? raw.warnings.filter((w): w is string => typeof w === "string" && !!w.trim())
    : [];
  return {
    repo,
    repoUrl: str(raw.repo_url),
    revision,
    revisionShort: str(raw.revision_short) ?? revision.slice(0, 7),
    requestedRevision: str(raw.requested_revision),
    licence: {
      id: str(lic.id),
      name: str(lic.name),
      url: str(lic.url),
      // Absent on a worker older than the block: the tick is only required when a licence *is* named, and
      // "named" is what the worker decides (a repo with no licence cannot be added, 49c).
      named: lic.named === true,
    },
    files,
    disk: {
      usedMb: num(disk.used_mb) ?? 0,
      totalMb: num(disk.total_mb) ?? 0,
      models: num(disk.models) ?? 0,
      maxModels: num(disk.max_models) ?? 0,
      maxFileMb: num(disk.max_file_mb) ?? 0,
      freeDiskMb: num(disk.free_disk_mb),
    },
    warnings,
  };
}

// ------------------------------------------------------------------ the four steps

export type AddStep = 1 | 2 | 3 | 4;

/** The header's chip: `Step 2 of 4 · Repository`. */
export const STEP_WORD: Record<AddStep, string> = {
  1: "Source",
  2: "Repository",
  3: "File",
  4: "Licence and this card",
};

/** `Step 4 of 4` — the phone chip. The question itself is the body's `<h4>`, and the full chip stays the
 *  live region's accessible name (design §9), so the short form loses nothing for a screen reader. */
export const stepShort = (step: AddStep): string => `Step ${step} of 4`;

export const stepChip = (step: AddStep): string => `${stepShort(step)} · ${STEP_WORD[step]}`;

/** What the dialog holds. The repository, the revision and the file are the worker's answer, never a guess. */
export interface AddDraft {
  /** The field exactly as typed — the worker's id sentence is about *this*, so it is never normalised on the fly. */
  repoInput: string;
  /** `owner/name` as the worker resolved it; null until step 2 has answered. */
  repo: string | null;
  /** The **commit** the repository resolved to: step 4 adds this, not `main` (49f). */
  revision: string | null;
  file: string | null;
  licenceAck: boolean;
}

export const EMPTY_DRAFT: AddDraft = { repoInput: "", repo: null, revision: null, file: null, licenceAck: false };

/** What step 4 may say about the machine: the card's own figures, never a band the console invented. */
export interface AddCard {
  /** `builtin.total_mb` — the only number a fit sentence may use. */
  totalMb: number | null;
  /** `VRAM` on a CUDA card, `unified memory` on a Mac (the card's own word). */
  memWord: string;
  /** The panel's shipped verdict line (`8.0 GB VRAM · fits if Whisper is unloaded`), reused verbatim. */
  line: string | null;
}

export interface AddGate {
  inspect: CustomInspect | null;
  card: AddCard;
}

/** The inspect row the draft names, if it is still in the list. */
export function chosenFile(draft: AddDraft, inspect: CustomInspect | null): CustomFile | null {
  if (!inspect || !draft.file) return null;
  return inspect.files.find((f) => f.name === draft.file) ?? null;
}

/** The worker's own sentence for a file it would refuse; `null` means the row can be picked. */
export function fileBlockReason(file: CustomFile | null | undefined): string | null {
  const reason = file?.blockedReason?.trim();
  return reason ? reason : null;
}

/** The first file a picker may select, so step 3 opens with a usable row when one exists. */
export function firstAllowed(files: CustomFile[]): CustomFile | null {
  return files.find((f) => !fileBlockReason(f) && f.single) ?? null;
}

/**
 * Everything step 4 can refuse, in the order §6 lists it. `null` = the file may be added.
 *
 * The caps are the worker's numbers from its own `disk` block; nothing is recomputed, and the fit test uses
 * the file's size against the card's own total — the only two figures both sides agree on for a GGUF whose
 * KV cost llama.cpp has not measured yet (49c).
 */
export function addBlocker(draft: AddDraft, gate: AddGate): string | null {
  const ins = gate.inspect;
  if (!ins) return null;
  const file = chosenFile(draft, ins);
  if (!file) return FILE_GONE;
  const blocked = fileBlockReason(file);
  if (blocked) return blocked;
  if (!ins.licence.named) return NO_LICENCE;
  const total = gate.card.totalMb;
  if (total != null && total > 0 && file.sizeMb > total) return tooBigForCard(file.sizeMb, total, gate.card.memWord);
  const { disk } = ins;
  if (disk.maxModels > 0 && disk.models >= disk.maxModels) return capSentence(disk.maxModels);
  if (disk.totalMb > 0 && disk.usedMb + file.sizeMb > disk.totalMb) return budgetFull(disk.usedMb, disk.totalMb);
  return null;
}

/** `Add model` is off until the tick, and stays off while step 4 has a reason to refuse (49c). */
export function canAdd(draft: AddDraft, gate: AddGate): boolean {
  return draft.licenceAck === true && addBlocker(draft, gate) === null;
}

/** The footer's primary, per step: enabled only when that step's question has an answer. */
export function stepValid(step: AddStep, draft: AddDraft, gate: AddGate): boolean {
  switch (step) {
    case 1:
      // Hugging Face is the only source in v1 and it is preselected, so step 1 is one keystroke (49a).
      return true;
    case 2:
      return parseRepoInput(draft.repoInput).ok;
    case 3: {
      const file = chosenFile(draft, gate.inspect);
      if (!file) return false;
      return !fileBlockReason(file) && file.single;
    }
    case 4:
      return canAdd(draft, gate);
  }
}

// ------------------------------------------------------------------ step 4's two budget lines

/** `<n> GB of <cap> GB used` — what the card has now (`1.3 GB of 24 GB used`, 49/Q1 answer A). */
export function budgetLine(custom: { usedMb: number; totalMb: number } | null | undefined): string | null {
  if (!custom || !(custom.totalMb > 0)) return null;
  return `${mbGb(custom.usedMb)} GB of ${mbGb(custom.totalMb)} GB used`;
}

/**
 * `<n> GB of <cap> GB used after this model` — step 4's answer to "will this fit". When the model would
 * exceed the cap the sentence the owner needs is the cap's own (§6-11), which the error beside it carries;
 * this line then simply reports the cap as full.
 */
export function afterLine(
  custom: { usedMb: number; totalMb: number } | null | undefined,
  addMb: number,
): string | null {
  if (!custom || !(custom.totalMb > 0)) return null;
  const after = custom.usedMb + Math.max(0, addMb);
  if (after > custom.totalMb) return `${mbGb(custom.totalMb)} GB of ${mbGb(custom.totalMb)} GB used`;
  return `${mbGb(after)} GB of ${mbGb(custom.totalMb)} GB used after this model`;
}

// ------------------------------------------------------------------ step 3's rows

/**
 * `2.6 GB` — a file's size as the list shows it (the app's one GB formatter). A payload without a size says
 * `—` instead of `0.0 GB`: the worker always sends one, and a zero would read as a real 3-byte file.
 */
export function fileSize(file: CustomFile): string {
  return file.sizeBytes > 0 ? `${fmtGB(file.sizeBytes)} GB` : "—";
}

/** `qwen35 · 256K trained context` — the GGUF header's own facts, or nothing when it was not read. */
export function fileMeta(file: CustomFile): string {
  const ctx = file.contextLength != null && file.contextLength > 0 ? `${Math.round(file.contextLength / 1024)}K trained context` : "";
  return [file.arch, ctx].filter(Boolean).join(" · ");
}

/** `6 GGUF files · sizes from Hugging Face` — how many rows step 3 lists and where the sizes came from. */
export function filesLine(count: number): string {
  return `${count} GGUF ${count === 1 ? "file" : "files"} · sizes from Hugging Face`;
}

/* ------------------------------------------------------------------ step 3's dead end ------------------- */

/**
 * Step 3's way out (owner, 2026-10-29, live): a repository whose **every** file this worker's llama.cpp refuses
 * with `blocked_code: "arch"` — the vendored build has no such architecture at all, so all seven rows say the
 * same thing and none can be picked. The rows stay (each says why); this is the sentence above them, and the one
 * repository the note offers, which is small and one the worker's build reads.
 */
export const FALLBACK_REPO = "Qwen/Qwen2.5-0.5B-Instruct-GGUF";
export const FALLBACK_LABEL = "Try Qwen2.5 0.5B";

/** What the worker's build does cover, said as families rather than as an architecture list it may outgrow. */
const SUPPORTED_FAMILIES = "It supports Qwen, Llama, Gemma, Phi, Mistral and the other families it was built with.";

/** The architecture of a file the worker refused: the GGUF header's own `arch`, else its sentence's `lfm3`. */
function archNameOf(file: CustomFile): string | null {
  const arch = str(file.arch);
  if (arch) return arch;
  const m = /does not support\s+([\w.-]+)/i.exec(file.blockedReason ?? "");
  return m ? m[1] : null;
}

/**
 * `null` unless step 3 is a dead end of the *architecture* kind: at least one file, **no** file addable, and every
 * refused one refused as `arch`. A `split` file or one over the size cap is a different dead end with a different
 * way out (another quant in the same repository), so it gets no note.
 */
export function archDeadEnd(inspect: CustomInspect | null | undefined): { arch: string | null } | null {
  const files = inspect?.files ?? [];
  if (!files.length) return null;
  if (!files.every((f) => fileBlockReason(f) && f.blockedCode === "arch")) return null;
  return { arch: archNameOf(files[0]) };
}

/**
 * The note's sentence. The parenthetical is the architecture's own name — `(lfm3)` — and is **omitted** when the
 * payload does not carry it: a guess would be worse than the general sentence.
 */
export function archDeadEndNote(arch: string | null): string {
  const name = arch ? ` (${arch})` : "";
  return `This worker's llama.cpp can't load any file in this repository${name}. ${SUPPORTED_FAMILIES}`;
}

/**
 * The licence as the card names it (§6-9): the Hub's display name, or the id; `other` says so and keeps the
 * name the repository gave it (`Other — qwen-research`). `null` when the repository names none.
 */
export function licenceLabel(licence: CustomLicence | null | undefined): string | null {
  const name = licence?.name?.trim() || null;
  const id = licence?.id?.trim() || null;
  if (!name && !id) return null;
  if (id && id.toLowerCase() === "other") return name ? `Other — ${name}` : "Other";
  return name ?? id;
}

/**
 * Step 4's **This card** value: the panel's shipped verdict when it has one, else the card's own memory
 * figure, and `too small for this model` when the file provably cannot fit.
 */
export function cardLine(gate: AddGate, file: CustomFile | null): string {
  const { card } = gate;
  const head = card.line ?? (card.totalMb != null ? `${fmtGB(card.totalMb * MB)} GB ${card.memWord}` : card.memWord);
  const tooBig = card.totalMb != null && card.totalMb > 0 && file != null && file.sizeMb > card.totalMb;
  if (!tooBig) return head;
  // Keep the card's own first clause (`8.0 GB VRAM`) and replace the verdict with the honest one.
  const [figures] = head.split(" · ");
  return `${figures} · too small for this model`;
}
