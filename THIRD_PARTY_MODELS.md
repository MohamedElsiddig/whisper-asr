# Third-party models

The app image bakes these speaker models ("who spoke") so a running container never downloads any. Each file is
checked against a pinned sha256 in `app/Dockerfile`. They run with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
(Apache-2.0). This file is copied into the image at `/models/speakers/THIRD_PARTY_MODELS.md`.

## pyannote segmentation-3.0

- Upstream: https://huggingface.co/pyannote/segmentation-3.0
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2 (ONNX export by sherpa-onnx)
- Licence: MIT
- Attribution: please cite
  - Plaquet, A. and Bredin, H., "Powerset multi-class cross entropy loss for neural speaker diarization", Interspeech 2023.
  - Bredin, H., "pyannote.audio 2.1 speaker diarization pipeline: principle, benchmark, and recipe", Interspeech 2023.

## NVIDIA NeMo TitaNet-Small (`nemo_en_titanet_small.onnx`)

- Upstream: https://catalog.ngc.nvidia.com/orgs/nvidia/teams/nemo/models/titanet_small (NeMo: https://github.com/NVIDIA/NeMo)
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_titanet_small.onnx (ONNX export by sherpa-onnx; "recongition" is upstream's own spelling)
- Licence: **conflicting upstream statements, unresolved.** The NGC card says the NeMo toolkit licence (Apache-2.0);
  NVIDIA's Hugging Face card for the TitaNet family says CC-BY-4.0. Both permit redistribution with attribution, so
  we attribute to satisfy the stricter one. Confirm with NVIDIA before relying on either alone.
- Attribution: "TitaNet (c) NVIDIA, CC-BY-4.0 / Apache-2.0 via NeMo". Koluguri, N. R., Park, T., Ginsburg, B.,
  "TitaNet: Neural Model for speaker representation with 1D Depth-wise separable convolutions and global context",
  ICASSP 2022.

## WeSpeaker ResNet34 (only with `--build-arg SPEAKER_EMBEDDER=wespeaker-r34`)

- Upstream: https://github.com/wenet-e2e/wespeaker
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34.onnx
- Licence: Apache-2.0 (as stated in the README; not re-verified here)
