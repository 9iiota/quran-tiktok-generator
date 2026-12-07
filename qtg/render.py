"""Composing and encoding the final video with MoviePy 1.x + ImageMagick."""

from __future__ import annotations

import glob
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import loudness
from .background import ClipProbe, ClipUse, Plan
from .config import Account, TextStyle
from .timeline import Timeline


def configure_imagemagick(setting: str) -> str:
    """Point MoviePy at ImageMagick. Must run before MoviePy is imported."""
    path = setting
    if not setting or setting.lower() == "auto":
        path = os.environ.get("IMAGEMAGICK_BINARY") or shutil.which("magick")
        if not path:
            for pattern in (r"C:\Program Files\ImageMagick*\magick.exe",
                            r"C:\Program Files (x86)\ImageMagick*\magick.exe"):
                found = sorted(glob.glob(pattern))
                if found:
                    path = found[-1]
                    break
    if not path or not Path(path).exists() and not shutil.which(path):
        raise FileNotFoundError(
            "ImageMagick was not found. Install it from https://imagemagick.org "
            "or set 'imagemagick:' in settings.yaml to the full path of magick.exe."
        )
    os.environ["IMAGEMAGICK_BINARY"] = str(path)
    _patch_pillow()
    return str(path)


def _patch_pillow() -> None:
    """MoviePy 1.0.3 uses Image.ANTIALIAS, removed in Pillow 10 (only hit
    when OpenCV, the faster resizer, isn't installed)."""
    from PIL import Image

    if not hasattr(Image, "ANTIALIAS"):
        Image.ANTIALIAS = Image.LANCZOS


@dataclass
class RenderJob:
    account: Account
    timeline: Timeline
    plan: Plan
    audio_path: Path
    chapter: int
    reciter: Optional[str]
    root: Path
    output: Path
    preview: bool = False
    logger: object = "bar"  # MoviePy/proglog logger: "bar", None, or a ProgressBarLogger


def _cover(clip, size: tuple[int, int], x: float, y: float):
    """Scale and crop a clip so it fills `size`, keeping its aspect ratio."""
    width, height = size
    scale = max(width / clip.w, height / clip.h)
    crop_w, crop_h = width / scale, height / scale
    x1 = (clip.w - crop_w) * min(max(x, 0.0), 1.0)
    y1 = (clip.h - crop_h) * min(max(y, 0.0), 1.0)
    clip = clip.crop(x1=x1, y1=y1, width=crop_w, height=crop_h)
    if (clip.w, clip.h) != (width, height):
        clip = clip.resize(newsize=(width, height))
    return clip


def _background(job: RenderJob, sources: list):
    from moviepy.editor import ImageClip, VideoFileClip, concatenate_videoclips, vfx

    size = job.account.video.size
    speed = job.plan.speed
    pieces = []

    def load(use: ClipUse, duration: float):
        path = Path(use.clip)
        path = path if path.is_absolute() else job.root / path
        source = VideoFileClip(str(path), audio=False)
        sources.append(source)
        if use.still:
            frame_time = min(use.start, max(source.duration - 0.1, 0))
            clip = _cover(source, size, use.x, use.y)
            frame = clip.fx(vfx.mirror_x) if use.mirror else clip
            return ImageClip(frame.get_frame(frame_time)).set_duration(duration)

        end = min(use.start + duration * speed, source.duration - 0.05)
        clip = source.subclip(use.start, end)
        if speed != 1:
            clip = clip.fx(vfx.speedx, speed)
        if use.mirror:
            clip = clip.fx(vfx.mirror_x)
        clip = _cover(clip, size, use.x, use.y)
        return clip.set_duration(min(duration, clip.duration))

    targets = [job.timeline.duration] if len(job.plan.segments) == 1 else [
        s.duration for s in job.timeline.segments
    ]
    for uses, target in zip(job.plan.segments, targets):
        # Make the last piece absorb rounding (or a changed offset) so every
        # line's footage lasts exactly as long as the line.
        before = sum(u.duration for u in uses[:-1])
        for index, use in enumerate(uses):
            duration = use.duration if index < len(uses) - 1 else max(target - before, 0.04)
            pieces.append(load(use, duration))

    background = concatenate_videoclips(pieces, method="chain")
    return background.set_duration(job.timeline.duration)


def _text_clip(text: str, style: TextStyle, color: str, video_width: int,
               start: float, duration: float, fade: float):
    from moviepy.editor import TextClip

    clip = TextClip(
        txt=text,
        font=Path(style.font).as_posix(),  # ImageMagick drops backslashes in font paths
        fontsize=style.size,
        color=style.color or color,
        bg_color="transparent",
        method="caption",
        size=(int(video_width * style.width), None),
    )
    fade = min(fade, duration / 2)
    clip = clip.set_start(start).set_duration(duration).set_position(("center", style.y), relative=True)
    if fade > 0:
        clip = clip.crossfadein(fade).crossfadeout(fade)
    return clip


def _texts(job: RenderJob) -> list:
    account = job.account
    text = account.text
    color = account.theme.text_color
    width = account.video.size[0]
    requests = []  # (text, style, start, duration)

    for index, segment in enumerate(job.timeline.segments):
        line = segment.line
        start, duration = segment.start, segment.text_duration
        if duration <= 0:
            continue
        if text.arabic.enabled and line.arabic:
            requests.append((line.arabic, text.arabic, start, duration))
        translation = line.translations.get(account.language, "")
        if text.translation.enabled and translation:
            requests.append((translation, text.translation, start, duration))
        if text.verse_number.enabled and line.starts_verse:
            label = text.verse_number_format.format(chapter=job.chapter, verse=line.verse)
            requests.append((label, text.verse_number, start, duration))
        if index == 0 and text.reciter.enabled and job.reciter:
            requests.append((job.reciter, text.reciter, start, duration))

    # Every text clip is an ImageMagick call, so render them in parallel.
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as pool:
        futures = [
            pool.submit(_text_clip, t, style, color, width, start, duration, text.fade)
            for t, style, start, duration in requests
        ]
        return [f.result() for f in futures]


@dataclass
class SampleLine:
    arabic: str
    translation: str
    verse_label: str
    reciter: str


def preview_frame(account: Account, sample: SampleLine, output: Path,
                  background: Optional[Path] = None, at: float = 1.0) -> Path:
    """One frame of a video with these text settings, as a PNG: to check that the
    texts fit and where they sit without making a whole video."""
    from moviepy.editor import ColorClip, CompositeVideoClip, VideoFileClip

    size = account.video.size
    text = account.text
    color = account.theme.text_color
    sources: list = []
    try:
        layers = []
        if background is not None:
            clip = VideoFileClip(str(background), audio=False)
            sources.append(clip)
            layers.append(_cover(clip.subclip(min(at, max(clip.duration - 0.1, 0))), size, 0.5, 0.5)
                          .set_start(0).set_duration(1))
        else:
            layers.append(ColorClip(size=size, color=(40, 44, 52), duration=1))
        shadow = ColorClip(size=size, color=account.theme.shadow_color, duration=1)
        layers.append(shadow.set_opacity(account.theme.shadow_opacity))
        for value, style in ((sample.arabic, text.arabic), (sample.translation, text.translation),
                             (sample.verse_label, text.verse_number), (sample.reciter, text.reciter)):
            if style.enabled and value:
                layers.append(_text_clip(value, style, color, size[0], 0, 1, 0))
        output.parent.mkdir(parents=True, exist_ok=True)
        CompositeVideoClip(layers, size=size).set_duration(1).save_frame(str(output), t=0.5)
    finally:
        for source in sources:
            try:
                source.close()
            except Exception:  # noqa: BLE001
                pass
    return output


def _audio(job: RenderJob, folder: Path, sources: list):
    """The part of the recitation this video uses, at the account's loudness."""
    from moviepy.editor import AudioFileClip

    start, end = job.timeline.audio_start, job.timeline.audio_end
    path, target = job.audio_path, job.account.video.loudness
    if target is not None:
        path = folder / "audio.wav"
        loudness.normalize(job.audio_path, path, target, start, end)
        start, end = 0, end - start
    audio = AudioFileClip(str(path))
    sources.append(audio)
    return audio.subclip(start, min(end, audio.duration))


def render(job: RenderJob, probe: ClipProbe) -> Path:
    # Holds the normalized audio while rendering; removed even when it fails or is cancelled.
    with tempfile.TemporaryDirectory(prefix="qtg-", ignore_cleanup_errors=True) as folder:
        return _render(job, probe, Path(folder))


def _render(job: RenderJob, probe: ClipProbe, folder: Path) -> Path:
    from moviepy.editor import ColorClip, CompositeVideoClip

    account = job.account
    size = account.video.size
    duration = job.timeline.duration
    sources: list = []

    try:
        background = _background(job, sources)
        shadow = ColorClip(size=size, color=account.theme.shadow_color, duration=duration)
        shadow = shadow.set_opacity(account.theme.shadow_opacity)
        texts = _texts(job)

        audio = _audio(job, folder, sources)

        final = (
            CompositeVideoClip([background, shadow, *texts], size=size)
            .set_duration(duration)
            .set_audio(audio)
        )

        fps = account.video.fps
        if not fps:
            first = Path(job.plan.segments[0][0].clip)
            first = first if first.is_absolute() else job.root / first
            fps = probe(first).fps if not job.plan.segments[0][0].still else 30
        fps = min(fps, 60)

        job.output.parent.mkdir(parents=True, exist_ok=True)
        final.write_videofile(
            str(job.output),
            fps=fps,
            codec="libx264",
            audio_codec="aac",
            audio_bitrate=account.video.audio_bitrate,
            preset="ultrafast" if job.preview else account.video.encoder_preset,
            threads=os.cpu_count(),
            ffmpeg_params=["-pix_fmt", "yuv420p"],
            temp_audiofile=str(job.output.with_name(job.output.stem + ".temp-audio.m4a")),
            logger=job.logger,
        )
    finally:
        for source in sources:
            try:
                source.close()
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass
    return job.output
