"""OCR word accuracy on the Bharat Scene Text Dataset (BSTD) cropped-word test set.

Runs the app's own reader (TextReader.read_scene) on a fixed random sample per language
and prints exact-word and character accuracy. Same sample (seed 20261209, 400 per
language) as the numbers reported for the paper, so runs stay comparable.

Download recognition.zip from https://github.com/Bhashini-IITJ/BharatSceneTextDataset, then:
    python tests/eval_ocr_bstd.py path/to/recognition.zip --lang english
    python tests/eval_ocr_bstd.py path/to/recognition.zip --lang hindi --errors errors.tsv

One language per run: loading both EasyOCR readers in one process can run out of memory.
"""

import argparse
import json
import random
import re
import sys
import time
import unicodedata
import zipfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modules.ocr_reader import TextReader

APP_LANGUAGE = {"english": "en", "hindi": "hi"}


def normalize(text: str, lang: str) -> str:
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "").strip())
    return text.casefold() if lang == "english" else text


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", type=Path, help="BSTD recognition.zip")
    parser.add_argument("--lang", choices=sorted(APP_LANGUAGE), required=True)
    parser.add_argument("--n", type=int, default=400)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--errors", type=Path, help="Write every miss as path, reference, output (TSV)")
    args = parser.parse_args()

    random.seed(args.seed)
    reader = TextReader()
    correct = edits = chars = empty = 0
    misses = []
    start = time.time()
    with zipfile.ZipFile(args.zip) as z:
        data = json.loads(z.read("Recognition/test_recognition_data.json"))
        # Sample from both languages in the original order so the seed picks the same images
        by_lang = {lang: [(k, e) for k, e in data.items() if e["language"] == lang]
                   for lang in ("english", "hindi")}
        sample = {}
        for lang, rows in by_lang.items():
            sample[lang] = random.sample(rows, min(400, len(rows)))[: args.n]
        rows = sample[args.lang]
        for _, item in rows:
            image = cv2.imdecode(np.frombuffer(z.read(item["path"]), np.uint8), cv2.IMREAD_COLOR)
            out = reader.read_scene(image, APP_LANGUAGE[args.lang])["text"] if image is not None else ""
            ref, hyp = normalize(item["text"], args.lang), normalize(out, args.lang)
            correct += ref == hyp
            empty += not hyp
            edits += edit_distance(ref, hyp)
            chars += len(ref)
            if ref != hyp:
                misses.append((item["path"], ref, hyp))

    n = len(rows)
    wrong = n - correct - sum(1 for _, _, hyp in misses if not hyp)
    print(f"{args.lang}: n={n} word_accuracy={100 * correct / n:.2f}% "
          f"char_accuracy={100 * (1 - edits / max(1, chars)):.2f}% "
          f"wrong_text={100 * wrong / n:.1f}% no_text={100 * empty / n:.1f}% "
          f"time={time.time() - start:.0f}s")
    if args.errors:
        args.errors.write_text("".join(f"{p}\t{r}\t{h}\n" for p, r, h in misses), encoding="utf-8")


if __name__ == "__main__":
    main()
