"""One diarization run, or a list of runs (each in its own process so peak RSS is per run).
  run.py --wav f.wav --emb wespeaker-r34 --threshold 0.5 [--start S --dur D] [--threads 4] --out r.json
Engines: sherpa (C1). C2 pyannote only exists in an image built with WITH_C2=1 (--engine pyannote)."""
import argparse, json, os, resource, sys, time
import numpy as np, soundfile as sf

M = json.load(open("/models/MODELS.json"))


def sherpa(samples, emb, thr, threads, nspk):
    import sherpa_onnx as so
    t0 = time.time()
    cfg = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model="/models/" + M["segmentation"]["file"]), num_threads=threads),
        embedding=so.SpeakerEmbeddingExtractorConfig(model="/models/" + M["embedders"][emb]["file"], num_threads=threads),
        clustering=so.FastClusteringConfig(num_clusters=nspk or -1, threshold=thr),
        min_duration_on=0.3, min_duration_off=0.5)
    sd = so.OfflineSpeakerDiarization(cfg)
    load = time.time() - t0
    t0 = time.time()
    r = sd.process(samples).sort_by_start_time()
    return [(x.start, x.end, f"s{x.speaker}") for x in r], load, time.time() - t0


def pyannote(samples, *_):  # C2 hook, untested until an image with the token exists
    import torch
    from pyannote.audio import Pipeline
    t0 = time.time()
    p = Pipeline.from_pretrained("pyannote/speaker-diarization-community-1")
    load = time.time() - t0
    t0 = time.time()
    d = p({"waveform": torch.from_numpy(samples)[None], "sample_rate": 16000}).exclusive_speaker_diarization
    return [(t.start, t.end, s) for t, _, s in d.itertracks(yield_label=True)], load, time.time() - t0


def load_audio(path, start, dur):
    x, sr = sf.read(path, dtype="float32", start=int(start * 16000), frames=int(dur * 16000) if dur else -1)
    assert sr == 16000 and x.ndim == 1, "expected 16 kHz mono wav (prep with ffmpeg)"
    return x


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--wav"); a.add_argument("--emb", default="wespeaker-r34"); a.add_argument("--threshold", type=float, default=0.5)
    a.add_argument("--threads", type=int, default=4); a.add_argument("--start", type=float, default=0); a.add_argument("--dur", type=float, default=0)
    a.add_argument("--num-speakers", type=int, default=0); a.add_argument("--engine", default="sherpa"); a.add_argument("--out", required=True)
    a = a.parse_args()
    x = load_audio(a.wav, a.start, a.dur)
    turns, load, proc = (sherpa if a.engine == "sherpa" else pyannote)(x, a.emb, a.threshold, a.threads, a.num_speakers)
    json.dump({"wav": os.path.basename(a.wav), "engine": a.engine, "emb": a.emb, "threshold": a.threshold, "threads": a.threads, "start": a.start,
               "audio_sec": len(x) / 16000, "load_sec": round(load, 2), "proc_sec": round(proc, 2), "rtf": round(proc / (len(x) / 16000), 4),
               "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),  # Linux: KiB
               "turns": [(round(s, 2), round(e, 2), k) for s, e, k in turns]}, open(a.out, "w"))


if __name__ == "__main__":
    main()
