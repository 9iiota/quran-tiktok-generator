"""Finding background footage in a movie automatically ("harvesting").

    python -m qtg harvest "F:/movies/Some Film.mp4" --to anime
    python -m qtg harvest --accept anime

It works in three steps:

1. analyze: one pass over the whole movie (slow, cached in .cache/harvest).
   For every frame it notes the cut detection value and the brightness. Four
   times a second it also measures the motion (optical flow) and asks CLIP how
   likely the left, middle and right square of the picture show a person or
   an animal, or text or a black screen.
2. select: from those numbers, pick the pieces worth using. This is instant,
   so the thresholds can change without analyzing the movie again.
3. export: cut the pieces with ffmpeg into ``<clip folder>/_review``, next to
   a review.html page to look through them. Delete the ones you don't want,
   then ``--accept`` moves the rest into the clip folder.

Pieces where only one side of the picture is free of people are exported
cropped to that side, the way you would crop them by hand.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .config import HarvestSettings
from .ffmpeg import ffmpeg, ffprobe

ANALYSIS_VERSION = 4
GRID_PER_SECOND = 4  # motion and CLIP samples per second
DECODE_SIZE = (640, 360)  # frames are read at this size (CLIP looks at squares of it,
                          # the person detector at all of it); decoding is no slower than smaller
SMALL_SIZE = (160, 90)  # cut detection, brightness and optical flow use this size
FLOW_GAP = 3  # optical flow compares a frame with the one this many frames before it
REGIONS = "LCR"  # left, centre and right square of the picture
REVIEW_FOLDER = "_review"
CLIP_BATCH = 64  # frames per CLIP batch (three squares each)
CLIP_EVERY = 2  # CLIP looks at every 2nd sample (people don't pop up for 1/4 s)

# CLIP compares every square with all of these descriptions. The "people"
# ones count as living beings, the "bad" ones as unusable, the rest as fine.
PEOPLE_PROMPTS = [
    "a person", "an anime character", "a girl", "a boy", "a man", "a woman",
    "a group of people", "a close-up of a face", "a hand", "a person seen from behind",
    "an animal", "a cat", "a dog", "a bird", "a fish",
    "a crowd of people", "students", "people sitting", "a person standing in a doorway",
    "a silhouette of a person", "legs and feet", "an anime girl", "an anime boy",
    "a person far away", "people walking", "a child", "an old man", "a person's back",
    "a person holding something", "a body",
]
BAD_PROMPTS = [
    "text", "a title card", "film credits", "a black screen", "end credits", "japanese text",
    "a list of names", "a picture inside a frame on a plain background",
    "white text on a dark background",
]
SCENERY_PROMPTS = [
    "a landscape", "an empty street", "the sky with clouds", "a city at night",
    "an empty room", "a building", "a train", "the sea", "a forest", "a field of grass",
    "a river", "mountains", "a starry night sky", "rain", "a road", "a lake", "a sunset",
    "flowers", "trees", "an empty classroom", "a bridge", "a town", "a window",
    "a table with objects", "a train station", "power lines", "a shrine", "snow",
]
PROMPT_TEMPLATE = "a frame from a movie showing {}"

# The person detector: YOLOX-s (Apache 2.0, github.com/Megvii-BaseDetection/YOLOX),
# trained on COCO. Downloaded once into .cache/harvest/models.
DETECTOR_URL = ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/"
                "0.1.1rc0/yolox_s.onnx")
DETECTOR_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
DETECTOR_SIZE = 640
LIVING_CLASSES = (0, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23)  # person, bird, cat, dog, horse, ... giraffe
DETECTION_FLOOR = 0.2  # weaker detections aren't stored at all

Progress = Callable[[int, int], None]  # (frames done, total frames)


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------


@dataclass
class Analysis:
    """Everything measured in one pass over a movie. Arrays per frame
    (``delta``, ``luma``) or per sample (the rest, every ``step`` frames)."""

    movie: str
    fps: float
    width: int
    height: int
    frames: int
    step: int  # frames between samples
    delta: np.ndarray  # colour change from the previous frame (cut detection), 0-255
    luma: np.ndarray  # mean brightness, 0-255
    motion: np.ndarray  # per sample: max(camera, content) motion, picture widths per second
    camera: np.ndarray  # per sample: camera motion (median optical flow)
    content: np.ndarray  # per sample: content motion (90th percentile of flow minus camera)
    # CLIP image features of the L/C/R squares of every CLIP_EVERY-th sample:
    # (samples / CLIP_EVERY, 3, D). Kept so prompts can change without analyzing again.
    features: np.ndarray
    model: str = ""
    # Per sample and region (L, C, R square): motion inside that part alone, so a
    # still picture with people moving on one side doesn't count as moving.
    regions: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    # People and animals found by the detector: per detection the CLIP sample it
    # belongs to (sample // CLIP_EVERY) and [x1, y1, x2, y2 (0-1 of the picture), score].
    det_index: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int32))
    detections: np.ndarray = field(default_factory=lambda: np.zeros((0, 5), np.float32))
    # Filled by score(): per sample and region (L, C, R) the chance of a person
    # or animal, and of text / credits / a black screen. Not saved.
    people: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    bad: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))

    @property
    def duration(self) -> float:
        return self.frames / self.fps

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {k: getattr(self, k) for k in
                ("movie", "fps", "width", "height", "frames", "step", "model")}
        meta["version"] = ANALYSIS_VERSION
        temp = path.with_name(path.stem + ".tmp.npz")
        np.savez_compressed(temp, meta=json.dumps(meta), delta=self.delta, luma=self.luma,
                            motion=self.motion, camera=self.camera, content=self.content,
                            features=self.features, regions=self.regions,
                            det_index=self.det_index, detections=self.detections)
        temp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Optional["Analysis"]:
        try:
            with np.load(path) as data:
                meta = json.loads(str(data["meta"]))
                if meta.pop("version", None) != ANALYSIS_VERSION:
                    return None
                arrays = {k: data[k] for k in
                          ("delta", "luma", "motion", "camera", "content", "features", "regions",
                           "det_index", "detections")}
        except (OSError, KeyError, ValueError):
            return None
        return cls(**meta, **arrays)


@dataclass(frozen=True)
class VideoInfo:
    fps: float
    width: int
    height: int
    duration: float

    @property
    def frames(self) -> int:
        return int(round(self.duration * self.fps))


def probe(movie: Path) -> VideoInfo:
    if ffprobe() is None:
        return probe_without_ffprobe(movie)
    result = subprocess.run(
        [ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,avg_frame_rate,r_frame_rate:format=duration", "-of", "json",
         str(movie)],
        capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise ValueError(f"Can't read {movie.name}: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    if not data.get("streams"):
        raise ValueError(f"{movie.name} has no video")
    stream = data["streams"][0]

    def rate(text: str) -> float:
        top, _, bottom = (text or "0/0").partition("/")
        return float(top) / float(bottom) if bottom and float(bottom) else 0.0

    fps = rate(stream.get("avg_frame_rate")) or rate(stream.get("r_frame_rate")) or 24.0
    return VideoInfo(fps=fps, width=int(stream["width"]), height=int(stream["height"]),
                     duration=float(data["format"]["duration"]))


def probe_without_ffprobe(movie: Path) -> VideoInfo:
    """probe() with the ffmpeg pip installs, which comes without ffprobe."""
    from moviepy.video.io.ffmpeg_reader import ffmpeg_parse_infos

    try:
        info = ffmpeg_parse_infos(str(movie))
    except (IOError, OSError) as error:
        raise ValueError(f"Can't read {movie.name}: {error}") from error
    if not info.get("video_found"):
        raise ValueError(f"{movie.name} has no video")
    width, height = info["video_size"]
    return VideoInfo(fps=float(info.get("video_fps") or 24.0), width=int(width),
                     height=int(height), duration=float(info["duration"]))


def cache_path(cache_dir: Path, movie: Path, settings: HarvestSettings) -> Path:
    stat = movie.stat()
    slug = re.sub(r"[^\w.-]+", "_", movie.stem)[:60]
    model = re.sub(r"[^\w.-]+", "_", f"{settings.model}-{settings.pretrained}")
    return cache_dir / "harvest" / f"{slug}-{stat.st_size}-{int(stat.st_mtime)}-{model}.npz"


def analyze(movie: Path, settings: HarvestSettings, cache_dir: Path,
            progress: Optional[Progress] = None, use_cache: bool = True,
            people: bool = True, log: Optional[Callable[[str], None]] = None) -> Analysis:
    """Measure the whole movie (or load the measurements from the cache)."""
    path = cache_path(cache_dir, movie, settings)
    models = cache_dir / "harvest" / "models"
    analysis = Analysis.load(path) if use_cache and people and path.is_file() else None
    if analysis is None:
        scorer = ClipScorer(settings, models, log) if people else None
        detector = PersonDetector(models, log) if people else None
        analysis = _measure(movie, settings, scorer, progress, detector)
        if people:
            analysis.save(path)
    if people:
        score(analysis, Prompts(settings, models, log))
    return analysis


def cached(movie: Path, settings: HarvestSettings, cache_dir: Path) -> Optional[Analysis]:
    """The analysis of a movie if it was analyzed before (scored), else None."""
    path = cache_path(cache_dir, movie, settings)
    analysis = Analysis.load(path) if path.is_file() else None
    if analysis is not None:
        score(analysis, Prompts(settings, cache_dir / "harvest" / "models"))
    return analysis


def analyzed_movies(cache_dir: Path) -> list[dict]:
    """Movies with a cached analysis: [{movie, duration, analyzed}], newest first."""
    found = []
    for path in sorted((cache_dir / "harvest").glob("*.npz"), key=lambda p: -p.stat().st_mtime):
        try:
            with np.load(path) as data:
                meta = json.loads(str(data["meta"]))
        except (OSError, KeyError, ValueError):
            continue
        movie = Path(meta.get("movie", ""))
        if meta.get("version") == ANALYSIS_VERSION and movie.is_file():
            found.append({"movie": str(movie), "duration": meta["frames"] / meta["fps"],
                          "analyzed": path.stat().st_mtime})
    return found


def shot_ranges(analysis: Analysis, settings: HarvestSettings) -> list[tuple[float, float]]:
    """(start, end) in seconds of every shot, without the trimmed edges."""
    bounds = [0] + find_cuts(analysis.delta, analysis.fps, settings.cut_threshold) + [analysis.frames]
    trim = settings.trim
    return [(a / analysis.fps + trim, max(a / analysis.fps + trim, b / analysis.fps - trim))
            for a, b in zip(bounds[:-1], bounds[1:])]


def score(analysis: Analysis, prompts: "Prompts") -> Analysis:
    """Fill analysis.people and .bad from the CLIP features and the prompts."""
    samples = len(analysis.motion)
    if not len(analysis.features):
        analysis.people = analysis.bad = np.zeros((0, 3), np.float32)
        return analysis
    people, bad = prompts.score(analysis.features)
    analysis.people = np.repeat(people, CLIP_EVERY, axis=0)[:samples]
    analysis.bad = np.repeat(bad, CLIP_EVERY, axis=0)[:samples]
    return analysis


def _measure(movie: Path, settings: HarvestSettings, scorer: Optional["ClipScorer"],
             progress: Optional[Progress], detector: Optional["PersonDetector"] = None) -> Analysis:
    import tempfile
    from concurrent.futures import Future, ThreadPoolExecutor

    import cv2

    info = probe(movie)
    step = max(1, round(info.fps / GRID_PER_SECOND))
    width, height = DECODE_SIZE
    frame_bytes = width * height * 3
    command = [ffmpeg(), "-v", "error", "-hwaccel", "auto", "-i", str(movie), "-map", "0:v:0",
               "-vf", f"scale={width}:{height}:flags=area", "-f", "rawvideo",
               "-pix_fmt", "rgb24", "-"]
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                               bufsize=frame_bytes * 4)

    expected = info.frames
    delta = np.zeros(expected + 64, np.float32)
    luma = np.zeros(expected + 64, np.float32)
    motion, camera, content = [], [], []
    region_motion: list[tuple[float, float, float]] = []
    pending: list[np.ndarray] = []  # frames waiting for CLIP
    scored: list[Future] = []  # CLIP runs on its own thread (and the GPU) meanwhile
    grays: list[np.ndarray] = []  # the last FLOW_GAP + 1 small grey frames
    previous_hsv = None
    buffer = bytearray(frame_bytes)
    view = memoryview(buffer)
    index = 0
    samples = 0
    worker = ThreadPoolExecutor(max_workers=1)

    def send_pending():
        if pending and scorer:
            # Don't let unscored frames pile up when CLIP is slower than decoding.
            while sum(not f.done() for f in scored) >= 4:
                next(f for f in scored if not f.done()).result()
            batch = np.stack(pending)
            scored.append(worker.submit(
                lambda frames: (scorer.score(frames),
                                [detector.detect(f) for f in frames] if detector else []), batch))
        pending.clear()

    try:
        while True:
            got = 0
            while got < frame_bytes:
                chunk = process.stdout.readinto(view[got:])
                if not chunk:
                    break
                got += chunk
            if got < frame_bytes:
                break
            frame = np.frombuffer(buffer, np.uint8).reshape(height, width, 3)
            small = cv2.resize(frame, SMALL_SIZE, interpolation=cv2.INTER_AREA)
            hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV).astype(np.int16)
            gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
            if index >= len(delta):
                delta = np.concatenate([delta, np.zeros(4096, np.float32)])
                luma = np.concatenate([luma, np.zeros(4096, np.float32)])
            if previous_hsv is not None:
                delta[index] = float(np.abs(hsv - previous_hsv).mean())
            previous_hsv = hsv
            luma[index] = float(gray.mean())
            grays.append(gray)
            if len(grays) > FLOW_GAP + 1:
                grays.pop(0)
            if index % step == 0:
                c, m, parts = flow_motions(grays[0], gray, info.fps, len(grays) - 1)
                region_motion.append(parts)
                camera.append(c)
                content.append(m)
                motion.append(max(c, m))
                if samples % CLIP_EVERY == 0:
                    pending.append(frame.copy())
                    if len(pending) >= CLIP_BATCH:
                        send_pending()
                samples += 1
            index += 1
            if progress and index % 240 == 0:
                progress(index, expected)
        send_pending()
        results = [f.result() for f in scored]
    finally:
        if process.stdout:
            process.stdout.close()
        if process.poll() is None:
            process.kill()  # stopped early (Ctrl+C or an error)
        process.wait()
        worker.shutdown(wait=True, cancel_futures=True)
    if index == 0:
        errors.seek(0)
        message = errors.read().decode("utf-8", "replace").strip()
        errors.close()
        raise ValueError(f"ffmpeg could not read {movie.name}: {message or 'no frames'}")
    errors.close()
    if progress:
        progress(index, index)

    return Analysis(
        movie=str(movie), fps=info.fps, width=info.width, height=info.height, frames=index,
        step=step, delta=delta[:index], luma=luma[:index],
        motion=np.array(motion, np.float32), camera=np.array(camera, np.float32),
        content=np.array(content, np.float32),
        features=(np.concatenate([r[0] for r in results]) if results
                  else np.zeros((0, 3, 0), np.float16)),
        det_index=np.array([i for i, found in enumerate(f for r in results for f in r[1])
                            for _ in found], np.int32),
        detections=(np.concatenate([found for r in results for found in r[1]]).astype(np.float32)
                    if any(len(found) for r in results for found in r[1])
                    else np.zeros((0, 5), np.float32)),
        model=f"{settings.model}/{settings.pretrained}" if scorer else "",
        regions=np.array(region_motion, np.float32).reshape(-1, 3),
    )


def flow_motion(before: np.ndarray, after: np.ndarray, fps: float,
                gap: int) -> tuple[float, float]:
    """(camera, content) motion between two grey frames, in picture widths per
    second. Camera = how far the whole picture moves (pans, tilts); content =
    how much parts move on their own (water, rain, zooms, things passing by)."""
    camera, content, _ = flow_motions(before, after, fps, gap)
    return camera, content


def flow_motions(before: np.ndarray, after: np.ndarray, fps: float,
                 gap: int) -> tuple[float, float, tuple[float, float, float]]:
    """Like flow_motion, plus the motion inside the left, centre and right
    square alone: max(camera, content) measured on that part only."""
    import cv2

    if gap <= 0:
        return 0.0, 0.0, (0.0, 0.0, 0.0)
    flow = cv2.calcOpticalFlowFarneback(before, after, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    scale = fps / gap / before.shape[1]
    border = 4  # the flow is unreliable at the edges

    def measure(part: np.ndarray) -> tuple[float, float]:
        part = part.reshape(-1, 2)
        shift = np.median(part, axis=0)
        residual = np.hypot(part[:, 0] - shift[0], part[:, 1] - shift[1])
        return float(np.hypot(*shift)) * scale, float(np.percentile(residual, 90)) * scale

    inner = flow[border:-border, border:-border]
    camera, content = measure(inner)
    height, width = before.shape[:2]
    side = min(height, width)
    parts = []
    for x in square_starts(width, side):
        left, right = max(x, border), min(x + side, width - border)
        parts.append(max(measure(inner[:, left - border:right - border])))
    return camera, content, (parts[0], parts[1], parts[2])


def model_name(settings: HarvestSettings) -> str:
    return re.sub(r"[^\w.-]+", "_", f"{settings.model}-{settings.pretrained}")


class ClipScorer:
    """Turns the left, centre and right square of frames into CLIP features.

    CLIP runs with ONNX Runtime on DirectML, i.e. on any DirectX 12 GPU
    (NVIDIA, AMD or Intel), falling back to the CPU. PyTorch and OpenCLIP are
    only needed once, to convert the model (kept in .cache/harvest/models).
    """

    def __init__(self, settings: HarvestSettings, folder: Path,
                 log: Optional[Callable[[str], None]] = None):
        try:
            import onnxruntime
        except ImportError:
            raise ValueError("Finding people needs ONNX Runtime: "
                             "pip install onnxruntime-directml (see README)") from None
        model_path = folder / f"{model_name(settings)}.onnx"
        info_path = folder / f"{model_name(settings)}.json"
        if not model_path.is_file() or not info_path.is_file():
            if log:
                log(f"Preparing the CLIP model {settings.model} (only the first time)...")
            convert_image_model(settings, model_path, info_path)
        info = json.loads(info_path.read_text(encoding="utf-8"))
        self.size = int(info["size"])
        self.mean = np.array(info["mean"], np.float32).reshape(1, 1, 1, 3)
        self.std = np.array(info["std"], np.float32).reshape(1, 1, 1, 3)
        options = onnxruntime.SessionOptions()
        options.enable_mem_pattern = False  # required by DirectML
        options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
        available = onnxruntime.get_available_providers()
        providers = [p for p in ("DmlExecutionProvider", "CPUExecutionProvider") if p in available]
        self.session = onnxruntime.InferenceSession(str(model_path), options,
                                                    providers=providers)
        self.device = "CPU" if self.session.get_providers()[0] == "CPUExecutionProvider" else "GPU"

    def score(self, frames: np.ndarray) -> np.ndarray:
        """frames: (n, h, w, 3) RGB. Returns normalised features (n, 3, D) for L/C/R."""
        import cv2

        n, h, w, _ = frames.shape
        side = min(h, w)
        squares = [cv2.resize(frame[:side, x:x + side], (self.size, self.size),
                              interpolation=cv2.INTER_CUBIC)
                   for frame in frames for x in square_starts(w, side)]
        batch = (np.stack(squares).astype(np.float32) / 255 - self.mean) / self.std
        features = self.session.run(None, {"image": batch.transpose(0, 3, 1, 2).copy()})[0]
        return features.reshape(n, 3, -1).astype(np.float16)


class PersonDetector:
    """Finds people and animals in a frame (YOLOX-s on DirectML or the CPU).
    Unlike CLIP, which judges a whole square at once, it also sees small and
    distant figures, and says where they are."""

    def __init__(self, folder: Path, log: Optional[Callable[[str], None]] = None):
        import onnxruntime

        path = folder / "yolox_s.onnx"
        if not path.is_file():
            if log:
                log("Downloading the person detector (35 MB, only the first time)...")
            download(DETECTOR_URL, path, DETECTOR_SHA256)
        options = onnxruntime.SessionOptions()
        options.enable_mem_pattern = False
        options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
        available = onnxruntime.get_available_providers()
        providers = [p for p in ("DmlExecutionProvider", "CPUExecutionProvider") if p in available]
        self.session = onnxruntime.InferenceSession(str(path), options, providers=providers)
        grids, strides = [], []
        for stride in (8, 16, 32):
            cells = DETECTOR_SIZE // stride
            ys, xs = np.meshgrid(np.arange(cells), np.arange(cells), indexing="ij")
            grids.append(np.stack((xs, ys), 2).reshape(-1, 2))
            strides.append(np.full((cells * cells, 1), stride))
        self.grids = np.concatenate(grids).astype(np.float32)
        self.strides = np.concatenate(strides).astype(np.float32)

    def detect(self, frame: np.ndarray) -> np.ndarray:
        """frame: (h, w, 3) RGB. Returns (k, 5): x1, y1, x2, y2 as fractions, score."""
        import cv2

        height, width = frame.shape[:2]
        ratio = min(DETECTOR_SIZE / height, DETECTOR_SIZE / width)
        image = np.full((DETECTOR_SIZE, DETECTOR_SIZE, 3), 114, np.uint8)
        resized = cv2.resize(frame[..., ::-1], (int(width * ratio), int(height * ratio)))  # BGR
        image[:resized.shape[0], :resized.shape[1]] = resized
        out = self.session.run(None, {"images": image.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        centre = (out[:, :2] + self.grids) * self.strides
        size = np.exp(out[:, 2:4]) * self.strides
        scores = (out[:, 4:5] * out[:, 5:])[:, LIVING_CLASSES].max(axis=1)
        keep = scores >= DETECTION_FLOOR
        if not keep.any():
            return np.zeros((0, 5), np.float32)
        centre, size, scores = centre[keep], size[keep], scores[keep]
        boxes = np.concatenate([centre - size / 2, centre + size / 2], axis=1) / ratio
        chosen = cv2.dnn.NMSBoxes([[float(x1), float(y1), float(x2 - x1), float(y2 - y1)]
                                   for x1, y1, x2, y2 in boxes], scores.tolist(),
                                  DETECTION_FLOOR, 0.45)
        chosen = np.array(chosen, dtype=np.int64).reshape(-1)
        boxes = boxes[chosen] / [width, height, width, height]
        return np.concatenate([np.clip(boxes, 0, 1), scores[chosen, None]], axis=1).astype(np.float32)


def download(url: str, path: Path, sha256: str) -> None:
    import urllib.request

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(temp, "wb") as file:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                file.write(chunk)
    except OSError as error:
        temp.unlink(missing_ok=True)
        raise ValueError(f"Could not download {url}: {error}") from None
    if digest.hexdigest() != sha256:
        temp.unlink(missing_ok=True)
        raise ValueError(f"The download of {path.name} is damaged (checksum mismatch); try again")
    temp.replace(path)


def detected_regions(analysis: Analysis, threshold: float) -> np.ndarray:
    """Per sample and region (L, C, R): True where a detected person or animal
    (at least `threshold` sure) reaches into that part of the picture."""
    samples = len(analysis.motion)
    hits = np.zeros((samples, 3), bool)
    if not len(analysis.detections):
        return hits
    side = min(1.0, analysis.height / analysis.width)
    starts = [x / analysis.width for x in square_starts(analysis.width, analysis.height)]
    strong = analysis.detections[:, 4] >= threshold
    for index, box in zip(analysis.det_index[strong], analysis.detections[strong]):
        for region, start in enumerate(starts):
            if box[0] < start + side and box[2] > start:
                first = int(index) * CLIP_EVERY
                hits[first:first + CLIP_EVERY, region] = True
    return hits


def people_spans(analysis: Analysis, start: float, end: float,
                 threshold: float) -> list[list[float]]:
    """Where (as [left, right] fractions of the width) people or animals were
    detected between two moments, merged."""
    if not len(analysis.detections):
        return []
    per_clip_sample = analysis.fps / analysis.step / CLIP_EVERY
    first, last = int(start * per_clip_sample), int(math.ceil(end * per_clip_sample))
    mask = ((analysis.det_index >= first) & (analysis.det_index < last)
            & (analysis.detections[:, 4] >= threshold))
    spans = sorted([float(b[0]), float(b[2])] for b in analysis.detections[mask])
    merged: list[list[float]] = []
    for left, right in spans:
        if merged and left <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])
    return [[round(l, 4), round(r, 4)] for l, r in merged]


class Prompts:
    """The CLIP text features of the prompts, to score image features with."""

    def __init__(self, settings: HarvestSettings, folder: Path,
                 log: Optional[Callable[[str], None]] = None):
        texts = [PROMPT_TEMPLATE.format(p) for p in PEOPLE_PROMPTS + BAD_PROMPTS + SCENERY_PROMPTS]
        digest = hashlib.sha1("\n".join(texts).encode("utf-8")).hexdigest()[:10]
        path = folder / f"{model_name(settings)}-text-{digest}.npz"
        if not path.is_file():
            if log:
                log("Preparing the CLIP descriptions (only when they change)...")
            convert_text(settings, texts, path)
        with np.load(path) as data:
            self.text = data["text"].astype(np.float32)
            self.scale = float(data["scale"])
        self.people = slice(0, len(PEOPLE_PROMPTS))
        self.bad = slice(len(PEOPLE_PROMPTS), len(PEOPLE_PROMPTS) + len(BAD_PROMPTS))

    def score(self, features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """features: (n, 3, D). Returns (people, bad) chances, each (n, 3)."""
        n = features.shape[0]
        logits = self.scale * features.reshape(n * 3, -1).astype(np.float32) @ self.text.T
        logits -= logits.max(axis=1, keepdims=True)
        chances = np.exp(logits)
        chances /= chances.sum(axis=1, keepdims=True)
        people = chances[:, self.people].sum(axis=1).reshape(n, 3)
        bad = chances[:, self.bad].sum(axis=1).reshape(n, 3)
        return people.astype(np.float32), bad.astype(np.float32)


def load_clip(settings: HarvestSettings):
    try:
        import open_clip
        import torch
    except ImportError:
        raise ValueError("Preparing the CLIP model needs PyTorch and OpenCLIP (see README): "
                         "pip install torch --index-url https://download.pytorch.org/whl/cpu "
                         "and pip install open_clip_torch onnx") from None
    model, _, preprocess = open_clip.create_model_and_transforms(
        settings.model, pretrained=settings.pretrained)
    model.eval()
    return torch, open_clip, model, preprocess


def convert_image_model(settings: HarvestSettings, model_path: Path, info_path: Path) -> None:
    """Download an OpenCLIP model and save its image half as ONNX."""
    import warnings

    torch, _, model, preprocess = load_clip(settings)
    size = model.visual.image_size
    size = size[0] if isinstance(size, (tuple, list)) else int(size)
    normalize = next(t for t in preprocess.transforms if type(t).__name__ == "Normalize")

    class ImageEncoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = model

        def forward(self, image):
            features = self.model.encode_image(image)
            return features / features.norm(dim=-1, keepdim=True)

    model_path.parent.mkdir(parents=True, exist_ok=True)
    temp = model_path.with_name(model_path.stem + ".tmp.onnx")
    with torch.no_grad(), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        torch.onnx.export(ImageEncoder(), (torch.zeros(2, 3, size, size),), str(temp),
                          input_names=["image"], output_names=["features"],
                          dynamic_axes={"image": {0: "n"}, "features": {0: "n"}},
                          opset_version=17, dynamo=False)
    temp.replace(model_path)
    info_path.write_text(json.dumps({"size": size, "mean": list(normalize.mean),
                                     "std": list(normalize.std)}), encoding="utf-8")


def convert_text(settings: HarvestSettings, texts: list[str], path: Path) -> None:
    """Save the normalised CLIP features of the prompts."""
    torch, open_clip, model, _ = load_clip(settings)
    with torch.no_grad():
        text = model.encode_text(open_clip.get_tokenizer(settings.model)(texts))
        text = text / text.norm(dim=-1, keepdim=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, text=text.numpy(), scale=float(model.logit_scale.exp()))


def square_starts(width: int, side: int) -> list[int]:
    """Left edges of the left, centre and right square of a picture."""
    return [0, max(0, (width - side) // 2), max(0, width - side)]


# --------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------


@dataclass
class Piece:
    start: float  # seconds in the movie
    end: float
    regions: str  # the parts free of people: "LCR" = the whole picture
    motion: float  # median motion, picture widths per second
    people: float  # highest chance of a person in the chosen part
    shot: int  # index of the shot it comes from
    crop: Optional[tuple[int, int]] = None  # (x, width) in pixels, chosen by hand; wins over regions

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def cropped(self) -> bool:
        return self.crop is not None or self.regions != REGIONS


@dataclass
class Selection:
    pieces: list[Piece]
    shots: int
    rejected: dict[str, int] = field(default_factory=dict)  # reason -> number of shots


def find_cuts(delta: np.ndarray, fps: float, threshold: float,
              min_shot: float = 0.5) -> list[int]:
    """Frames where a new shot starts. A frame is a cut when it changes a lot
    from the previous one: more than `threshold`, or (for softer cuts) more
    than 3x what is usual around it."""
    if len(delta) < 2:
        return []
    window = max(3, int(fps / 2))
    padded = np.pad(delta, window, mode="edge")
    # Median of the neighbourhood, without the frame itself.
    from numpy.lib.stride_tricks import sliding_window_view

    windows = sliding_window_view(padded, 2 * window + 1)
    around = np.median(np.delete(windows, window, axis=1), axis=1)
    candidates = np.where((delta >= threshold)
                          | ((delta >= threshold * 0.45) & (delta >= 3 * around + 2)))[0]
    cuts: list[int] = []
    shortest = max(1, int(min_shot * fps))
    for frame in candidates:
        if frame == 0:
            continue
        if cuts and frame - cuts[-1] < shortest:
            if delta[frame] > delta[cuts[-1]]:
                cuts[-1] = int(frame)  # keep the strongest of close cuts
            continue
        cuts.append(int(frame))
    return cuts


def select(analysis: Analysis, settings: HarvestSettings) -> Selection:
    """Pick the usable pieces of the movie."""
    a = analysis
    fps, step = a.fps, a.step
    cuts = find_cuts(a.delta, fps, settings.cut_threshold)
    bounds = [0] + cuts + [a.frames]
    trim = int(math.ceil(settings.trim * fps))
    samples = len(a.motion)
    has_people = len(a.people) == samples and samples > 0
    detected = detected_regions(a, settings.detector_threshold)
    pieces: list[Piece] = []
    rejected: dict[str, int] = {}

    def reject(reason: str):
        rejected[reason] = rejected.get(reason, 0) + 1

    for shot, (first, end) in enumerate(zip(bounds[:-1], bounds[1:])):
        # Samples whose cell [s*step, (s+1)*step) lies inside the trimmed shot.
        # (Optical flow looks FLOW_GAP frames back, so stay that far from the cut.)
        lo = first + max(trim, FLOW_GAP)
        hi = end - trim
        s0 = -(-lo // step)
        s1 = min(hi // step, samples)
        if (s1 - s0) * step < settings.min_length * fps:
            reject("too short")
            continue
        runs: list[tuple[int, int, str]] = []
        reasons: dict[str, int] = {}
        run_start, run_regions = None, ""
        for s in range(s0, s1 + 1):
            ok, clean, why = True, REGIONS, ""
            if s < s1:
                cell = a.luma[s * step:(s + 1) * step]
                if cell.size and float(cell.min()) < settings.dark_threshold:
                    ok, why = False, "dark"
                elif has_people and float(a.bad[s].max()) >= settings.text_threshold:
                    ok, why = False, "text or black"
                elif has_people:
                    clean = "".join(r for r, p, seen in zip(REGIONS, a.people[s], detected[s])
                                    if p < settings.people_threshold and not seen)
                    if not clean:
                        ok, why = False, "people"
            else:
                ok = False  # end of the shot closes the last run
            if why:
                reasons[why] = reasons.get(why, 0) + 1
            if ok and run_start is not None:
                shared = "".join(r for r in run_regions if r in clean)
                long_enough = (s - run_start) * step >= settings.min_length * fps
                if shared == run_regions or (shared and not long_enough):
                    run_regions = shared
                    continue
                runs.append((run_start, s, run_regions))  # the free part changes here
                run_start, run_regions = s, clean
                continue
            if run_start is not None:
                runs.append((run_start, s, run_regions))
                run_start = None
            if ok:
                run_start, run_regions = s, clean
        kept = 0
        for start, stop, regions in runs:
            if (stop - start) * step < settings.min_length * fps:
                continue
            if len(a.regions) == samples:
                # Only parts that move themselves count: people walking on the
                # left don't make a still right side worth using.
                moving = np.median(a.regions[start:stop], axis=0)
                regions = "".join(r for r in regions
                                  if moving[REGIONS.index(r)] >= settings.min_motion)
                if not regions:
                    reasons["still"] = reasons.get("still", 0) + stop - start
                    continue
                regions = contiguous(regions, a.people[start:stop] if has_people else None,
                                     moving)
                motion = float(min(moving[REGIONS.index(r)] for r in regions))
            else:
                motion = float(np.median(a.motion[start:stop]))
                if motion < settings.min_motion:
                    reasons["still"] = reasons.get("still", 0) + stop - start
                    continue
                regions = contiguous(regions, a.people[start:stop] if has_people else None)
            if has_people:
                columns = [REGIONS.index(r) for r in regions]
                people = float(a.people[start:stop][:, columns].max())
            else:
                people = 0.0
            for piece_start, piece_stop in split_evenly(start, stop, step, fps,
                                                        settings.max_length):
                pieces.append(Piece(start=piece_start * step / fps,
                                    end=piece_stop * step / fps, regions=regions,
                                    motion=motion, people=people, shot=shot))
                kept += 1
        if not kept:
            reject(max(reasons, key=reasons.get) if reasons else "too short")
    return Selection(pieces=pieces, shots=len(bounds) - 1, rejected=rejected)


def contiguous(regions: str, people: Optional[np.ndarray],
               moving: Optional[np.ndarray] = None) -> str:
    """Left and right without the centre can't be one crop: keep the side with
    fewer people (or, without people scores, the one that moves most)."""
    if regions != "LR":
        return regions
    if people is None or not len(people):
        if moving is not None:
            return "L" if moving[0] >= moving[2] else "R"
        return "L"
    return "L" if float(people[:, 0].mean()) <= float(people[:, 2].mean()) else "R"


def split_evenly(start: int, stop: int, step: int, fps: float,
                 max_length: float) -> list[tuple[int, int]]:
    """Split a run of samples into equal parts no longer than max_length seconds."""
    count = max(1, math.ceil((stop - start) * step / fps / max_length))
    edges = [start + round(i * (stop - start) / count) for i in range(count + 1)]
    return list(zip(edges[:-1], edges[1:]))


def narrowest_width(width: int, height: int, aspect: float) -> int:
    """The narrowest crop (an even number of pixels) that still fills a video
    of `aspect` (width / height, e.g. 576/1024) without upscaling the sides."""
    return min(width, int(math.ceil(height * aspect / 2)) * 2)


def free_crop(left: float, right: float, width: int, height: int,
              aspect: float) -> Optional[tuple[int, int]]:
    """A crop chosen by hand as fractions of the width -> (x, width) in pixels,
    at least the narrowest width, kept inside the picture. None = all of it."""
    left, right = sorted((min(max(float(left), 0.0), 1.0), min(max(float(right), 0.0), 1.0)))
    smallest = narrowest_width(width, height, aspect)
    size = max(int(round((right - left) * width)), smallest)
    size -= size % 2  # yuv420p needs even sizes
    size = max(size, smallest)
    if size >= width - 1:
        return None
    centre = (left + right) / 2 * width
    x = int(round(min(max(centre - size / 2, 0), width - size)))
    return x - x % 2, size


def crop_box(regions: str, width: int, height: int) -> Optional[tuple[int, int]]:
    """(x, width) of the part of the picture to keep, or None for all of it."""
    if regions == REGIONS or width <= height:
        return None
    starts = square_starts(width, height)
    chosen = [REGIONS.index(r) for r in regions]
    left = starts[min(chosen)]
    right = starts[max(chosen)] + height
    return left, right - left


# --------------------------------------------------------------------------
# Export and review
# --------------------------------------------------------------------------


@dataclass
class Exported:
    path: Path
    piece: Piece


NUMBERED = re.compile(r"^(?P<name>.*?)\s*\((?P<number>\d+)\)$")


def same_name(a: str, b: str) -> bool:
    """Whether two clip names mean the same movie, ignoring case, spaces,
    punctuation and underscores ('_Kimi no Na wa.' = 'Kimi no Na wa')."""
    def simple(text: str) -> str:
        return re.sub(r"[\W_]+", "", text.casefold())

    return bool(simple(a)) and simple(a) == simple(b)


def next_number(folders: list[Path], name: str) -> int:
    """The number after the highest '<name> (n)' clip in the folders (also
    counting renamed ones like '_<name> (n)')."""
    highest = 0
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            match = NUMBERED.match(path.stem)
            if match and same_name(match["name"], name):
                highest = max(highest, int(match["number"]))
    return highest + 1


def export(movie: Path, analysis: Analysis, pieces: list[Piece], folder: Path, name: str,
           settings: HarvestSettings,
           progress: Optional[Callable[[int, int, Path], None]] = None,
           review: bool = True) -> list[Exported]:
    """Cut the pieces into folder/_review (or, with review=False, straight into
    folder) as '<name> (<n>).mp4'."""
    target = folder / REVIEW_FOLDER if review else folder
    target.mkdir(parents=True, exist_ok=True)
    number = next_number([folder, folder / REVIEW_FOLDER], name)
    done: list[Exported] = []
    for index, piece in enumerate(pieces):
        path = target / f"{name} ({number}).mp4"
        number += 1
        filters = []
        box = piece.crop or crop_box(piece.regions, analysis.width, analysis.height)
        if box:
            filters.append(f"crop={box[1]}:{analysis.height}:{box[0]}:0")
        filters.append("format=yuv420p")
        command = [ffmpeg(), "-v", "error", "-y", "-ss", f"{piece.start:.3f}", "-i", str(movie),
                   "-t", f"{piece.duration:.3f}", "-map", "0:v:0", "-an", "-sn", "-dn",
                   "-map_chapters", "-1", "-map_metadata", "-1",
                   "-vf", ",".join(filters), "-c:v", "libx264", "-preset", "fast",
                   "-crf", str(settings.crf), "-movflags", "+faststart", str(path)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        if result.returncode != 0:
            path.unlink(missing_ok=True)
            raise ValueError(f"ffmpeg failed on {path.name}: {result.stderr.strip()[-500:]}")
        done.append(Exported(path, piece))
        if progress:
            progress(index + 1, len(pieces), path)
    if review:
        write_review(target, movie, done)
    return done


def write_review(review: Path, movie: Path, exported: list[Exported]) -> Path:
    """review.json (what each clip is) and review.html (all clips, playing)."""
    listing_path = review / "review.json"
    listing = []
    if listing_path.is_file():
        try:
            listing = json.loads(listing_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            listing = []
    names = {e.path.name for e in exported}
    listing = [item for item in listing if item.get("file") not in names]
    listing += [{"file": e.path.name, "movie": str(movie), **asdict(e.piece)} for e in exported]
    listing = [item for item in listing if (review / item["file"]).is_file()]
    listing_path.write_text(json.dumps(listing, indent=1), encoding="utf-8")

    cards = []
    for item in listing:
        label = (f"{format_time(item['start'])} · {item['end'] - item['start']:.1f}s"
                 f" · motion {item['motion'] * 100:.1f}"
                 + ("" if item["regions"] == REGIONS else f" · cropped {item['regions']}"))
        cards.append(
            f'<figure><video src="{html.escape(item["file"])}" muted loop playsinline '
            f'preload="none"></video><figcaption><b>{html.escape(Path(item["file"]).stem)}'
            f"</b><br>{html.escape(label)}</figcaption></figure>")
    page = REVIEW_HTML.replace("{{count}}", str(len(listing))).replace(
        "{{cards}}", "\n".join(cards))
    path = review / "review.html"
    path.write_text(page, encoding="utf-8")
    return path


REVIEW_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>Harvested clips ({{count}})</title>
<style>
body{margin:0;padding:16px;background:#111;color:#ddd;font:13px system-ui,sans-serif}
h1{font-size:16px;margin:0 0 4px}p{margin:0 0 16px;color:#999}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
figure{margin:0;background:#1c1c1c;border-radius:6px;overflow:hidden}
video{width:100%;aspect-ratio:16/9;object-fit:contain;background:#000;display:block}
figcaption{padding:6px 8px;line-height:1.4}
</style></head><body>
<h1>{{count}} harvested clips</h1>
<p>Delete the files you don't want from this folder, then run
<code>python -m qtg harvest --accept &lt;folder&gt;</code> to move the rest into the clip folder.</p>
<main>
{{cards}}
</main>
<script>
const seen = new IntersectionObserver(entries => entries.forEach(e => {
  if (e.isIntersecting) { e.target.preload = "auto"; e.target.play().catch(() => {}); }
  else e.target.pause();
}), {rootMargin: "200px"});
document.querySelectorAll("video").forEach(v => seen.observe(v));
</script></body></html>
"""


def format_time(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours}:{minutes:02d}:{rest:04.1f}" if hours else f"{minutes}:{rest:04.1f}"


def pending_from(review: Path, movie: Path) -> list[Path]:
    """Clips of this movie still waiting in the review folder."""
    try:
        listing = json.loads((review / "review.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    paths = [review / item["file"] for item in listing
             if Path(item.get("movie", "")).resolve() == movie.resolve()]
    return [p for p in paths if p.is_file()]


def accept(folder: Path) -> tuple[list[Path], list[str]]:
    """Move the clips left in folder/_review into folder. Returns the moved
    files and a list of problems (e.g. a file still open in a player)."""
    review = folder / REVIEW_FOLDER
    if not review.is_dir():
        raise FileNotFoundError(f"Nothing to accept: {review} doesn't exist")
    moved, problems = [], []
    for path in sorted(review.iterdir()):
        if path.suffix.lower() != ".mp4":
            continue
        target = folder / path.name
        if target.exists():
            match = NUMBERED.match(path.stem)
            name = match["name"] if match else path.stem
            target = folder / f"{name} ({next_number([folder, review], name)}).mp4"
        try:
            shutil.move(str(path), str(target))
            moved.append(target)
        except OSError as error:
            problems.append(f"{path.name}: {error}")
    if not problems:
        shutil.rmtree(review, ignore_errors=True)
    return moved, problems
