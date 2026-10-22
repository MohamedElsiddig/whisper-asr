#!/usr/bin/env python3
"""Transcribe an audio/video file locally with mlx-whisper (Apple Silicon GPU).

Usage:
  ~/whisper-env/bin/python ~/whisper-env/transcribe.py <audio> [--out DIR] [--lang ar|en|auto] [--prompt "names, terms"]

Writes <out>/<stem>_transcript.txt with [MM:SS] timestamps and prints progress lines
to stdout, ending with "DONE <seconds>s <path>" or "ERROR <message>".
"""
import argparse, os, re, sys, time

MODEL = os.path.expanduser("~/.lmstudio/models/mlx-community/whisper-large-v3-turbo")
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")

def collapse_repeats(text):
    # Collapse hallucination loops like "X X X X" -> "X"
    return re.sub(r"(\b.{2,40}?\b)(\s*\1){2,}", r"\1", text).strip()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--out", default=None, help="output folder (default: same folder as audio)")
    ap.add_argument("--lang", default="ar", help="ar, en, or auto (default ar: handles Arabic/English mix)")
    ap.add_argument("--prompt", default="", help="names and terms to help spelling")
    a = ap.parse_args()

    audio = os.path.expanduser(a.audio)
    if not os.path.exists(audio):
        print(f"ERROR file not found: {audio}"); sys.exit(1)
    if not os.path.isdir(MODEL):
        print(f"ERROR model folder missing: {MODEL}"); sys.exit(1)
    out_dir = os.path.expanduser(a.out) if a.out else os.path.dirname(os.path.abspath(audio))
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(audio))[0].replace(" ", "_")
    out = os.path.join(out_dir, f"{stem}_transcript.txt")

    prompt = a.prompt or None
    # An English-only prompt nudges Whisper into translating the opening lines.
    # For Arabic, lead with a short Arabic sentence so it keeps transcribing.
    if a.lang == "ar" and prompt and not re.search(r"[\u0600-\u06FF]", prompt):
        prompt = "اجتماع عمل باللهجة العربية مع مصطلحات إنجليزية: " + prompt

    import mlx_whisper
    t = time.time()
    print("STARTED", audio, flush=True)
    r = mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=MODEL,
        language=None if a.lang == "auto" else a.lang,
        condition_on_previous_text=False,   # prevents runaway repetition loops
        initial_prompt=prompt,
    )
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# Transcript: {os.path.basename(audio)}\n# language: {r.get('language')}\n\n")
        for s in r["segments"]:
            txt = collapse_repeats(s["text"])
            if not txt:
                continue
            m, sec = divmod(int(s["start"]), 60)
            h, m = divmod(m, 60)
            ts = f"{h:d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"
            f.write(f"[{ts}] {txt}\n")
    print(f"DONE {round(time.time()-t,1)}s {out}", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERROR {type(e).__name__}: {e}", flush=True); sys.exit(1)
