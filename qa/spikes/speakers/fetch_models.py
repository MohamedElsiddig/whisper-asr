"""Build-time only: download C1 models and record licences from the cards (best effort, failures are written down)."""
import json, os, tarfile, urllib.request

GH = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
SEG = GH + "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
EMB = GH + "speaker-recongition-models/"  # sic: the upstream tag is misspelled
EMBEDDERS = {  # name -> (file, card to read the licence from)
    "campplus-zh-en": ("3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
                       "https://www.modelscope.cn/api/v1/models/iic/speech_campplus_sv_zh_en_16k-common_advanced"),
    "eres2net-en": ("3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx",
                    "https://www.modelscope.cn/api/v1/models/iic/speech_eres2net_sv_en_voxceleb_16k"),
    "wespeaker-r34": ("wespeaker_en_voxceleb_resnet34.onnx", "https://huggingface.co/api/models/Wespeaker/wespeaker-voxceleb-resnet34"),
    "titanet-s": ("nemo_en_titanet_small.onnx", "https://api.ngc.nvidia.com/v2/models/nvidia/nemo/titanet_small"),
}
CARDS = {"segmentation-3.0": "https://huggingface.co/api/models/pyannote/segmentation-3.0",
         "titanet-large (reference)": "https://huggingface.co/api/models/nvidia/speakerverification_en_titanet_large"}


def get(url, dest=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "spike"}), timeout=120) as r:
        data = r.read()
    if dest:
        open(dest, "wb").write(data)
    return data


def licence(url):
    try:
        d = json.loads(get(url))
    except Exception as e:  # a missing card is recorded, not hidden
        return f"CARD UNREACHABLE ({type(e).__name__}: {e})"
    found = d.get("cardData", {}).get("license") or d.get("Data", {}).get("License") or d.get("License")
    if not found:  # NGC / ModelScope shapes differ: keep the licence-looking keys for a human to read
        found = {k: v for k, v in d.items() if "icen" in k.lower()}
    if isinstance(found, dict) and not found:
        raw = json.dumps(d)
        i = raw.find("## Licen")  # NGC keeps the licence as a card section
        found = "card text: " + raw[i:i + 330] if i >= 0 else "NO LICENCE FIELD ON CARD"
    return found


os.makedirs("/models", exist_ok=True)
get(SEG, "/seg.tar.bz2")
tarfile.open("/seg.tar.bz2").extractall("/models")
os.remove("/seg.tar.bz2")
info = {"segmentation": {"file": "sherpa-onnx-pyannote-segmentation-3-0/model.onnx",
                         "licence": licence(CARDS["segmentation-3.0"])},
        "embedders": {}}
for name, (fn, card) in EMBEDDERS.items():
    get(EMB + fn, "/models/" + fn)
    info["embedders"][name] = {"file": fn, "mb": round(os.path.getsize("/models/" + fn) / 1e6, 1), "licence": licence(card)}
info["segmentation"]["mb"] = round(os.path.getsize("/models/sherpa-onnx-pyannote-segmentation-3-0/model.onnx") / 1e6, 1)
info["reference_cards"] = {k: licence(v) for k, v in CARDS.items() if k != "segmentation-3.0"}
json.dump(info, open("/models/MODELS.json", "w"), indent=1)
print(json.dumps(info, indent=1))
