# Third-party models

> **Purpose:** Sources, checksums and licences of the third-party models bundled in the app image. · **Audience:** users, developers · **Status:** current

All bundled models are speaker models run with sherpa-onnx; nothing is downloaded at runtime.

The app image bakes these speaker models ("who spoke") so a running container never downloads any. Each file is
checked against a pinned sha256 in `app/Dockerfile`. They run with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
(Apache-2.0). This file is copied into the image at `/models/speakers/THIRD_PARTY_MODELS.md`.

## pyannote segmentation-3.0

- Upstream: https://huggingface.co/pyannote/segmentation-3.0
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2 (ONNX export by sherpa-onnx)
- Licence: MIT, Copyright (c) 2023 CNRS (full text below; the sherpa-onnx tarball's own LICENSE says 2022 CNRS).
- Attribution: please cite
  - Plaquet, A. and Bredin, H., "Powerset multi-class cross entropy loss for neural speaker diarization", Interspeech 2023.
  - Bredin, H., "pyannote.audio 2.1 speaker diarization pipeline: principle, benchmark, and recipe", Interspeech 2023.

## NVIDIA NeMo TitaNet-Small (`nemo_en_titanet_small.onnx`)

- Upstream: https://catalog.ngc.nvidia.com/orgs/nvidia/teams/nemo/models/titanet_small (NeMo: https://github.com/NVIDIA/NeMo)
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_titanet_small.onnx (ONNX export by sherpa-onnx; "recongition" is upstream's own spelling)
- Licence: Apache-2.0 (the NeMo toolkit licence, per the NGC card; resolved 16 Nov, see below). Full text in the
  image at `/usr/share/common-licenses/Apache-2.0`.
- Attribution: TitaNet-Small (c) NVIDIA Corporation, Apache-2.0 via NeMo; converted to ONNX by sherpa-onnx. Koluguri, N. R., Park, T., Ginsburg, B.,
  "TitaNet: Neural Model for speaker representation with 1D Depth-wise separable convolutions and global context",
  ICASSP 2022.

## WeSpeaker ResNet34 (only with `--build-arg SPEAKER_EMBEDDER=wespeaker-r34`)

- Upstream: https://github.com/wenet-e2e/wespeaker
- Download: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34.onnx
- Licence: CC-BY-4.0 (WeSpeaker: "The pretrained model in WeNet follows the license of it's corresponding dataset";
  VoxCeleb = CC-BY-4.0). Full text in the image at `/usr/share/common-licenses/CC-BY-4.0`. The WeSpeaker *code* is
  Apache-2.0. Attribution: WeSpeaker (wenet-e2e) ResNet34 trained on VoxCeleb; converted to ONNX by sherpa-onnx.

## Licence check, 16 Nov

Verdict: all baked models may be redistributed inside a Docker image, privately or publicly, as long as this file
ships in the image (it does: `/models/speakers/THIRD_PARTY_MODELS.md`). No separate NOTICE file is required: neither
NeMo nor sherpa-onnx has an Apache-2.0 `NOTICE` file to carry forward (both 404), so this file is the notice.

| Model | Licence | Redistribute in image? | What we must ship |
|---|---|---|---|
| TitaNet-Small ONNX | Apache-2.0 (NeMo) | Yes | Attribution above + licence text (`/usr/share/common-licenses/Apache-2.0`, Debian base-files) + note that it was converted to ONNX |
| pyannote segmentation-3.0 ONNX | MIT | Yes | The MIT copyright + permission notice (below) |
| WeSpeaker ResNet34 (opt-in build only) | CC-BY-4.0 | Yes | Attribution, licence link/text (`/usr/share/common-licenses/CC-BY-4.0`), note of change (ONNX export) |
| sherpa-onnx runtime | Apache-2.0 | Yes | Already pip-installed with its own licence metadata |

Findings and sources:

- **TitaNet-Small: the 13 Nov "conflict" is not a conflict.** The CC-BY-4.0 card on Hugging Face is for
  TitaNet-**Large** only (https://huggingface.co/nvidia/speakerverification_en_titanet_large); there is no NVIDIA
  Hugging Face card for TitaNet-Small. The file we bake names its own source: sherpa-onnx's `export-onnx.py` writes
  `url = https://catalog.ngc.nvidia.com/orgs/nvidia/teams/nemo/models/titanet_small` and `comment = "This model is from
  NeMo."` into the ONNX metadata (https://github.com/k2-fsa/sherpa-onnx/tree/master/scripts/nemo/speaker-verification).
  That NGC card (v1.19.0) says: "License to use this model is covered by the license of the NeMo Toolkit", linking
  https://github.com/NVIDIA/NeMo/blob/main/LICENSE (Apache-2.0). The `.nemo` archive (v1.19.0) holds only
  `model_config.yaml` + `model_weights.ckpt`, no README or licence text of its own.
- **NVIDIA site terms** (https://www.nvidia.com/en-us/about-nvidia/terms-of-service/, s. 3.1) limit downloaded
  Materials to personal non-commercial use *unless* "license terms which accompany or are provided with individual
  Materials" allow more; here the accompanying licence is Apache-2.0, which does. We also never download from NGC: the
  build pulls sherpa-onnx's GitHub release asset.
- **sherpa-onnx**: repo LICENSE is Apache-2.0 (https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE). The model
  release page adds no licence of its own: "Each model has its own license. Please see the corresponding repository"
  (https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models).
- **pyannote segmentation-3.0**: MIT, "Copyright (c) 2023 CNRS"
  (https://huggingface.co/pyannote/segmentation-3.0/blob/main/LICENSE). The Hugging Face gate (share contact info,
  may get emails about paid services) is an access condition for downloading from Hugging Face, not a licence term;
  MIT grants "use, copy, modify, merge, publish, distribute, sublicense, and/or sell" to anyone who obtains a copy, and
  we obtain it from sherpa-onnx's ungated GitHub tarball. The only condition: keep the notice below in all copies.
  Citing the two papers is requested, not required.
- **WeSpeaker** (https://github.com/wenet-e2e/wespeaker/blob/master/docs/pretrained.md): pretrained models follow the
  dataset licence; VoxCeleb = CC-BY-4.0. The earlier "Apache-2.0" line here was wrong and is corrected above.

Not checked: the NGC-catalog-specific terms page (only nvidia.com's site terms were read) and legal review by a lawyer.
If the image ever goes public, keep this file in it and re-check the cards for licence changes.

### pyannote segmentation-3.0 licence (MIT)

```
MIT License

Copyright (c) 2023 CNRS

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
