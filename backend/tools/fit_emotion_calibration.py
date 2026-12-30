"""Fit and measure the calibration of the emotion model: vigilvoice/emotion_calibration.npz.

    /tmp/emotion/bin/pip install scikit-learn
    /tmp/emotion/bin/python tools/fit_emotion_calibration.py features.npz           measure only
    /tmp/emotion/bin/python tools/fit_emotion_calibration.py features.npz --write   and write the file

Nobody needs this to run VIGILVOICE; the fitted file is part of the package. features.npz holds, for
each clip, `meta` (language, speaker, emotion, file) and what the model gave for it clean and over a
phone line (300-3400 Hz, 8 kHz, mu-law): p_clean, p_phone (its nine scores), f_clean, f_phone (its
1024 features, output `heard`). Fitted to Kannada (Zenodo 6345107, CC BY 4.0) and Hindi (Kaggle,
vishlb, ODbL). Every speaker is measured by a fit that never heard that speaker. Urdu talk shows
(URDU-Dataset) and English (RAVDESS) are measured only, never fitted.
"""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

sys.path.insert(0, str(Path(__file__).parents[1]))
from make_emotion_model import LABELS as PUBLISHED_LABELS  # noqa: E402
from make_emotion_model import SHA256  # noqa: E402

from vigilvoice.emotion import CALIBRATION, CLASSES, LABELS, calibrated, judge  # noqa: E402

FITTED = ("kn", "hi")
STRAINED = {"anger", "disgust", "fear", "sadness"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("features", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    d = np.load(args.features, allow_pickle=False)
    known = np.isin(d["meta"][:, 2], LABELS)
    language, speaker, label = d["meta"][known, :3].T
    speaker = np.char.add(language, speaker)
    y = np.array([LABELS.index(x) for x in label])
    f = {c: d[f"f_{c}"][known] for c in ("clean", "phone")}
    unit = {c: x / np.linalg.norm(x, axis=1, keepdims=True) * 10 for c, x in f.items()}
    fitted = np.isin(language, FITTED)

    def fit(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        m = LogisticRegression(C=0.03, max_iter=1000, class_weight="balanced")  # C chosen from 0.003 to 0.1
        each = {x: mask.sum() / len(FITTED) / (mask & (language == x)).sum() for x in FITTED}
        weight = np.array([each[x] for x in language[mask]])  # each language counts the same
        m.fit(np.vstack([unit["clean"][mask], unit["phone"][mask]]), np.r_[y[mask], y[mask]],
              sample_weight=np.r_[weight, weight])
        return m.coef_.astype(np.float32), m.intercept_.astype(np.float32)

    final = fit(fitted)
    people = sorted(set(speaker[fitted]))
    with ThreadPoolExecutor(6) as pool:
        without = dict(zip(people, pool.map(lambda p: fit(fitted & (speaker != p)), people)))
    order = [PUBLISHED_LABELS.index(x) for x in LABELS]
    published = {c: d[f"p_{c}"][known][:, order].astype(float) for c in f}
    for c in ("clean", "phone"):
        for name in ("kn", "hi", "ur", "en"):
            rows = np.where(language == name)[0]
            heard = [judge(np.stack([published[c][i], calibrated(f[c][i], *without.get(speaker[i], final))]),
                           name == "en") for i in rows]
            truth = [CLASSES[y[i]] for i in rows]
            pairs = [(h.emotion, t) for h, t in zip(heard, truth) if h.emotion]
            named = [(e, t) for e, t in pairs if e != "distress"]
            strained = [t in STRAINED for e, t in pairs if e in STRAINED or e == "distress"]
            right = sum(e == t for e, t in named) + sum(
                t in STRAINED for e, t in pairs if e == "distress")
            calm = [t in STRAINED for e, t in pairs if e == "calm"]
            print(f"{name} {c:5} {len(rows):4} clips | answered {len(pairs) / len(rows):.0%}, right "
                  f"{right / len(pairs):.0%} | one emotion named {len(named) / len(rows):.0%}, right "
                  f"{sum(e == t for e, t in named) / max(1, len(named)):.0%} | said strained: right "
                  f"{np.mean(strained):.0%}, found {sum(strained) / sum(t in STRAINED for t in truth):.0%}"
                  f" | calm found {sum(h.emotion == 'calm' == t for h, t in zip(heard, truth)) / truth.count('calm'):.0%}"
                  f", said of strained {sum(calm) / sum(t in STRAINED for t in truth):.0%}")
    if args.write:
        np.savez_compressed(CALIBRATION, weights=final[0], bias=final[1],
                            source_sha256=np.array(SHA256))
        print(f"wrote {CALIBRATION} ({CALIBRATION.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
