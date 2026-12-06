"""GameForge - 角色序列帧（walk/run cycle）生成与切帧。

策略（对齐「sheet + SpriteFrames + 状态机」路线）：
1. auto：AI 横向 strip → 已有部件图拼合 → 体素模板 → 静态图 squash
2. 切帧：等宽横条 → PNG 帧序列，模板/拼合直接出帧
3. 同一份 player_anim.json，Godot 侧不改
开关：GAMEFORGE_PLAYER_ANIM_SOURCE=ai|template|composite|video|auto

产物目录：
    <project>/assets/gen/player/
        idle_0.png ...
        run_0.png ...
    <project>/assets/gen/player_anim.json   # 帧元数据，供 .tscn / 调试读取
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

import structlog

logger = structlog.get_logger()

# ── 美术模型设定（prompt 模板）────────────────────────────────
# 注意：全局 Dead Cells 伪像素风由 src/image/style.apply_art_style 自动追加，
# 这里只写「角色动作」约束，避免风格词重复。

ANIM_PROMPTS: Dict[str, Dict[str, Any]] = {
    "idle": {
        "frames": 2,
        "fps": 4,
        "prompt": (
            "2 to 4 keyframes idle animation sprite sheet, horizontal strip, "
            "same character standing still with subtle breathing, "
            "3/4 side view full body, equal frame size, "
            "identical proportions clothing and colors, "
            "character centered in each frame, isolated on solid pure black background, "
            "no text, no UI, no motion blur"
        ),
        "size": [1024, 256],  # 2 帧 × 512
    },
    "run": {
        "frames": 4,
        "fps": 10,
        "prompt": (
            "3 to 4 keyframes run cycle sprite sheet, horizontal strip, "
            "same character running 3/4 side view, full body, "
            "contact / down / pass / up poses, equal frame size, "
            "identical proportions clothing and colors, "
            "character centered in each frame, isolated on solid pure black background, "
            "no text, no UI, no motion blur"
        ),
        "size": [1024, 256],  # 4 帧 × 256 — 若 API 只回方形，切帧逻辑会自适应
    },
    "jump": {
        "frames": 2,
        "fps": 6,
        "prompt": (
            "2 to 4 keyframes jump animation sprite sheet, horizontal strip, "
            "same character 3/4 side view full body, "
            "frame1 crouch prepare, frame2 airborne leap, "
            "identical proportions clothing and colors, "
            "equal frame size, isolated on solid pure black background, no text"
        ),
        "size": [1024, 256],
    },
}

# 期望单帧边长（切帧与缩放目标）
FRAME_EDGE = 128
DEFAULT_ANIM_META = "assets/gen/player_anim.json"


def _project_gen_dir(project_path: str) -> str:
    return os.path.join(project_path, "assets", "gen")


def _player_anim_dir(project_path: str) -> str:
    return os.path.join(_project_gen_dir(project_path), "player")


def _remove_bg_like_asset_forge(img: Any) -> Any:
    try:
        from src.engine.godot.asset_forge import _remove_background

        return _remove_background(img)
    except Exception:  # noqa: BLE001
        return img


def _slice_horizontal_strip(img: Any, n_frames: int) -> List[Any]:
    """把横向 strip 按等宽切成 n 帧；宽度不能整除时用 round 分割。"""
    from PIL import Image

    if n_frames <= 1:
        return [img]
    w, h = img.size
    frames: List[Any] = []
    for i in range(n_frames):
        x0 = int(round(w * i / n_frames))
        x1 = int(round(w * (i + 1) / n_frames))
        if x1 <= x0:
            x1 = min(w, x0 + 1)
        frames.append(img.crop((x0, 0, x1, h)))
    return frames


def _normalize_frame(img: Any, edge: int = FRAME_EDGE) -> Any:
    from PIL import Image

    img = img.convert("RGBA")
    # 去透明边后再缩放到正方形画布中心，避免帧间重心乱跳
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    w, h = img.size
    scale = edge / max(w, h, 1)
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    img = img.resize((nw, nh), Image.NEAREST)
    canvas = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    canvas.paste(img, ((edge - nw) // 2, (edge - nh) // 2), img)
    return canvas


def _procedural_cycle(base_png: str, n_frames: int, kind: str) -> List[Any]:
    """从静态图造 squash/bob 帧序列（AI strip 失败时的确定性兜底）。"""
    from PIL import Image

    base = Image.open(base_png).convert("RGBA")
    frames: List[Any] = []
    for i in range(n_frames):
        t = i / max(1, n_frames)
        # run: 垂直 bob + 轻微横向 lean；idle: 只 bob；jump: squash→stretch
        if kind == "run":
            bob = int(round(4 * abs((t * 2 - 1))))
            sx = 1.0 + 0.04 * (0.5 - abs(t - 0.5))
            sy = 1.0 - 0.06 * abs(t - 0.5)
        elif kind == "jump":
            if i == 0:
                sx, sy, bob = 1.08, 0.88, 2
            else:
                sx, sy, bob = 0.94, 1.1, -4
        else:  # idle
            bob = int(round(2 * (i % 2)))
            sx = sy = 1.0
        w, h = base.size
        nw, nh = max(1, int(w * sx)), max(1, int(h * sy))
        img = base.resize((nw, nh), Image.NEAREST)
        canvas = Image.new("RGBA", (max(w, nw), max(h, nh) + 8), (0, 0, 0, 0))
        ox = (canvas.width - nw) // 2
        oy = (canvas.height - nh) // 2 + bob
        canvas.paste(img, (ox, oy), img)
        frames.append(canvas)
    return frames


def _write_frames(frames: List[Any], anim_dir: str, anim: str) -> List[str]:
    os.makedirs(anim_dir, exist_ok=True)
    paths: List[str] = []
    for i, fr in enumerate(frames):
        path = os.path.join(anim_dir, f"{anim}_{i}.png")
        fr.save(path)
        paths.append(path)
    return paths


_ANIM_SOURCES = {"ai", "template", "composite", "video", "auto"}
_SOURCE_RANK = {
    "existing": 0,
    "procedural": 1,
    "template": 2,
    "composite": 3,
    "video": 4,
    "ai_strip": 5,
}
_PART_FILES = ("part_head", "part_torso", "part_weapon")


def resolve_anim_source(explicit: Optional[str] = None) -> str:
    """GAMEFORGE_PLAYER_ANIM_SOURCE：ai | template | composite | video | auto。"""
    raw = explicit if explicit is not None else os.getenv("GAMEFORGE_PLAYER_ANIM_SOURCE", "auto")
    mode = (raw or "auto").strip().lower()
    return mode if mode in _ANIM_SOURCES else "auto"


def _source_chain(mode: str, prefer_ai: bool) -> List[str]:
    if mode == "ai":
        chain = ["ai", "procedural"]
    elif mode == "template":
        chain = ["template", "procedural"]
    elif mode == "composite":
        chain = ["composite", "template", "procedural"]
    elif mode == "video":
        chain = ["video", "template", "procedural"]
    else:
        chain = ["composite", "template", "procedural"]
        if prefer_ai:
            chain.insert(0, "ai")
    if not prefer_ai:
        chain = [step for step in chain if step != "ai"]
    return chain


def _generate_ai_strip(
    project_path: str,
    anim: str,
    timeout: float = 75.0,
) -> Optional[str]:
    """用 AI 生成一条横向 strip，返回落盘 png 路径；失败或超时 None。"""
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    def _call() -> Optional[str]:
        spec = ANIM_PROMPTS[anim]
        from src.image.ai_image_client import AIImageClient

        out_dir = _player_anim_dir(project_path)
        os.makedirs(out_dir, exist_ok=True)
        client = AIImageClient(
            output_dir=out_dir,
            prefer_provider=os.getenv("IMAGE_PREFER_PROVIDER", "step"),
        )
        prompt = (
            f"{spec['prompt']}, "
            f"2D platformer character, side-scrolling pose, "
            f"pixel art game asset for Godot"
        )
        result = client.generate_image(
            prompt=prompt, size=list(spec["size"]), slot="sprite_sheet"
        )
        src = result.get("image_path") or result.get("png_path") or result.get("filepath")
        if not result.get("success") or not src or not os.path.isfile(src):
            logger.warning("character_anim.ai_failed", anim=anim, result=str(result)[:160])
            return None
        return src

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_call)
        try:
            return future.result(timeout=timeout)
        except FutureTimeout:
            logger.warning("character_anim.ai_timeout", anim=anim, timeout=timeout)
            return None


def _usable(frames: List[Any]) -> List[Any]:
    normalized = [_normalize_frame(frame, FRAME_EDGE) for frame in frames]
    if not normalized or all(frame.getbbox() is None for frame in normalized):
        return []
    return normalized


def _template_frames(anim: str, n_frames: int) -> List[Any]:
    from src.image.procedural.p2p_sprite import render_pose_frames

    return _usable(render_pose_frames("humanoid", anim, n_frames, pixel_size=4, quantize=False))


def _load_part_images(project_path: str) -> Dict[str, Any]:
    from PIL import Image

    gen = _project_gen_dir(project_path)
    loaded: Dict[str, Any] = {}
    for name in _PART_FILES:
        path = os.path.join(gen, f"{name}.png")
        if os.path.isfile(path):
            loaded[name] = Image.open(path).convert("RGBA")
    return loaded


def _composite_frames(project_path: str, anim: str, n_frames: int) -> List[Any]:
    from src.image.procedural.character_template import pose_sequence
    from src.image.procedural.part_compositor import composite_pose

    parts = _load_part_images(project_path)
    if "part_head" not in parts or "part_torso" not in parts:
        return []
    poses = pose_sequence("humanoid", anim, n_frames)
    if len(poses) != n_frames:
        return []
    rendered = []
    for pose in poses:
        frame = composite_pose(pose, parts, edge=FRAME_EDGE)
        if frame is None:
            return []
        rendered.append(frame)
    return _usable(rendered)


def _video_frames(anim: str, n_frames: int) -> List[Any]:
    from src.image.video_frames import request_video_frames, video_provider_available

    media = os.getenv("GAMEFORGE_PLAYER_VIDEO", "").strip()
    if media and os.path.isfile(media):
        try:
            from src.image.video_frames import extract_frames

            return _usable(extract_frames(media, n_frames))
        except Exception as exc:  # noqa: BLE001
            logger.warning("character_anim.video_extract_failed", anim=anim, error=str(exc))
    if not video_provider_available():
        return []
    frames = request_video_frames(
        anim=anim,
        n_frames=n_frames,
        prompt=ANIM_PROMPTS[anim]["prompt"],
    )
    return _usable(frames or [])


def _frames_from_step(
    step: str,
    project_path: str,
    anim: str,
    n_frames: int,
    base_player_png: Optional[str],
    ai_timeout: float,
) -> List[Any]:
    if step == "ai":
        strip_path = _generate_ai_strip(project_path, anim, timeout=ai_timeout)
        if not strip_path:
            return []
        try:
            from PIL import Image

            strip = Image.open(strip_path).convert("RGBA")
            strip = _remove_bg_like_asset_forge(strip)
            frames = _usable(_slice_horizontal_strip(strip, n_frames))
        except Exception as exc:  # noqa: BLE001
            logger.warning("character_anim.slice_failed", anim=anim, error=str(exc))
            frames = []
        try:
            base_name = os.path.basename(strip_path)
            if not (base_name.startswith(f"{anim}_") and base_name[len(anim) + 1:-4].isdigit()):
                os.remove(strip_path)
        except OSError:
            pass
        return frames
    if step == "template":
        try:
            return _template_frames(anim, n_frames)
        except Exception as exc:  # noqa: BLE001
            logger.warning("character_anim.template_failed", anim=anim, error=str(exc))
            return []
    if step == "composite":
        try:
            return _composite_frames(project_path, anim, n_frames)
        except Exception as exc:  # noqa: BLE001
            logger.warning("character_anim.composite_failed", anim=anim, error=str(exc))
            return []
    if step == "video":
        return _video_frames(anim, n_frames)
    if not base_player_png:
        return []
    return _usable(_procedural_cycle(base_player_png, n_frames, anim))


_STEP_LABEL = {
    "ai": "ai_strip",
    "template": "template",
    "composite": "composite",
    "video": "video",
    "procedural": "procedural",
}


def build_player_animations(
    project_path: str,
    *,
    base_player_png: Optional[str] = None,
    enabled: Optional[bool] = None,
    prefer_ai: Optional[bool] = None,
    anim_source: Optional[str] = None,
    ai_timeout: float = 75.0,
    force: bool = False,
) -> Dict[str, Any]:
    """生成/整理玩家 idle/run/jump 帧，写入 assets/gen/player/。

    anim_source 对应 GAMEFORGE_PLAYER_ANIM_SOURCE：
    ai（条带，失败则程序化）、template、composite（失败则模板再程序化）、
    video（无 provider 则模板再程序化）、auto（AI 优先，再部件、模板、程序化）。

    返回::
        {
          "ok": True,
          "source": "ai_strip" | "template" | "composite" | "video" | "procedural" | "existing",
          "anims": {
            "idle": {"fps": 4, "loop": True, "frames": ["res://...", ...]},
            "run": {...},
            "jump": {...},
          },
          "meta_path": "assets/gen/player_anim.json",
        }
    """
    if enabled is None:
        enabled = os.getenv("GAMEFORGE_PLAYER_ANIM", "1").strip().lower() not in {"0", "false", "no"}
    if not enabled:
        return {"ok": False, "source": "disabled", "anims": {}}

    anim_dir = _player_anim_dir(project_path)
    meta_path = os.path.join(_project_gen_dir(project_path), "player_anim.json")
    if not force and os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("anims"):
                logger.info("character_anim.cache_hit", keys=list(cached["anims"].keys()))
                return cached
        except Exception:  # noqa: BLE001
            pass

    if base_player_png is None:
        for cand in (
            os.path.join(_project_gen_dir(project_path), "player.png"),
            os.path.join(anim_dir, "base.png"),
        ):
            if os.path.isfile(cand):
                base_player_png = cand
                break

    # 无任何底图时画一个简易像素小人，保证程序化 cycle 有输入
    if base_player_png is None:
        try:
            from PIL import Image, ImageDraw

            os.makedirs(anim_dir, exist_ok=True)
            base_player_png = os.path.join(anim_dir, "base.png")
            img = Image.new("RGBA", (FRAME_EDGE, FRAME_EDGE), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rectangle([40, 40, 88, 100], fill=(120, 220, 255, 255))
            d.ellipse([44, 16, 84, 56], fill=(255, 220, 160, 255))
            d.rectangle([48, 100, 60, 120], fill=(80, 140, 200, 255))
            d.rectangle([68, 100, 80, 120], fill=(80, 140, 200, 255))
            img.save(base_player_png)
            logger.info("character_anim.placeholder_base", path=base_player_png)
        except Exception as e:  # noqa: BLE001
            logger.warning("character_anim.placeholder_failed", error=str(e))
            base_player_png = None

    if prefer_ai is None:
        prefer_ai = os.getenv("GAMEFORGE_PLAYER_ANIM_AI", "1").strip().lower() not in {"0", "false", "no"}
    source_mode = resolve_anim_source(anim_source)
    chain = _source_chain(source_mode, prefer_ai)

    anims_meta: Dict[str, Any] = {}
    labels: List[str] = []
    video_note = ""

    for anim, spec in ANIM_PROMPTS.items():
        n = int(spec["frames"])
        fps = float(spec["fps"])
        frames_out: List[Any] = []
        src_label = "procedural"

        existing = [
            os.path.join(anim_dir, f"{anim}_{i}.png")
            for i in range(n)
            if os.path.isfile(os.path.join(anim_dir, f"{anim}_{i}.png"))
        ]
        if len(existing) == n and not force:
            src_label = "existing"
            frame_paths = existing
        else:
            for step in chain:
                frames_out = _frames_from_step(
                    step, project_path, anim, n, base_player_png, ai_timeout,
                )
                if frames_out:
                    src_label = _STEP_LABEL[step]
                    break
            else:
                logger.warning("character_anim.no_frames", anim=anim, mode=source_mode)
                if source_mode == "video":
                    video_note = "unavailable"
                continue
            if source_mode == "video" and src_label != "video":
                video_note = "unavailable"
            frame_paths = _write_frames(frames_out, anim_dir, anim)

        res_frames = [
            {"path": "res://assets/gen/player/" + os.path.basename(p), "index": i}
            for i, p in enumerate(frame_paths)
        ]
        anims_meta[anim] = {
            "fps": fps,
            "loop": anim != "jump",
            "frames": res_frames,
            "source": src_label,
        }
        labels.append(src_label)

    from src.image.video_frames import video_status

    source = max(labels, key=lambda name: _SOURCE_RANK.get(name, 0)) if labels else "none"
    video_meta = video_status()
    if video_note:
        video_meta["fallback"] = video_note
    payload = {
        "ok": bool(anims_meta),
        "source": source,
        "source_mode": source_mode,
        "frame_edge": FRAME_EDGE,
        "anims": anims_meta,
        "meta_path": DEFAULT_ANIM_META,
        "prompts": {k: v["prompt"] for k, v in ANIM_PROMPTS.items()},
        "video": video_meta,
    }
    try:
        os.makedirs(os.path.dirname(meta_path), exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.warning("character_anim.meta_write_failed", error=str(e))

    logger.info(
        "character_anim.done",
        source=source,
        anims=list(anims_meta.keys()),
        frames=sum(len(v["frames"]) for v in anims_meta.values()),
    )
    return payload


def export_source_comparison(
    dest_png: str,
    base_png: Optional[str] = None,
    sources: Optional[List[str]] = None,
) -> str:
    """把 template / procedural（以及可选的已有 AI 帧目录）拼成一张对比图。

    不调用生图 API。base_png 只用于程序化行；缺省时画一个色块小人。
    """
    from PIL import Image, ImageDraw

    chosen = sources or ["template", "procedural"]
    if base_png is None or not os.path.isfile(base_png):
        os.makedirs(os.path.dirname(dest_png) or ".", exist_ok=True)
        base_png = os.path.join(os.path.dirname(dest_png) or ".", "_compare_base.png")
        img = Image.new("RGBA", (FRAME_EDGE, FRAME_EDGE), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 36, 88, 96], fill=(80, 170, 230, 255))
        draw.ellipse([46, 12, 82, 48], fill=(240, 200, 150, 255))
        img.save(base_png)

    rows: List[Any] = []
    for mode in chosen:
        row_frames: List[Any] = []
        for anim, spec in ANIM_PROMPTS.items():
            n = int(spec["frames"])
            if mode == "template":
                frames = _template_frames(anim, n)
            elif mode == "procedural":
                frames = _usable(_procedural_cycle(base_png, n, anim))
            elif os.path.isdir(mode):
                frames = []
                for index in range(n):
                    path = os.path.join(mode, f"{anim}_{index}.png")
                    if os.path.isfile(path):
                        frames.append(Image.open(path).convert("RGBA"))
                frames = _usable(frames) if len(frames) == n else []
            else:
                frames = []
            row_frames.extend(frames)
        if row_frames:
            rows.append(row_frames)

    if not rows:
        raise RuntimeError("没有可对比的动画帧")
    cell = FRAME_EDGE
    width = max(len(row) for row in rows) * cell
    sheet = Image.new("RGBA", (width, cell * len(rows)), (32, 32, 32, 255))
    for y, row in enumerate(rows):
        for x, frame in enumerate(row):
            thumb = frame.resize((cell, cell), Image.NEAREST)
            sheet.paste(thumb, (x * cell, y * cell), thumb)
    os.makedirs(os.path.dirname(dest_png) or ".", exist_ok=True)
    sheet.save(dest_png)
    return dest_png


def load_player_anim_meta(project_path: str) -> Dict[str, Any]:
    meta_path = os.path.join(_project_gen_dir(project_path), "player_anim.json")
    if not os.path.isfile(meta_path):
        return {}
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}
