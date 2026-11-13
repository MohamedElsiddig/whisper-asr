#!/bin/sh
# Speed runs, strictly one at a time, 4 threads, threshold 0.5. Full 82-min episode for every embedder (cold first run),
# the other real files for the two embedders that lead the sweeps. Run with the machine otherwise idle.
run() { python -I /spike/run.py --wav /out/wav/$1.wav --emb $2 --threshold 0.5 --threads 4 --out /out/runs/full__$1__$2__0.5.json; }
for e in campplus-zh-en eres2net-en wespeaker-r34 titanet-s; do run lup692 $e; done
for e in campplus-zh-en titanet-s; do for w in aldawahi newrec1 newrec2; do run $w $e; done; done
