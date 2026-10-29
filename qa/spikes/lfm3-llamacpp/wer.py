#!/usr/bin/env python3
"""L1c: WER-ish comparison of LFM3-Audio (llama.cpp) vs the worker's large-v3 reference.

Reads  $REF/<clip>.json        (large-v3 reference, outside the repo)
       $OUT/asr.jsonl          (llama.cpp runs, outside the repo)
Prints numbers only — never transcript text (the owner's audio content stays out of the repo).

    ./wer.py [--text]
"""
import json, os, re, sys, statistics

REF = os.environ.get("REF", os.path.expanduser("~/lfm3-spike/ref"))
OUT = os.environ.get("OUT", os.path.expanduser("~/lfm3-spike/out"))
SHOW_TEXT = "--text" in sys.argv

AR_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def norm(s):
    s = s.lower().replace("’", "'").replace("‘", "'")
    s = AR_DIACRITICS.sub("", s)
    s = PUNCT.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def words(s):
    return norm(s).split()


def distance(ref, hyp):
    """word-level Levenshtein -> (subs, dels, ins, N)"""
    n, m = len(ref), len(hyp)
    prev = list(range(m + 1))
    # keep a backpointer matrix for S/D/I attribution
    import copy
    table = [prev]
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        for j in range(1, m + 1):
            cur[j] = min(table[i - 1][j] + 1, cur[j - 1] + 1,
                         table[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
        table.append(cur)
        prev = cur
    i, j, s, d, ins = n, m, 0, 0, 0
    while i > 0 or j > 0:
        if i > 0 and j > 0 and table[i][j] == table[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            if ref[i - 1] != hyp[j - 1]:
                s += 1
            i, j = i - 1, j - 1
        elif i > 0 and table[i][j] == table[i - 1][j] + 1:
            d += 1; i -= 1
        else:
            ins += 1; j -= 1
    return s, d, ins, n


def pct(vals, p):
    if not vals:
        return float("nan")
    vals = sorted(vals)
    k = min(len(vals) - 1, max(0, int(round((p / 100) * (len(vals) - 1)))))
    return vals[k]


def main():
    rows = [json.loads(l) for l in open(os.path.join(OUT, "asr.jsonl"), encoding="utf-8")]

    print("## Latency (wall seconds), transcriptions shape")
    print(f"{'clip':9} {'n':>2} {'cold':>6} {'p50':>6} {'p95':>6} {'min':>6} {'max':>6}")
    for clip in ("clip-01", "clip-02", "clip-03", "clip-ar"):
        cold = [r["wall"] for r in rows if r["clip"] == clip and r["shape"] == "transcriptions" and r["cold"]]
        warm = [r["wall"] for r in rows if r["clip"] == clip and r["shape"] == "transcriptions" and not r["cold"]]
        print(f"{clip:9} {len(warm):2} {(cold[0] if cold else float('nan')):6.3f} "
              f"{pct(warm,50):6.3f} {pct(warm,95):6.3f} {min(warm):6.3f} {max(warm):6.3f}")

    print("\n## Accuracy vs large-v3 (transcriptions shape)")
    print(f"{'clip':9} {'ref W':>5} {'hyp W':>5} {'WER%':>6} {'S':>3} {'D':>3} {'I':>3} "
          f"{'punct kee%':>10} {'exact':>6}")
    for clip in ("clip-01", "clip-02", "clip-03", "clip-ar"):
        ref = json.load(open(os.path.join(REF, f"{clip}.json"), encoding="utf-8"))["text"]
        hyp_rows = [r for r in rows if r["clip"] == clip and r["shape"] == "transcriptions" and not r["cold"]]
        if not hyp_rows:
            continue
        hyp = hyp_rows[0]["text"]
        rw, hw = words(ref), words(hyp)
        s, d, i, n = distance(rw, hw)
        wer = 100.0 * (s + d + i) / max(1, n)
        rp = sum(1 for ch in ref if PUNCT.match(ch))
        hp = sum(1 for ch in hyp if PUNCT.match(ch))
        keep = 100.0 * min(rp, hp) / rp if rp else 100.0
        print(f"{clip:9} {len(rw):5} {len(hw):5} {wer:6.1f} {s:3} {d:3} {i:3} {keep:10.0f} "
              f"{str(norm(ref)==norm(hyp)):>6}")

    print("\n## Script check (Arabic clip)")
    ref = json.load(open(os.path.join(REF, "clip-ar.json"), encoding="utf-8"))["text"]
    hyp_rows = [r for r in rows if r["clip"] == "clip-ar" and r["shape"] == "transcriptions" and not r["cold"]]
    if hyp_rows:
        hyp = hyp_rows[0]["text"]
        def arabic_ratio(s):
            letters = [c for c in s if c.isalpha()]
            return 100.0 * sum(1 for c in letters if "\u0600" <= c <= "\u06FF") / max(1, len(letters))
        print(f"ref arabic-letter% = {arabic_ratio(ref):.0f}, hyp arabic-letter% = {arabic_ratio(hyp):.0f}")
        if SHOW_TEXT:
            print("REF:", ref)
            print("HYP:", hyp)

    print("\n## Chat shape (input_audio + 'Perform ASR.')")
    print(f"{'clip':9} {'runs':>4} {'ok content':>10} {'mean wall':>9} {'finish':>12} {'reason ch':>9}")
    for clip in ("clip-01", "clip-02", "clip-03", "clip-ar"):
        rs = [r for r in rows if r["clip"] == clip and r["shape"] == "chat"]
        if not rs:
            continue
        ok = sum(1 for r in rs if r["chars"] > 0)
        fins = sorted({str(r["finish_reason"]) for r in rs})
        print(f"{clip:9} {len(rs):4} {ok:10} {statistics.mean(r['wall'] for r in rs):9.2f} "
              f"{','.join(fins):>12} {max(r.get('reasoning_chars') or 0 for r in rs):9}")


if __name__ == "__main__":
    main()
