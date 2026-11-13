#!/bin/sh
# Threshold sweep (parallel, so its timings are NOT the speed numbers). Usage: sweep.sh  (inside the image, /out mounted)
EMBS="campplus-zh-en eres2net-en wespeaker-r34 titanet-s"
THRS="0.4 0.5 0.6 0.7 0.8"
mkdir -p /out/runs
{
for e in $EMBS; do for t in $THRS; do
  for w in s-en2 s-en4 s-ar2 s-ar4; do echo "--wav /out/wav/$w.wav --emb $e --threshold $t --threads 2 --out /out/runs/${w}__${e}__${t}.json"; done
  echo "--wav /out/wav/lup692.wav --start 600 --dur 1080 --emb $e --threshold $t --threads 2 --out /out/runs/lupx__${e}__${t}.json"
done; done
} | xargs -P 4 -I{} sh -c 'python -I /spike/run.py {}'
