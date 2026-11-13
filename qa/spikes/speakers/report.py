"""Turn run JSONs into the numbers and the owner review sheet.
  report.py score  /out/runs   -> markdown tables: synthetic DER / count / merged / split, real files, speed
  report.py sheet  run.json wav out.html   -> self-contained review sheet (short audio clips per detected speaker)"""
import base64, glob, html, json, os, subprocess, sys, collections
import numpy as np, soundfile as sf
from scipy.optimize import linear_sum_assignment

FR = 100  # frames per second


def read_rttm(p):
    return [(float(l.split()[3]), float(l.split()[3]) + float(l.split()[4]), l.split()[7]) for l in open(p) if l.strip()]


def mat(segs, n):
    keys = sorted({k for *_, k in segs})
    m = np.zeros((len(keys), n), bool)
    for s, e, k in segs:
        m[keys.index(k), int(s * FR):min(n, int(e * FR))] = True
    return m


def der(ref, hyp, total_sec, collar=0.25):
    n = int(total_sec * FR)
    R, H = mat(ref, n), mat(hyp, n)
    O = R.astype(int) @ H.T.astype(int) / FR  # seconds of overlap, ref x hyp
    ri, hj = linear_sum_assignment(-O)
    ok = np.zeros(n, int)
    for i, j in zip(ri, hj):
        ok += R[i] & H[j]
    nr, nh = R.sum(0), H.sum(0)
    mask = np.ones(n, bool)
    for s, e, _ in ref:
        for b in (s, e):
            mask[max(0, int((b - collar) * FR)):int((b + collar) * FR)] = False
    d = lambda a: a[mask].sum() / nr[mask].sum()
    refdur = R.sum(1) / FR
    split = sum(max(0, int((O[i] >= .1 * refdur[i]).sum()) - 1) for i in range(len(R)))
    merged = sum(max(0, int(sum(O[i, j] >= .1 * refdur[i] for i in range(len(R)))) - 1) for j in range(len(H)))
    return dict(der=d(np.maximum(nr, nh) - ok), miss=d(np.maximum(0, nr - nh)), fa=d(np.maximum(0, nh - nr)),
                conf=d(np.minimum(nr, nh) - ok), n_ref=len(R), n_hyp=len(H), split=split, merged=merged)


def load(d):
    return [json.load(open(f)) for f in sorted(glob.glob(d + "/*.json"))]


def shares(turns):
    t = collections.Counter()
    for s, e, k in turns:
        t[k] += e - s
    tot = sum(t.values())
    return sorted(((v / tot, k) for k, v in t.items()), reverse=True)


def score(d):
    runs = load(d)
    agg = collections.defaultdict(list)
    for r in runs:
        if r["wav"].startswith("s-"):
            m = der(read_rttm(f"/out/wav/{r['wav'][:-4]}.rttm"), r["turns"], r["audio_sec"])
            agg[(r["emb"], r["threshold"], r["wav"][2:4])].append((r["wav"], m))
    print("### Synthetic (exact truth, collar 0.25 s). Per fixture: DER% / speakers found vs true / split / merged\n")
    print("| embedder | thr | fixture | DER % | miss | FA | conf | found/true | split | merged |\n|---|---|---|---|---|---|---|---|---|---|")
    for (e, t, _), l in sorted(agg.items()):
        for w, m in l:
            print(f"| {e} | {t} | {w[:-4]} | {m['der']*100:.1f} | {m['miss']*100:.1f} | {m['fa']*100:.1f} | {m['conf']*100:.1f} | {m['n_hyp']}/{m['n_ref']} | {m['split']} | {m['merged']} |")
    print("\n### Mean over fixtures (EN = s-en2,s-en4; AR = s-ar2,s-ar4)\n\n| embedder | thr | DER EN | DER AR | gap AR-EN | count exact (of 4) |\n|---|---|---|---|---|---|")
    by = collections.defaultdict(dict)
    for (e, t, lang), l in agg.items():
        by[(e, t)][lang] = l
    for (e, t), g in sorted(by.items()):
        en, ar = [m["der"] for _, m in g.get("en", [])], [m["der"] for _, m in g.get("ar", [])]
        ex = sum(m["n_hyp"] == m["n_ref"] for l in g.values() for _, m in l)
        print(f"| {e} | {t} | {np.mean(en)*100:.1f} | {np.mean(ar)*100:.1f} | {(np.mean(ar)-np.mean(en))*100:+.1f} | {ex} |")
    print("\n### Real files: speakers found (>=5% of talk time) / all, top shares\n\n| file | embedder | thr | >=5% / all | top shares % |\n|---|---|---|---|---|")
    for r in runs:
        if not r["wav"].startswith("s-"):
            sh = shares(r["turns"])
            print(f"| {r['wav'][:-4]}{' excerpt 18 min' if r['audio_sec']<1100 and r['wav'].startswith('lup') else ''} | {r['emb']} | {r['threshold']} | {sum(s>=.05 for s,_ in sh)} / {len(sh)} | {' '.join(f'{s*100:.0f}' for s,_ in sh[:8])} |")


def speed(d):
    print("### Speed, one run at a time, 4 threads (full files)\n\n| file | audio min | embedder | load s | process s | RTF | x realtime | peak RSS MB |\n|---|---|---|---|---|---|---|---|")
    for r in load(d):
        if os.path.basename(r.get("wav", "")) and r["audio_sec"] > 600 and r["threads"] == 4:
            print(f"| {r['wav'][:-4]} | {r['audio_sec']/60:.1f} | {r['emb']} | {r['load_sec']} | {r['proc_sec']} | {r['rtf']} | {1/r['rtf']:.0f} | {r['peak_rss_mb']} |")


def clip(wav, s, dur):
    x, sr = sf.read(wav, dtype="float32", start=int(s * 16000), frames=int(dur * 16000))
    p = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "f32le", "-ar", "16000", "-ac", "1", "-i", "-",
                        "-b:a", "32k", "-f", "mp3", "-"], input=x.tobytes(), capture_output=True, check=True)
    return base64.b64encode(p.stdout).decode()


def sheet(run, wav, out):
    r = json.load(open(run))
    per = collections.defaultdict(list)
    for s, e, k in r["turns"]:
        per[k].append((s + r["start"], e + r["start"]))
    tot = sum(e - s for l in per.values() for s, e in l)
    rows, tiny = [], 0
    for k, l in sorted(per.items(), key=lambda kv: -sum(e - s for s, e in kv[1])):
        talk = sum(e - s for s, e in l)
        if talk / tot < .02:  # under 2% of talk: listed as a count only, not worth a clip
            tiny += 1
            continue
        long = sorted([t for t in l if t[1] - t[0] >= 4], key=lambda t: -(t[1] - t[0]))
        pick, span = [], max(e for _, e in l) or 1
        for third in range(3):  # spread the 3 clips over the recording so one mislabelled stretch shows up
            c = [t for t in long if third * span / 3 <= t[0] < (third + 1) * span / 3 and t not in pick]
            if c:
                pick.append(c[0])
        clips = "".join(
            f"<div class=c><audio controls preload=none src='data:audio/mpeg;base64,{clip(wav, s - r['start'], min(8, e - s))}'></audio>"
            f"<small>{int(s//60)}:{int(s%60):02d}</small></div>" for s, e in pick)
        rows.append(f"<section><h3>{html.escape(k)} <small>{talk/60:.1f} min, {talk/tot*100:.0f}% of talk, {len(l)} turns</small></h3>{clips or '<i>no turn of 4 s or more</i>'}"
                    f"<p>Is this one person? <label><input type=radio name={k}> yes</label> <label><input type=radio name={k}> no, mixed</label> "
                    f"<label><input type=radio name={k}> same as another label</label> <input placeholder='who / which label'></p></section>")
    bars = "".join(f"<i style='left:{(s-r['start'])/r['audio_sec']*100:.2f}%;width:{max(.1,(e-s)/r['audio_sec']*100):.2f}%;"
                   f"top:{12*list(sorted(per)).index(k)}px;background:hsl({70*list(sorted(per)).index(k)},65%,45%)'></i>" for k, l in per.items() for s, e in l)
    open(out, "w").write(f"""<meta charset=utf-8><title>Speaker review</title><style>body{{font:15px system-ui;max-width:900px;margin:2em auto}}
section{{border:1px solid #ccc;border-radius:8px;padding:.5em 1em;margin:1em 0}}.c{{display:inline-block;margin-right:1em}}small{{color:#666}}
.t{{position:relative;height:{12*len(per)+4}px;background:#eee;margin:1em 0}}.t i{{position:absolute;height:10px}}</style>
<h1>Who spoke? {html.escape(r['wav'])} · {html.escape(r['emb'])} · threshold {r['threshold']}</h1>
<p>{len(per)} labels found in {r['audio_sec']/60:.0f} min. Play each clip: do all clips of one label sound like the same person? Do two labels sound like one person?
{tiny} more labels under 2% of the talk are left out (usually pieces of the speakers above). Timestamps are minutes:seconds in the original file. The page works offline.</p><div class=t>{bars}</div>{''.join(rows)}""")


if __name__ == "__main__":
    {"score": lambda: score(sys.argv[2]), "speed": lambda: speed(sys.argv[2]), "sheet": lambda: sheet(*sys.argv[2:5])}[sys.argv[1]]()
