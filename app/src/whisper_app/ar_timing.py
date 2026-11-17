"""#68 jobs: line timings for the Arabic-dialect Whisper Turbo.

That model returns contiguous blocks of about 30 s (valid, monotonic times) with several sentences each. A line the
reader can follow needs a sentence, so each block is cut on sentence punctuation and its [start, end] is spread over
the pieces in proportion to their characters. The block's first start and last end stay exact and the pieces stay
contiguous; a piece shorter than MIN_PIECE_SEC is merged into a neighbour. The times are estimates (the job says so).
Word times (P4 S2), when the worker sent them, are sliced to the pieces by word count; no match -> the pieces carry none."""
import re

MIN_PIECE_SEC = 0.5
# `. ؟ ? ! ، :` and newlines. A mark splits only before whitespace or the end, so 3.5 and 12:30 stay whole.
_SPLIT = re.compile(r"(?<=[.؟?!،:])\s+|\s*\n+\s*")


def _pieces(text: str) -> list[str]:
    return [p.strip() for p in _SPLIT.split(text or "") if p and p.strip()]


def _merge_tiny(pieces: list[str], total: float) -> list[str]:
    """Merge the shortest too-short piece into its shorter neighbour until every piece is long enough (or one is left)."""
    pieces = list(pieces)
    while len(pieces) > 1:
        chars = sum(len(p) for p in pieces)
        durs = [total * len(p) / chars for p in pieces]
        i = min(range(len(pieces)), key=durs.__getitem__)
        if durs[i] >= MIN_PIECE_SEC:
            break
        j = (i + 1 if i == 0 else i - 1 if i == len(pieces) - 1 else
             (i - 1 if durs[i - 1] <= durs[i + 1] else i + 1))
        lo, hi = sorted((i, j))
        pieces[lo:hi + 1] = [f"{pieces[lo]} {pieces[hi]}"]
    return pieces


def split_segment(seg: dict) -> list[dict]:
    """One block -> its sentences (the block itself when it has one piece or no usable duration)."""
    start, end = float(seg["start"]), float(seg["end"])
    pieces = _pieces(str(seg.get("text", "")))
    if len(pieces) < 2 or end - start < 2 * MIN_PIECE_SEC:
        return [dict(seg)]
    pieces = _merge_tiny(pieces, end - start)
    if len(pieces) < 2:
        return [{**seg, "text": pieces[0]}]
    chars = sum(len(p) for p in pieces)
    wt = seg.get("words")
    wt = wt if wt and len(wt) == sum(len(p.split()) for p in pieces) else None
    out, edge, used, pos = [], start, 0, 0
    for k, p in enumerate(pieces):
        used += len(p)
        nxt = end if k == len(pieces) - 1 else round(start + (end - start) * used / chars, 3)
        nxt = max(nxt, edge + 0.001) if k < len(pieces) - 1 else max(nxt, edge)
        piece = {**seg, "start": edge, "end": nxt, "text": p}
        piece.pop("words", None)
        if wt:
            piece["words"] = wt[pos:pos + len(p.split())]
            pos += len(p.split())
        out.append(piece)
        edge = nxt
    return out


def split_blocks(segments: list[dict]) -> list[dict]:
    return [piece for seg in segments or [] for piece in split_segment(seg)]
