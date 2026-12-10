"""Run YOLO + ByteTrack on a clip and save the boxes (not the video) for the dashboard's video overlay.

Offline tool: the free Streamlit host has no room for a detector, and Gemini reads YouTube clips without
the app ever holding the pixels. So the boxes are computed here once and stored as small JSON in
data/yolo/<id>.json; the dashboard draws them over the player in sync with playback.

    pip install ultralytics yt-dlp
    python tools/yolo_boxes.py https://www.youtube.com/watch?v=SITydDEocp0
    python tools/yolo_boxes.py my_clip.mp4 --id my_clip
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_player import youtube_id  # noqa: E402

# COCO classes a property guard cares about, in the order stored in the JSON
COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 16: "dog"}
NAMES = list(COCO.values())


def download(url: str, out_dir: Path) -> Path:
    import yt_dlp
    opts = {"format": "bv*[height<=720][ext=mp4]/b[height<=720][ext=mp4]/b[height<=720]/b",
            "outtmpl": str(out_dir / "%(id)s.%(ext)s"), "quiet": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
        return Path(y.prepare_filename(info))


def track(video: Path, model_name: str, fps: float, imgsz: int, conf: float, min_track: int) -> dict:
    import cv2
    from ultralytics import YOLO

    model = YOLO(model_name)
    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, round(src_fps / fps))
    out, k = [], 0
    while True:
        ok, img = cap.read()
        if not ok:
            break
        if k % step == 0:
            r = model.track(img, persist=True, tracker="bytetrack.yaml", imgsz=imgsz, conf=conf,
                            classes=list(COCO), verbose=False)[0]
            boxes = []
            if r.boxes is not None and len(r.boxes):
                ids = r.boxes.id.int().tolist() if r.boxes.id is not None else [0] * len(r.boxes)
                for c, tid, p, xy in zip(r.boxes.cls.int().tolist(), ids, r.boxes.conf.tolist(), r.boxes.xyxyn.tolist()):
                    # [class index into names, track id, confidence, x1, y1, x2, y2] with corners as 0-1 fractions
                    boxes.append([NAMES.index(COCO[c]), tid, round(p, 2), *(round(v, 4) for v in xy)])
            out.append([round(k / src_fps, 3), boxes])
        k += 1
    cap.release()
    return {"model": model_name, "tracker": "ByteTrack", "w": w, "h": h, "fps": round(src_fps / step, 2),
            "min_track": min_track, "names": NAMES, "frames": tidy(out, min_track)}


def tidy(frames: list, min_track: int) -> list:
    """Drop tracks seen in fewer than min_track detector frames (flicker, or an ID switch when the camera moves),
    then number the rest 1, 2, 3... in order of first appearance. Running it twice changes nothing."""
    seen: dict[int, int] = {}
    for _, boxes in frames:
        for b in boxes:
            seen[b[1]] = seen.get(b[1], 0) + 1
    new_id: dict[int, int] = {}
    out = []
    for t, boxes in frames:
        kept = []
        for b in boxes:
            if seen[b[1]] >= min_track:
                kept.append([b[0], new_id.setdefault(b[1], len(new_id) + 1), *b[2:]])
        out.append([t, kept])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="YouTube URL or local video file")
    ap.add_argument("--id", help="output name (default: the YouTube id or the file name)")
    ap.add_argument("--model", default="yolo11s.pt")
    ap.add_argument("--fps", type=float, default=10.0, help="frames per second to run the detector on")
    ap.add_argument("--imgsz", type=int, default=960, help="inference size; aerial objects are small")
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--min-track", type=int, default=5, help="drop tracks seen in fewer detector frames")
    a = ap.parse_args()

    yt = youtube_id(a.source)
    with tempfile.TemporaryDirectory() as tmp:  # the downloaded clip is only used here, never stored
        video = download(a.source, Path(tmp)) if yt else Path(a.source)
        t0 = time.perf_counter()
        data = track(video, a.model, a.fps, a.imgsz, a.conf, a.min_track)
    data["source"] = a.source
    name = a.id or yt or Path(a.source).stem
    out = ROOT / "data" / "yolo" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")))
    n = sum(len(b) for _, b in data["frames"])
    tracks = {(names, tid) for _, bs in data["frames"] for names, tid, *_ in bs}
    print(f"{len(data['frames'])} frames at {data['fps']} fps, {n} boxes, {len(tracks)} tracks, "
          f"{time.perf_counter() - t0:.0f} s -> {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
