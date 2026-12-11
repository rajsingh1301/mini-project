"""Keyframe evaluation on the BLV road/sidewalk navigation dataset (Islam et al., ASSETS'24).

Dataset: "A Dataset Focused on Improving the Road and Sidewalk
Navigation Accessibility for Blind and Low-Vision Individuals" (31 segments, presence labels).

Labels say which objects appear in each keyframe, with no boxes, and the frames are a few
keyframes per segment rather than continuous video. So this measures, per keyframe:
  - class-presence precision/recall of the detectors,
  - how often the one alert the app would speak names a class that is not in the frame,
  - how many raw candidate phrases collapse into that one alert.
It cannot measure the tracker, cooldowns or a true false-alert rate over time.

    python tests/eval_blv_keyframes.py /path/to/blv_road_nav_dataset
"""

import argparse
import csv
import re
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
from modules.detector import ObstacleDetector
from modules.instruction import InstructionGenerator

# Our class name -> dataset label
MAPPING = {
    "person": "person", "bicycle": "bicycle", "car": "car", "motorcycle": "motorcycle", "bus": "bus",
    "truck": "truck", "traffic light": "traffic signals", "stop sign": "stop sign",
    "fire hydrant": "fire hydrant", "bench": "bench", "chair": "chair", "dining table": "table",
    "potted plant": "vegetation", "dog": "dog", "cat": "cat", "bird": "bird", "horse": "horse",
    "train": "train", "stairs": "stairs", "door": "flush door",
}
FRAME_NAME = re.compile(r"(video-\d+-segment-\d+)-frame-(\d+)\.jpeg$")


def read_labels(path: Path):
    """One set of present labels per keyframe column."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    return [{r[0].strip().lower() for r in rows[1:] if len(r) > col + 1 and r[col + 1].strip() == "1"}
            for col in range(1, len(rows[0]))]


def shrink(image, max_side: int = 640):
    h, w = image.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    return cv2.resize(image, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) \
        if scale < 1 else image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path, help="Dataset folder with 'Video Frames' and 'Ground Truth Annotation'")
    args = parser.parse_args()
    frames_root, labels_root = args.root / "Video Frames", args.root / "Ground Truth Annotation"

    files = {}
    for p in frames_root.iterdir():
        m = FRAME_NAME.match(p.name)
        if m:
            files.setdefault(m.group(1), {})[int(m.group(2))] = p

    stats = {c: [0, 0, 0] for c in set(MAPPING.values())}  # TP, FP, FN
    alerts = false_alerts = unknown = candidates_total = frames = 0
    detector = ObstacleDetector()
    start = time.time()
    for segment, paths in sorted(files.items()):
        ann = labels_root / f"{segment}.csv"
        if not ann.exists():
            continue
        for ix, labels in enumerate(read_labels(ann)):
            image = cv2.imread(str(paths[ix])) if ix in paths else None
            if image is None:
                continue
            detections = detector.detect(shrink(image))
            predicted = {MAPPING[d["class_name"].lower()] for d in detections if d["class_name"].lower() in MAPPING}
            actual = labels & set(MAPPING.values())
            for c in stats:
                stats[c][0] += c in predicted and c in actual
                stats[c][1] += c in predicted and c not in actual
                stats[c][2] += c not in predicted and c in actual

            gen = InstructionGenerator()
            candidates = []
            for d in detections:
                cls = d["class_name"].lower()
                if cls not in MAPPING:
                    continue
                phrase = gen.build_phrase(cls, gen.determine_direction(d["norm_cx"]), gen.proximity_of(d),
                                          False, d.get("stairs_dir"), "en")
                if phrase:
                    candidates.append((phrase, MAPPING[cls]))
            candidates_total += len(candidates)

            # One top alert per keyframe: every detection treated as confirmed, no cooldown
            engine = InstructionGenerator()
            instruction = engine.generate_instruction([dict(d, hits=config.CONFIRM_HITS) for d in detections],
                                                      now=1000.0)
            if instruction and not engine.last_meta.get("clear", False):
                alerts += 1
                chosen = next((c for phrase, c in candidates if phrase == instruction), None)
                if chosen is None and "obstacles" in instruction.lower():
                    chosen = next((c for _, c in candidates), None)
                if chosen is None:
                    unknown += 1
                elif chosen not in actual:
                    false_alerts += 1
            frames += 1

    tp, fp, fn = (sum(s[i] for s in stats.values()) for i in range(3))
    print(f"frames={frames} device={detector.device} time={time.time() - start:.0f}s")
    print(f"presence precision={100 * tp / max(1, tp + fp):.2f}% recall={100 * tp / max(1, tp + fn):.2f}% "
          f"(TP {tp}, FP {fp}, FN {fn})")
    print(f"top alert names an absent class={100 * false_alerts / max(1, alerts - unknown):.2f}% "
          f"({false_alerts}/{alerts - unknown}, unclassifiable {unknown})")
    print(f"candidates -> one alert per keyframe: {candidates_total} -> {alerts} "
          f"({100 * (candidates_total - alerts) / max(1, candidates_total):.2f}% fewer)")
    print("per class TP/FP/FN:", {c: s for c, s in sorted(stats.items()) if any(s)})


if __name__ == "__main__":
    main()
