"""Synthetic fixtures with exact truth, made from espeak-ng voices (no download). Writes <out>/<name>.wav + <name>.rttm.
shortcut: espeak voices differ more than real people do, so scores here are an OPTIMISTIC bound; real files decide."""
import random, subprocess, sys, io
import numpy as np, soundfile as sf
from scipy.signal import fftconvolve

SR = 16000
EN = ["The meeting starts at nine and we still need the budget numbers.", "I think the second option is cheaper but slower to deliver.",
      "Please send the report to everyone before the end of the week.", "We could move the deadline if the supplier is late again.",
      "Yesterday the new server arrived and the installation went well.", "Let us review the open questions one by one.",
      "The weather was bad so the visit was postponed until next month.", "Can you repeat that last part, the line was breaking up."]
AR = ["سنبدأ الاجتماع في الساعة التاسعة ونحتاج إلى أرقام الميزانية.", "أعتقد أن الخيار الثاني أرخص لكنه أبطأ في التسليم.",
      "من فضلك أرسل التقرير إلى الجميع قبل نهاية الأسبوع.", "يمكننا تأجيل الموعد النهائي إذا تأخر المورد مرة أخرى.",
      "وصل الخادم الجديد أمس وسارت عملية التركيب بشكل جيد.", "دعونا نراجع الأسئلة المفتوحة واحدا تلو الآخر.",
      "كان الطقس سيئا فتأجلت الزيارة إلى الشهر القادم.", "هل يمكنك إعادة الجزء الأخير، كان الخط ينقطع."]
VOICES = [("m1", 45), ("f2", 70), ("m3", 30), ("f4", 60), ("m5", 55), ("f1", 40)]  # espeak variant, pitch


def say(lang, text, var, pitch, speed):
    p = subprocess.run(["espeak-ng", "-v", f"{lang}+{var}", "-p", str(pitch), "-s", str(speed), "--stdout", text],
                       capture_output=True, check=True)
    x, sr = sf.read(io.BytesIO(p.stdout), dtype="float32")
    if sr != SR:
        from scipy.signal import resample_poly
        x = resample_poly(x, SR, sr).astype("float32")
    return x / (np.abs(x).max() + 1e-9) * 0.5


def make(name, lang, nspk, minutes, out, seed):
    rng = random.Random(seed)
    texts = EN if lang == "en" else AR
    n = int(minutes * 60 * SR)
    mix = np.zeros(n + 10 * SR, "float32")
    rttm, t, last = [], 1.0, -1
    while t < minutes * 60 - 8:
        spk = rng.choice([s for s in range(nspk) if s != last])  # a turn change every time
        var, pitch = VOICES[spk]
        x = np.concatenate([say(lang, rng.choice(texts), var, pitch, rng.randint(140, 175)) for _ in range(rng.randint(1, 3))])
        # overlap: 20% of turns start 0.4-0.9 s before the previous one ends
        start = t - (rng.uniform(.4, .9) if rng.random() < .2 and last >= 0 else 0)
        mix[int(start * SR):int(start * SR) + len(x)] += x
        rttm.append(f"SPEAKER {name} 1 {start:.3f} {len(x) / SR:.3f} <NA> <NA> spk{spk} <NA> <NA>")
        t = start + len(x) / SR + rng.uniform(.3, 1.5)
        last = spk
    mix = mix[:n]
    ir = np.random.default_rng(seed).standard_normal(int(.4 * SR)) * np.exp(-np.arange(int(.4 * SR)) / (.08 * SR))  # RT60 ~0.5 s
    ir[0] = 3
    mix = fftconvolve(mix, ir / np.abs(ir).sum() * 3)[:n]
    mix += np.random.default_rng(seed + 1).standard_normal(n) * (np.std(mix) * 0.1)  # ~20 dB SNR
    sf.write(f"{out}/{name}.wav", (mix / np.abs(mix).max() * .9).astype("float32"), SR)
    open(f"{out}/{name}.rttm", "w").write("\n".join(rttm) + "\n")


if __name__ == "__main__":
    out = sys.argv[1]
    for i, (name, lang, k) in enumerate([("s-en2", "en", 2), ("s-en4", "en", 4), ("s-ar2", "ar", 2), ("s-ar4", "ar", 4)]):
        make(name, lang, k, 10, out, 100 + i)
        print("made", name)
