/**
 * P3.8 · S6: the tolerant readers for the two landing-in-parallel endpoints (#39 line edits, #40
 * candidates), and the sentence a refused save shows.
 */
import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import { EMPTY_LINE, lineSaveError, normaliseSegmentEdit, SAVE_FAILED } from "../lib/edits";
import {
  CANDIDATE_CAP,
  candidateEdits,
  normaliseAcceptAll,
  normaliseAcceptedTerm,
  normaliseCandidates,
} from "../lib/vocabulary";

describe("change 39: reading the line-edit answer", () => {
  it("takes the previous text and the stored segment", () => {
    expect(normaliseSegmentEdit({ previous: "nawaf al harbi", segment: { idx: 2, text: "Nawaf Al-Harbi" } }, 2, "sent")).toEqual({
      idx: 2,
      previous: "nawaf al harbi",
      text: "Nawaf Al-Harbi",
    });
  });

  it("accepts the other field names a parallel backend may use, and falls back to what we sent", () => {
    expect(normaliseSegmentEdit({ previous_text: "old", text: "new" }, 5, "sent")).toEqual({ idx: 5, previous: "old", text: "new" });
    expect(normaliseSegmentEdit({ from: "old", segment: { text: "new" } }, 5, "sent")).toEqual({ idx: 5, previous: "old", text: "new" });
    expect(normaliseSegmentEdit(null, 7, "sent")).toEqual({ idx: 7, previous: "", text: "sent" });
    expect(normaliseSegmentEdit({ idx: "3" }, 7, "sent")).toEqual({ idx: 3, previous: "", text: "sent" });
  });
});

describe("change 40: reading the candidates answer", () => {
  const raw = {
    id: 7,
    term: " Nawaf Al-Harbi ",
    from_term: "nawaf al harbi",
    job_id: "j1",
    filename: "recording-2.m4a",
    t: "768",
    edits: "3",
    score: 0.82,
    snippet: "the request from Nawaf Al-Harbi about the budget",
    created_at: "2026-10-23T10:00:00Z",
  };

  it("reads {items}, {candidates}, {suggestions} and a bare array", () => {
    for (const body of [{ items: [raw] }, { candidates: [raw] }, { suggestions: [raw] }, [raw]]) {
      expect(normaliseCandidates(body)).toEqual([
        {
          id: "7",
          term: "Nawaf Al-Harbi",
          from: "nawaf al harbi",
          job_id: "j1",
          filename: "recording-2.m4a",
          t: 768,
          edits: 3,
          score: 0.82,
          context: "the request from Nawaf Al-Harbi about the budget",
          created_at: "2026-10-23T10:00:00Z",
        },
      ]);
    }
  });

  it("drops a row that cannot be accepted or dismissed, and never reports 0 edits", () => {
    expect(normaliseCandidates({ items: [{ term: "No id" }, { id: "c2" }, { id: "c3", term: "SABIC" }] })).toHaveLength(1);
    expect(normaliseCandidates({ items: [{ id: "c4", term: "Hala" }] })[0].edits).toBe(1);
    expect(normaliseCandidates(null)).toEqual([]);
  });

  it("reads the accept answer as a term row, and the evidence as 3 edits / 1 edit", () => {
    expect(normaliseAcceptedTerm({ term: { id: "t9", term: "SABIC", enabled: true } })?.term).toBe("SABIC");
    expect(normaliseAcceptedTerm({ id: "t9", term: "SABIC" })?.id).toBe("t9");
    expect(normaliseAcceptedTerm({ ok: true })).toBeNull();
    expect(candidateEdits(3)).toBe("3 edits");
    expect(candidateEdits(1)).toBe("1 edit");
    expect(candidateEdits(0)).toBe("1 edit");
  });

  it("reads accept-all: the count, the term rows and the skipped ids", () => {
    expect(normaliseAcceptAll({ added: 2, terms: [{ id: "t1", term: "SABIC" }], skipped: [{ id: "c3", why: "duplicate" }] })).toEqual({
      added: 2,
      terms: [{ id: "t1", term: "SABIC", kind: null, lang: null, note: null, enabled: true, source: null, weight: null }],
      skipped: [{ id: "c3", why: "duplicate" }],
    });
    expect(normaliseAcceptAll({ added: "3" }).added).toBe(3);
    expect(CANDIDATE_CAP).toBe(20);
  });
});

describe("change 39: what a refused save says", () => {
  it("shows the backend's own reason for a 4xx (409 not finished / Live, 404 gone, 422 too long)", () => {
    expect(lineSaveError(new ApiError(409, "cannot edit a line", "the job is not finished"))).toBe(
      "Couldn't save this line. the job is not finished",
    );
    expect(lineSaveError(new ApiError(404, "not found", "line 12 doesn't exist"))).toBe("Couldn't save this line. line 12 doesn't exist");
    expect(lineSaveError(new ApiError(422, "text is too long", "text is too long (2001 > 2000)"))).toBe(
      "Couldn't save this line. text is too long (2001 > 2000)",
    );
  });

  it("uses the approved copy when the reason is that the line is empty", () => {
    expect(lineSaveError(new ApiError(422, "a line can't be empty"))).toBe(EMPTY_LINE);
  });

  it("keeps the retry sentence for a 5xx or a network failure, where the reason is never the owner's", () => {
    expect(lineSaveError(new ApiError(500, "internal error", "Traceback (most recent call last)"))).toBe(SAVE_FAILED);
    expect(lineSaveError(new ApiError(503, "worker offline"))).toBe(SAVE_FAILED);
    expect(lineSaveError(new TypeError("Failed to fetch"))).toBe(SAVE_FAILED);
  });
});
