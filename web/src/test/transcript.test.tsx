import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FullText, paragraphs, SegmentList, ViewToggle, useTranscriptView, WINDOW_THRESHOLD } from "../components/Transcript";
import type { Segment } from "../api/types";

const segs: Segment[] = [
  { idx: 0, start: 0, end: 4, text: "لا أقلص بسنة" },
  { idx: 1, start: 4, end: 9, text: "الآن مئة بالمئة" },
  { idx: 2, start: 12, end: 13, text: "ويأني" },
];

describe("SegmentList (Timestamps)", () => {
  it("renders RTL list with dir=auto text and seekable chips", () => {
    const onSeek = vi.fn();
    const { container } = render(<SegmentList segments={segs} active={1} onSeek={onSeek} language="ar" canSeek />);
    const ol = container.querySelector("ol")!;
    expect(ol).toHaveAttribute("dir", "rtl");
    expect(ol).toHaveAttribute("lang", "ar");
    expect(container.querySelectorAll("p[dir=rtl]")).toHaveLength(3);
    expect(container.querySelectorAll("li")[1]).toHaveClass("on");
    fireEvent.click(screen.getByRole("button", { name: "Play from 00:04" }));
    expect(onSeek).toHaveBeenCalledWith(4);
  });
  it("disables chips when audio is gone", () => {
    render(<SegmentList segments={segs} active={-1} language="ar" canSeek={false} />);
    expect(screen.getByRole("button", { name: "Starts at 00:00" })).toBeDisabled();
  });
  it("windows very long transcripts", () => {
    const many = Array.from({ length: 3000 }, (_, i) => ({ idx: i, start: i * 3, end: i * 3 + 2.5, text: `segment ${i}` }));
    const { container } = render(<SegmentList segments={many} active={-1} language="en" canSeek />);
    const rows = container.querySelectorAll("li:not(.vsp)");
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.length).toBeLessThan(200);
    expect(many.length).toBeGreaterThan(WINDOW_THRESHOLD);
  });
});

describe("textDir", () => {
  it("keeps Arabic lines RTL even when they open with English", async () => {
    const { textDir } = await import("../components/Transcript");
    expect(textDir("requestor يمشي ليه")).toBe("rtl");
    expect(textDir("Okay, let's start")).toBe("auto");
  });
});

describe("FullText", () => {
  it("breaks paragraphs on gaps > 2 s", () => {
    expect(paragraphs(segs)).toEqual([[0, 1], [2]]);
  });
  it("seeks when a sentence is clicked and highlights the active one", () => {
    const onSeek = vi.fn();
    const { container } = render(<FullText segments={segs} active={0} onSeek={onSeek} language="ar" canSeek />);
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect(container.querySelector(".fs.on")).toHaveTextContent("لا أقلص بسنة");
    fireEvent.click(screen.getByText("ويأني"));
    expect(onSeek).toHaveBeenCalledWith(12);
  });
});

function Harness() {
  const [v, set] = useTranscriptView();
  return <ViewToggle view={v} onChange={set} />;
}
describe("view toggle", () => {
  beforeEach(() => localStorage.clear());
  it("defaults to Timestamps and remembers Full text", () => {
    const { unmount } = render(<Harness />);
    expect(screen.getByRole("button", { name: "Timestamps" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    expect(localStorage.getItem("transcriptView")).toBe("full");
    unmount();
    render(<Harness />);
    expect(screen.getByRole("button", { name: "Full text" })).toHaveAttribute("aria-pressed", "true");
  });
});
