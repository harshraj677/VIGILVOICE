"""Make the speech emotion model that the emotion worker reads. Once for each computer.

    python3 -m venv /tmp/emotion && /tmp/emotion/bin/pip install torch torchaudio funasr onnx onnxruntime onnxscript
    /tmp/emotion/bin/python tools/make_emotion_model.py            (from backend/, about 2 GB is downloaded)

emotion2vec+ large, by Ziyang Ma and others (https://github.com/ddlBoJack/emotion2vec), under the FunASR
Model License: use and change it, keep the name and the source. This changes only its file format, to
ONNX, so that VIGILVOICE needs neither PyTorch nor FunASR to run it. The result is written only if it
gives the same answers as the original. The official file is checked by its SHA-256 before it is opened.
"""

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://huggingface.co/emotion2vec/emotion2vec_plus_large/resolve/6c303ba987b86b93193de93e34bb2b077a6bedc4/"
SHA256 = "be501a01f26fcdc7663a062dff86af839afbaef7c4de32f5e42d7e1ad2784da4"
FILES = ("config.yaml", "configuration.json", "tokens.txt", "model.pt")
LABELS = ["angry", "disgusted", "fearful", "happy", "neutral", "other", "sad", "surprised", "unknown"]


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--official", type=Path, default=Path("var/models/emotion2vec_official"),
                        help="folder for the original files; it can be deleted afterwards")
    parser.add_argument("--out", type=Path, default=Path("var/models/emotion2vec_plus_large"))
    args = parser.parse_args()
    args.official.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if not (args.official / name).exists():
            print(f"downloading {name}", flush=True)
            part = args.official / f"{name}.part"
            urllib.request.urlretrieve(SOURCE + name, part)
            part.rename(args.official / name)
    if (found := sha256(args.official / "model.pt")) != SHA256:
        sys.exit(f"model.pt is not the file this was written for: {found}")

    import numpy as np
    import onnxruntime
    import torch

    torch.load(args.official / "model.pt", map_location="cpu", weights_only=True)  # refuses code
    from funasr import AutoModel

    model = AutoModel(model=str(args.official), device="cpu", disable_update=True).model.eval()

    class Whole(torch.nn.Module):
        """Sound in; out come one probability for each label, as the model's own `inference` gives
        them, and what it heard as 1024 numbers, for the calibration (emotion_calibration.npz)."""

        def __init__(self) -> None:
            super().__init__()
            self.model = model

        def forward(self, sound: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
            mean = sound.mean(dim=1, keepdim=True)
            spread = sound.var(dim=1, keepdim=True, unbiased=False)
            got = self.model.extract_features((sound - mean) / torch.sqrt(spread + 1e-5),
                                              padding_mask=None)
            heard = got["x"].mean(dim=1)
            return torch.softmax(self.model.proj(heard), dim=-1), heard

    whole = Whole().eval()
    tokens = [x.split("/")[-1].strip().strip("<>") for x in
              (args.official / "tokens.txt").read_text("utf-8").split()]
    print("labels in the model:", tokens)
    if [{"unk": "unknown"}.get(t, t) for t in tokens] != LABELS:
        sys.exit("The labels are not in the order this expects.")
    args.out.mkdir(parents=True, exist_ok=True)
    made = args.out / "model.onnx.part"
    with torch.no_grad():
        torch.onnx.export(whole, (torch.randn(1, 48_000),), str(made), input_names=["sound"],
                          output_names=["scores", "heard"], opset_version=17, dynamo=False,
                          dynamic_axes={"sound": {1: "samples"}})
    session = onnxruntime.InferenceSession(str(made), providers=["CPUExecutionProvider"])
    worst = 0.0
    for seconds in (1.0, 1.37, 2.5, 4.0, 7.77, 12.0):  # other lengths than the one it was made with
        t = np.arange(int(16_000 * seconds)) / 16_000
        sound = (np.sin(2 * np.pi * (140 + 60 * np.sin(5 * t)) * t) * (0.4 + 0.3 * np.sin(9 * t))
                 + np.random.default_rng(7).normal(0, 0.02, t.size)).astype(np.float32)[None]
        with torch.no_grad():
            expected = whole(torch.from_numpy(sound))[0].numpy()
        worst = max(worst, float(np.abs(session.run(None, {"sound": sound})[0] - expected).max()))
    print(f"largest difference from the original: {worst:.6f}")
    if worst > 0.002:
        made.unlink()
        sys.exit("The converted model does not answer like the original. Nothing was written.")
    made.replace(args.out / "model.onnx")
    (args.out / "model.json").write_text(json.dumps({
        "name": "emotion2vec_plus_large", "sha256": sha256(args.out / "model.onnx"),
        "source": SOURCE, "source_sha256": SHA256, "license": "FunASR Model License 1.1",
        "labels": LABELS, "sample_rate": 16_000}, indent=2) + "\n")
    print(f"ready: {args.out}")


if __name__ == "__main__":
    main()
