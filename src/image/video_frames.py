"""视频出帧预留接口。

没有注册视频生成 provider 时，`request_video_frames` 返回 None。
已有 GIF / 动图可以用 `extract_frames` 抽帧；本地装了 ffmpeg 时也可抽视频文件。
"""
from __future__ import annotations

import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional

from PIL import Image

VideoProvider = Callable[..., Optional[List[Image.Image]]]

_providers: List[VideoProvider] = []


class VideoExtractError(RuntimeError):
    """媒体文件无法抽帧。"""


def register_video_provider(provider: VideoProvider) -> VideoProvider:
    """登记视频生成函数。签名：(*, anim, n_frames, prompt, **kwargs) -> frames | None。"""
    _providers.append(provider)
    return provider


def unregister_video_provider(provider: VideoProvider) -> None:
    if provider in _providers:
        _providers.remove(provider)


def video_provider_available() -> bool:
    return bool(_providers)


def request_video_frames(
    *,
    anim: str,
    n_frames: int,
    prompt: str = "",
    **kwargs: Any,
) -> Optional[List[Image.Image]]:
    """向已注册的视频 provider 要一串帧。无人注册时返回 None，不抛错。"""
    for provider in reversed(_providers):
        frames = provider(anim=anim, n_frames=n_frames, prompt=prompt, **kwargs)
        if frames:
            return list(frames)[:n_frames]
    return None


def extract_frames(media_path: str, n_frames: int) -> List[Image.Image]:
    """从 GIF 或视频里均匀抽 n 帧。GIF 用 PIL；视频优先 ffmpeg。"""
    if n_frames <= 0:
        return []
    try:
        image = Image.open(media_path)
    except OSError as exc:
        raise VideoExtractError(str(exc)) from exc
    frame_count = getattr(image, "n_frames", 1) or 1
    if frame_count > 1:
        picked = []
        for index in range(n_frames):
            cursor = min(frame_count - 1, int(round(index * (frame_count - 1) / max(1, n_frames - 1))))
            image.seek(cursor)
            picked.append(image.convert("RGBA").copy())
        return picked
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise VideoExtractError("没有可用的动图帧，也没有 ffmpeg")
    return _extract_with_ffmpeg(ffmpeg, media_path, n_frames)


def _extract_with_ffmpeg(ffmpeg: str, media_path: str, n_frames: int) -> List[Image.Image]:
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        pattern = os.path.join(tmp, "frame_%03d.png")
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", media_path, "-frames:v", str(n_frames), pattern],
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise VideoExtractError(proc.stderr.decode("utf-8", errors="replace")[:400])
        frames = []
        for name in sorted(os.listdir(tmp)):
            if name.endswith(".png"):
                frames.append(Image.open(os.path.join(tmp, name)).convert("RGBA").copy())
        if not frames:
            raise VideoExtractError("ffmpeg 没有导出帧")
        return frames[:n_frames]


def video_status() -> Dict[str, Any]:
    """给动画元数据用的能力快照，不触发网络。"""
    return {
        "provider_registered": video_provider_available(),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "entrypoints": ["request_video_frames", "extract_frames", "register_video_provider"],
    }
