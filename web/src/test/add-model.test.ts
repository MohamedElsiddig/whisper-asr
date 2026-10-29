import { describe, expect, it } from "vitest";
import {
  BAD_REPO,
  FILE_GONE,
  FILE_URL,
  HOST_REFUSED,
  NO_LICENCE,
  addBlocker,
  afterLine,
  archDeadEnd,
  archDeadEndNote,
  budgetFull,
  budgetLine,
  canAdd,
  capSentence,
  cardLine,
  fileBlockReason,
  fileMeta,
  fileSize,
  filesLine,
  firstAllowed,
  licenceLabel,
  normaliseInspect,
  parseRepoInput,
  stepChip,
  stepShort,
  stepValid,
  type AddCard,
  type AddDraft,
  type AddGate,
} from "../lib/addModel";
import {
  addedRow,
  customBudget,
  customFacts,
  customGroup,
  mbGb,
  normaliseBuiltin,
  stemLabel,
} from "../lib/vram";

const GiB = 1024 ** 3;

/* ------------------------------------------------------------------ #49 test data (sample only) -------- */

const file = (o: Partial<Record<string, unknown>> = {}) => ({
  name: "Qwen3.5-4B-Q4_K_M.gguf",
  size: 2.6 * GiB,
  size_mb: 2662,
  quant: "Q4_K_M",
  arch: "qwen35",
  context: 262144,
  single: true,
  sha256: "a".repeat(64),
  header_read: true,
  id: "custom-qwen3-5-4b-q4-k-m-ab12cd34",
  installed: false,
  blocked_code: null,
  blocked_reason: null,
  ...o,
});

const inspectRaw = (o: Record<string, unknown> = {}) => ({
  source: "hf",
  repo: "unsloth/Qwen3.5-4B-GGUF",
  repo_url: "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF",
  revision: "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567",
  revision_short: "7f3c1a2",
  requested_revision: "main",
  licence: { id: "apache-2.0", name: "Apache-2.0", url: "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/blob/main/README.md", named: true },
  files: [file(), file({ name: "Qwen3.5-4B-Q5_K_M.gguf", quant: "Q5_K_M", size_mb: 3174, size: 3.1 * GiB })],
  disk: { used_mb: 1331, total_mb: 24576, models: 1, max_models: 5, max_file_mb: 12288, free_disk_mb: 90000 },
  warnings: [],
  ...o,
});

const gateOf = (raw: Record<string, unknown> = {}, card: Partial<AddCard> = {}): AddGate => ({
  inspect: normaliseInspect(inspectRaw(raw)),
  card: { totalMb: 8192, memWord: "VRAM", line: "8.0 GB VRAM · fits if Whisper is unloaded", ...card },
});

const draftOf = (o: Partial<AddDraft> = {}): AddDraft => ({
  repoInput: "unsloth/Qwen3.5-4B-GGUF",
  repo: "unsloth/Qwen3.5-4B-GGUF",
  revision: "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567",
  file: "Qwen3.5-4B-Q4_K_M.gguf",
  licenceAck: false,
  ...o,
});

/* ------------------------------------------------------------------ step 2 · the repository field ------ */

describe("#49 step 2: the repository field", () => {
  const ACCEPTED: Array<[string, string, { repo: string; revision: string | null }]> = [
    ["an id", "unsloth/Qwen3.5-4B-GGUF", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["a https URL", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["a host without a scheme", "huggingface.co/unsloth/Qwen3.5-4B-GGUF", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["a trailing slash", "unsloth/Qwen3.5-4B-GGUF/", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["a query string", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF?tab=files", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["a .git suffix", "unsloth/Qwen3.5-4B-GGUF.git", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: null }],
    ["/tree/main", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/main", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: "main" }],
    ["/tree/<sha>", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/7f3c1a2", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: "7f3c1a2" }],
    ["a branch with a slash", "unsloth/Qwen3.5-4B-GGUF/tree/release/v2", { repo: "unsloth/Qwen3.5-4B-GGUF", revision: "release/v2" }],
  ];
  it.each(ACCEPTED)("accepts %s", (_label, typed, want) => {
    expect(parseRepoInput(typed)).toEqual({ ok: true, ...want });
  });

  const REFUSED: Array<[string, string, string]> = [
    ["a resolve URL", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf", FILE_URL],
    ["a blob URL", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/blob/main/README.md", FILE_URL],
    ["a bare file path", "unsloth/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q4_K_M.gguf", FILE_URL],
    ["another host", "https://gitlab.com/unsloth/Qwen3.5-4B-GGUF", HOST_REFUSED],
    ["a non-http scheme", "file:///tmp/Qwen3.5-4B-GGUF", HOST_REFUSED],
    ["an empty field", "   ", BAD_REPO],
    ["one segment", "unsloth", BAD_REPO],
    ["three segments", "unsloth/Qwen3.5/4B", BAD_REPO],
    ["a space in the name", "unsloth/Qwen 3.5", BAD_REPO],
    ["a leading dot", "unsloth/.hidden", BAD_REPO],
    ["a traversal", "unsloth/..", BAD_REPO],
  ];
  it.each(REFUSED)("refuses %s with the worker's sentence", (_label, typed, sentence) => {
    const parsed = parseRepoInput(typed);
    if (parsed.ok) throw new Error(`expected a refusal for ${typed}`);
    expect(parsed.error).toBe(sentence);
  });

  it("the sentences are the worker's own wording", () => {
    expect(BAD_REPO).toBe("That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.");
    expect(FILE_URL).toBe("That's a file link. Open the repository page and paste its address instead.");
    expect(HOST_REFUSED).toBe("That link isn't on huggingface.co — paste an owner/name or a huggingface.co address.");
  });
});

/* ------------------------------------------------------------------ the four steps --------------------- */

describe("#49: the four steps", () => {
  it("step 1 is one keystroke: Hugging Face is the only source and it is preselected", () => {
    expect(stepValid(1, draftOf({ repoInput: "" }), gateOf())).toBe(true);
    expect(stepShort(1)).toBe("Step 1 of 4");
    expect(stepShort(4)).toBe("Step 4 of 4");
    expect(stepChip(1)).toBe("Step 1 of 4 · Source");
    expect(stepChip(2)).toBe("Step 2 of 4 · Repository");
    expect(stepChip(3)).toBe("Step 3 of 4 · File");
    expect(stepChip(4)).toBe("Step 4 of 4 · Licence and this card");
  });

  it("step 2 needs something the field can normalise", () => {
    expect(stepValid(2, draftOf({ repoInput: "" }), gateOf())).toBe(false);
    expect(stepValid(2, draftOf({ repoInput: "unsloth" }), gateOf())).toBe(false);
    expect(stepValid(2, draftOf({ repoInput: "https://huggingface.co/x/y.gguf" }), gateOf())).toBe(false);
    expect(stepValid(2, draftOf({ repoInput: "unsloth/Qwen3.5-4B-GGUF" }), gateOf())).toBe(true);
  });

  it("step 3 needs a file that is not blocked", () => {
    const gate = gateOf();
    expect(stepValid(3, draftOf({ file: null }), gate)).toBe(false);
    expect(stepValid(3, draftOf(), gate)).toBe(true);
    const blocked = gateOf({
      files: [file({ blocked_code: "cap_file", blocked_reason: "Too big for one file — the limit is 12 GB." })],
    });
    expect(stepValid(3, draftOf(), blocked)).toBe(false);
  });

  it("step 3 preselects the first allowed file, and preselects nothing when every row is blocked", () => {
    const gate = gateOf();
    expect(firstAllowed(gate.inspect!.files)?.name).toBe("Qwen3.5-4B-Q4_K_M.gguf");
    const blocked = gateOf({
      files: [file({ blocked_code: "split", blocked_reason: "Split (multi-part) GGUFs aren't supported yet — pick a single-file quant." })],
    });
    expect(firstAllowed(blocked.inspect!.files)).toBeNull();
    expect(stepValid(3, draftOf({ file: null }), blocked)).toBe(false);
  });

  it("step 4: `Add model` is off until the licence tick, and off while a reason cannot be fixed here", () => {
    const gate = gateOf();
    expect(canAdd(draftOf({ licenceAck: false }), gate)).toBe(false);
    expect(canAdd(draftOf({ licenceAck: true }), gate)).toBe(true);
    const noLicence = gateOf({ licence: { id: null, name: null, url: null, named: false } });
    expect(canAdd(draftOf({ licenceAck: true }), noLicence)).toBe(false);
  });
});

/* ------------------------------------------------------------------ §6, each error in its step -------- */

describe("#49 §6: every refusal is the worker's sentence, in the step that can hit it", () => {
  it("a file that is no longer in the revision", () => {
    expect(addBlocker(draftOf({ file: "gone.gguf" }), gateOf())).toBe(FILE_GONE);
  });

  it("a blocked row keeps its own reason verbatim", () => {
    const blocked = "This worker's llama.cpp does not support qwen38 — update the worker.";
    const gate = gateOf({ files: [file({ blocked_code: "arch", blocked_reason: blocked })] });
    expect(addBlocker(draftOf(), gate)).toBe(blocked);
    expect(fileBlockReason(gate.inspect!.files[0])).toBe(blocked);
  });

  it("a repository with no licence named cannot be added", () => {
    const gate = gateOf({ licence: { id: null, name: null, url: null, named: false } });
    expect(addBlocker(draftOf(), gate)).toBe(NO_LICENCE);
    expect(NO_LICENCE).toBe("Hugging Face doesn't name a licence for this repository, so the model can't be added.");
  });

  it("a model that does not fit this card", () => {
    const gate = gateOf({ files: [file({ size_mb: 16384, size: 16 * GiB })] }, { totalMb: 8192 });
    expect(addBlocker(draftOf(), gate)).toBe("This model needs 16 GB VRAM — this card has 8.0 GB.");
  });

  it("the 24 GB budget, with its own sentence", () => {
    const gate = gateOf({ disk: { used_mb: 23552, total_mb: 24576, models: 3, max_models: 5, max_file_mb: 12288, free_disk_mb: 1000 } });
    expect(addBlocker(draftOf(), gate)).toBe("Custom models are using 23 GB of 24 GB — remove one to add another.");
    expect(budgetFull(24576, 24576)).toBe("Custom models are using 24 GB of 24 GB — remove one to add another.");
  });

  it("the 5-model cap, with its own sentence (and the singular at a cap of one)", () => {
    const gate = gateOf({ disk: { used_mb: 0, total_mb: 24576, models: 5, max_models: 5, max_file_mb: 12288, free_disk_mb: null } });
    expect(addBlocker(draftOf(), gate)).toBe("You can add up to 5 custom models — remove one first.");
    expect(capSentence(1)).toBe("You can add up to 1 custom model — remove one first.");
  });
});

/* ------------------------------------------------------------------ step 4's figures ------------------- */

describe("#49 step 4: licence, card, disk and the two budget lines", () => {
  it("the budget line and the line after this model (Q1 = A: both)", () => {
    expect(budgetLine({ usedMb: 1331, totalMb: 24576 })).toBe("1.3 GB of 24 GB used");
    expect(afterLine({ usedMb: 1331, totalMb: 24576 }, 2662)).toBe("3.9 GB of 24 GB used after this model");
    expect(afterLine({ usedMb: 23552, totalMb: 24576 }, 2662)).toBe("24 GB of 24 GB used");
    expect(budgetLine(null)).toBeNull();
  });

  it("a worker MB figure keeps a whole GiB whole", () => {
    expect(mbGb(24576)).toBe("24");
    expect(mbGb(12288)).toBe("12");
    expect(mbGb(1331)).toBe("1.3");
    expect(
      customBudget({
        supported: true, usedMb: 1331, totalMb: 24576, models: 1, maxModels: 5, maxFileMb: 12288,
        freeDiskMb: null, supportedArchitectures: [], warning: null,
      })?.line,
    ).toBe("1.3 GB of 24 GB used");
  });

  it("the licence line: the display name, and `Other — <name>` when the Hub says other", () => {
    expect(licenceLabel({ id: "apache-2.0", name: "Apache-2.0", url: null, named: true })).toBe("Apache-2.0");
    expect(licenceLabel({ id: "other", name: "qwen-research", url: null, named: true })).toBe("Other — qwen-research");
    expect(licenceLabel({ id: "mit", name: null, url: null, named: true })).toBe("mit");
    expect(licenceLabel({ id: null, name: null, url: null, named: false })).toBeNull();
  });

  it("This card reuses the panel's verdict, and says `too small` only when the file cannot fit", () => {
    const gate = gateOf();
    expect(cardLine(gate, gate.inspect!.files[0])).toBe("8.0 GB VRAM · fits if Whisper is unloaded");
    const big = normaliseInspect(inspectRaw({ files: [file({ size_mb: 16384, size: 16 * GiB })] }))!;
    expect(cardLine(gate, big.files[0])).toBe("8.0 GB VRAM · too small for this model");
  });
});

/* ------------------------------------------------------------------ step 3's rows ---------------------- */

describe("#49 step 3: the file rows", () => {
  it("reads a worker `inspect` answer", () => {
    const ins = normaliseInspect(inspectRaw({ warnings: ["Only the first 12 GGUF files were read."] }))!;
    expect(ins.repo).toBe("unsloth/Qwen3.5-4B-GGUF");
    expect(ins.revisionShort).toBe("7f3c1a2");
    expect(ins.files).toHaveLength(2);
    expect(ins.files[1].quant).toBe("Q5_K_M");
    expect(ins.disk.totalMb).toBe(24576);
    expect(ins.warnings).toEqual(["Only the first 12 GGUF files were read."]);
    expect(normaliseInspect({ nope: true })).toBeNull();
  });

  it("formats a row the way §3 draws it", () => {
    const ins = normaliseInspect(inspectRaw())!;
    expect(fileSize(ins.files[0])).toBe("2.6 GB");
    expect(fileMeta(ins.files[0])).toBe("qwen35 · 256K trained context");
    expect(filesLine(2)).toBe("2 GGUF files · sizes from Hugging Face");
    expect(filesLine(1)).toBe("1 GGUF file · sizes from Hugging Face");
    expect(fileMeta(normaliseInspect(inspectRaw({ files: [file({ arch: null, context: null })] }))!.files[0])).toBe("");
  });

  it("step 3's dead end: every file refused for its architecture, and nothing addable", () => {
    const lfm = (o: Record<string, unknown> = {}) =>
      file({
        name: "LFM3-1.7B-Q4_K_M.gguf",
        arch: "lfm3",
        blocked_code: "arch",
        blocked_reason: "This worker's llama.cpp does not support lfm3 — update the worker.",
        ...o,
      });
    const dead = gateOf({ files: [lfm(), lfm({ name: "LFM3-1.7B-Q5_K_M.gguf" }), lfm({ name: "LFM3-1.7B-Q8_0.gguf" })] });
    expect(archDeadEnd(dead.inspect)).toEqual({ arch: "lfm3" });
    expect(archDeadEndNote("lfm3")).toBe(
      "This worker's llama.cpp can't load any file in this repository (lfm3). It supports Qwen, Llama, Gemma, Phi, Mistral and the other families it was built with.",
    );

    // Any one file that can be added is a choice, not a dead end.
    expect(archDeadEnd(gateOf().inspect)).toBeNull();
    expect(archDeadEnd(gateOf({ files: [lfm(), file()] }).inspect)).toBeNull();
    // A refusal that is not about the architecture has its own way out (another quant) and gets no note.
    expect(archDeadEnd(gateOf({ files: [lfm({ blocked_code: "cap_file", blocked_reason: "Too big for one file — the limit is 12 GB." })] }).inspect)).toBeNull();
    // An empty list is not this dead end either.
    expect(archDeadEnd(gateOf({ files: [] }).inspect)).toBeNull();
    expect(archDeadEnd(null)).toBeNull();
  });

  it("the note's architecture comes from the header, else the worker's sentence, else it is left out", () => {
    const arch = (o: Record<string, unknown>) =>
      archDeadEnd(gateOf({ files: [file({ blocked_code: "arch", blocked_reason: "This worker's llama.cpp does not support lfm3 — update the worker.", ...o })] }).inspect);
    expect(arch({ arch: null })?.arch).toBe("lfm3"); // from the sentence: no header arch
    expect(arch({ arch: "lfm3" })?.arch).toBe("lfm3");
    // The header names something else: the header is what the file is.
    expect(arch({ arch: "lfm2" })?.arch).toBe("lfm2");
    // Neither: the general sentence, never an invented name.
    const unnamed = arch({ arch: null, blocked_reason: "This worker's llama.cpp could not load LFM3-Q4.gguf — try another quant, or update the worker." });
    expect(unnamed).toEqual({ arch: null });
    expect(archDeadEndNote(null)).toBe(
      "This worker's llama.cpp can't load any file in this repository. It supports Qwen, Llama, Gemma, Phi, Mistral and the other families it was built with.",
    );
  });
});

/* ------------------------------------------------------------------ the row the add created ------------ */

describe("#49: the custom rows the card renders", () => {
  const raw = (models: unknown[], custom: Record<string, unknown> = {}) => ({
    band: "swap",
    total_mb: 8192,
    mem_kind: "vram",
    models,
    custom: { supported: true, used_mb: 1331, total_mb: 24576, models: 1, max_models: 5, max_file_mb: 12288, free_disk_mb: 90000, supported_architectures: ["qwen2", "qwen35"], warning: null, ...custom },
    model: "3b",
  });
  const builtinRow = { key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true };
  const customRow = {
    key: "custom-qwen3-5-4b-q4-k-m-ab12cd34",
    id: "custom-qwen3-5-4b-q4-k-m-ab12cd34",
    label: "Qwen3.5-4B-Q4_K_M",
    custom: true,
    group: "custom",
    repo: "unsloth/Qwen3.5-4B-GGUF",
    revision: "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567",
    licence: "apache-2.0",
    licence_name: "Apache-2.0",
    arch: "qwen35",
    size_bytes: 2.6 * GiB,
    disk_mb: 2662,
    peak_mb: 3790,
    vram_estimated: true,
    installed: true,
    download: { status: "idle", bytes: 0, total: 0, error: null },
  };

  it("normalises the custom block and the row's provenance", () => {
    const b = normaliseBuiltin(raw([builtinRow, customRow]))!;
    expect(b.custom.supported).toBe(true);
    expect(b.custom.maxModels).toBe(5);
    expect(b.custom.warning).toBeNull();
    const row = b.models[1];
    expect(row.custom).toBe(true);
    expect(row.group).toBe("custom");
    expect(row.key).toBe("custom-qwen3-5-4b-q4-k-m-ab12cd34");
    expect(stemLabel(row.label)).toBe("Qwen3.5-4B-Q4_K_M");
    expect(row.licenceName).toBe("Apache-2.0");
    expect(row.vramEstimated).toBe(true);
  });

  it("a worker without a custom block supports nothing (the entry is hidden)", () => {
    const b = normaliseBuiltin({ band: "swap", models: [builtinRow] })!;
    expect(b.custom.supported).toBe(false);
    expect(b.custom.totalMb).toBe(0);
    expect(customBudget(b.custom)).toBeNull();
  });

  it("`custom`/`custom-…` keys survive the family fallback", () => {
    const b = normaliseBuiltin(raw([{ id: "custom-qwen3-5-4b-q4-k-m-ab12cd34", label: "Qwen3.5-4B-Q4_K_M.gguf", group: "custom" }]))!;
    expect(b.models[0].key).toBe("custom-qwen3-5-4b-q4-k-m-ab12cd34");
    expect(b.models[0].custom).toBe(true);
  });

  it("the facts line: what is on disk, the estimated peak, the runtime, the licence", () => {
    const b = normaliseBuiltin(raw([builtinRow, customRow]))!;
    expect(customFacts(b.models[1])).toBe("2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp · Apache-2.0");
    const noPeak = normaliseBuiltin(raw([builtinRow, { ...customRow, peak_mb: null, vram_unknown: true }]))!;
    expect(customFacts(noPeak.models[1])).toBe("2.6 GB on disk · needs a first load to size · llama.cpp · Apache-2.0");
    const notOnDisk = normaliseBuiltin(raw([builtinRow, { ...customRow, installed: false, disk_mb: null }]))!;
    expect(customFacts(notOnDisk.models[1])).toBe("2.6 GB · not on disk yet · Apache-2.0");
  });

  it("D1: the licence survives when the Hub names no display name — the id is printed as given", () => {
    // `cardData.license` can be a bare SPDX tag with no `license_name`; the row must not lose its licence.
    const b = normaliseBuiltin(raw([builtinRow, { ...customRow, licence: "apache-2.0", licence_name: null }]))!;
    expect(b.models[1].licenceName).toBeNull();
    expect(customFacts(b.models[1])).toBe("2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp · apache-2.0");
    // No display name and no id at all: the facts simply end at the runtime (nothing invented).
    const bare = normaliseBuiltin(raw([builtinRow, { ...customRow, licence: null, licence_name: null }]))!;
    expect(customFacts(bare.models[1])).toBe("2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp");
  });

  it("groups the custom rows after the built-ins, in the worker's order", () => {
    const b = normaliseBuiltin(raw([builtinRow, customRow, { ...customRow, key: "custom-b-0000aaaa", id: "custom-b-0000aaaa", label: "B" }]))!;
    expect(customGroup(b.models).map((m) => m.label)).toEqual(["Qwen3.5-4B-Q4_K_M", "B"]);
    expect(b.models.filter((m) => !m.custom)).toHaveLength(1);
  });

  it("finds the row an add created by repository and file stem (the id is the worker's)", () => {
    const b = normaliseBuiltin(raw([builtinRow, customRow]))!;
    const found = addedRow(b.models, "unsloth/Qwen3.5-4B-GGUF", "Qwen3.5-4B-Q4_K_M.gguf");
    expect(found?.key).toBe("custom-qwen3-5-4b-q4-k-m-ab12cd34");
    expect(addedRow(b.models, "other/repo", "Different.gguf")).toBeNull();
  });

  it("a built-in row keeps every previous behaviour", () => {
    const b = normaliseBuiltin(raw([builtinRow, customRow]))!;
    expect(b.models[0].custom).toBe(false);
    expect(b.models[0].key).toBe("3b");
  });
});
