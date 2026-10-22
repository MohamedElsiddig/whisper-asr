import { describe, expect, it } from "vitest";
import { jobsQueryString } from "../api/client";
import { sinceFor, toCsv, toQuery } from "../pages/History";

describe("history filters → GET /api/jobs params", () => {
  const now = new Date("2026-10-21T15:00:00Z");
  it("maps search, language, status and range", () => {
    const q = toQuery({ q: " clip ", language: "ar", status: "failed", range: "7d" }, undefined, now);
    expect(q).toMatchObject({ q: "clip", language: "ar", status: "failed", limit: 50 });
    expect(q.since).toBe(new Date("2026-10-14T15:00:00Z").toISOString());
    const s = jobsQueryString(q);
    expect(s).toContain("q=clip");
    expect(s).toContain("language=ar");
    expect(s).toContain("status=failed");
    expect(s).toContain("since=");
  });
  it("omits empty filters and passes the cursor", () => {
    expect(jobsQueryString(toQuery({ q: "", language: "", status: "", range: "all" }, "50"))).toBe("?limit=50&cursor=50");
    expect(sinceFor("all")).toBeUndefined();
  });
  it("exports CSV with escaping", () => {
    const csv = toCsv([{ id: "1", created_at: "t", filename: 'a,"b".ogg', source: "upload", audio_sec: 2, language: "ar", status: "done", processing_sec: 1, speed_x: 2, segment_count: 1, error: null } as any]);
    expect(csv.split("\n")[1]).toContain('"a,""b"".ogg"');
  });
});
