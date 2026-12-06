"""One-shot: generate the locked prisoner-swordsman sample via project AIImageClient."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from src.image.ai_image_client import AIImageClient

OUT = ROOT / "input" / "art_samples"
OUT.mkdir(parents=True, exist_ok=True)

PROMPT = (
    "hunched prisoner swordsman with torn tattered hooded cloak, ragged cape, "
    "riveted worn iron chest plate, heavy iron shackles and broken chains on wrists and ankles, "
    "holding a jagged serrated blade in right hand and short cleaver in left hand, "
    "dynamic crouching combat stance, 3/4 side view full body, "
    "sharp warm orange rim lighting against dark purple-gray skin and worn iron textures, "
    "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
    "isolated on solid pure black background, plenty of margin, "
    "no text, no watermark, no blur, no 3d glossy plastic"
)


def _brief(result: dict) -> dict:
    return {
        "success": result.get("success"),
        "error": result.get("error"),
        "provider": result.get("provider"),
        "image_path": result.get("image_path"),
        "size": result.get("size"),
    }


def main() -> int:
    order = [name for name in ("dashscope", "step", "sensenova") if os.getenv(f"{name.upper()}_API_KEY")]
    summary = []
    for name in order:
        client = AIImageClient(
            output_dir=str(OUT),
            prefer_provider=name,
            fallback_to_procedural=False,
        )
        print(f"TRY {name} registered={client.get_available_providers()}")
        if name not in client.providers:
            summary.append({"provider": name, "success": False, "error": "not registered"})
            continue
        result = client.generate_image(
            prompt=PROMPT,
            size=[768, 1024],
            provider=name,
            slot="player",
            camera="2d_side_view",
        )
        brief = _brief(result)
        print("RESULT", json.dumps(brief, ensure_ascii=False))
        summary.append(brief)
        src = Path(result.get("image_path") or "")
        if result.get("success") and src.exists():
            dest = OUT / f"dead_cells_v2_prisoner_{name}{src.suffix or '.png'}"
            shutil.copy2(src, dest)
            print("COPIED", dest)
            print("SUMMARY", json.dumps(summary, ensure_ascii=False))
            return 0
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
