"""Auto Synth Fighter（自动阻击 + 材料合成变身，Godot 4 交付）全链路单测。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from src.agents.art_director import plan_auto_synth_art
from src.agents.auto_synth_spec import (
    AutoSynthGameSpec,
    default_auto_synth_spec,
    generate_auto_synth_spec,
    is_auto_synth_request,
)
from src.agents.genre_specs import match_genre
from src.engine.godot.auto_synth_builder import (
    REQUIRED_SCRIPTS,
    assemble_auto_synth_project,
    validate_auto_synth_project,
)
from src.image.procedural.recipe_sprite_renderer import render_auto_synth_assets
from src.pipeline.assemble import assemble_playable


def test_default_spec_has_three_tiers_and_material_branches():
    spec = default_auto_synth_spec("用毒液和锈铁合成的地牢守卫，自动砍怪升级")
    assert spec.genre == "auto_synth"
    tiers = {s.tier for s in spec.stages}
    assert {1, 2, 3}.issubset(tiers)
    assert len(spec.materials) >= 3

    # 同一阶段用不同材料必须通向不同分支形态
    tier1_rules = [r for r in spec.fusion_tree if r.from_stage == spec.hero.initial_stage_id]
    targets = {r.to_stage for r in tier1_rules}
    assert len(targets) >= 3
    by_mat = {tuple(r.materials): r.to_stage for r in tier1_rules}
    assert by_mat[("toxic_slime",)] != by_mat[("rusty_iron",)]


def test_genre_spec_matches_auto_synth():
    spec = match_genre("做一个自动阻击怪物并通过材料合成变身的游戏")
    assert spec is not None
    assert spec.id == "auto_synth"
    assert is_auto_synth_request("用毒液和锈铁合成的地牢守卫，自动砍怪升级")


def test_generate_spec_uses_deepseek_when_available(monkeypatch):
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "1")
    sample = default_auto_synth_spec("火山重甲守卫").model_dump()
    sample["title"] = "熔岩重甲·自动守卫"

    class _FakeLLM:
        def chat_sync(self, messages, **kw):
            return json.dumps(sample, ensure_ascii=False)

    monkeypatch.setattr("src.utils.llm_client.get_llm_client", lambda cfg: _FakeLLM())
    monkeypatch.setattr("src.utils.llm_client.llm_stub_enabled", lambda cfg=None: False)

    spec = generate_auto_synth_spec("火山重甲守卫", llm_config={})
    assert isinstance(spec, AutoSynthGameSpec)
    assert spec.title == "熔岩重甲·自动守卫"
    assert len({s.tier for s in spec.stages}) >= 3


def test_art_director_produces_dead_cells_protocol_and_distinct_recipes(monkeypatch):
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    spec = default_auto_synth_spec()
    bundle = plan_auto_synth_art(spec)

    for st in spec.stages:
        slot = f"hero_{st.id}"
        assert slot in bundle
        entry = bundle[slot]
        assert "【资产类型】" in entry["protocol_zh"]
        assert "【最终可用 Prompt（英文）】" in entry["protocol_zh"]
        assert "Dead Cells" in entry["prompt_en"]

    # 不同材料分支的二阶形态必须外观配方明显不同
    venom = bundle["hero_stage_2_venom"]["sprite_recipe"]
    iron = bundle["hero_stage_2_ironclad"]["sprite_recipe"]
    assert venom["silhouette"] != iron["silhouette"]
    assert venom["rim_hex"] != iron["rim_hex"]
    assert venom["weapon"] != iron["weapon"]


def test_recipe_renderer_outputs_distinct_pngs_without_ai_api(monkeypatch, tmp_path):
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    monkeypatch.setenv("IMAGE_PREFER_PROVIDER", "none")
    spec = default_auto_synth_spec()
    bundle = plan_auto_synth_art(spec)
    assets = render_auto_synth_assets(spec, bundle, str(tmp_path), use_ai=False)

    assert "hero_stage_1_prisoner" in assets
    assert "hero_stage_2_venom" in assets
    assert "hero_stage_2_ironclad" in assets
    assert "hero_stage_3_plague_juggernaut" in assets
    assert "background" in assets
    assert "ground" in assets
    assert "fx_synth" in assets

    # 验证 PNG 真正落盘且不同形态像素有区分、三阶更大
    p1 = tmp_path / "assets" / "gen" / "hero_stage_1_prisoner.png"
    p2v = tmp_path / "assets" / "gen" / "hero_stage_2_venom.png"
    p2i = tmp_path / "assets" / "gen" / "hero_stage_2_ironclad.png"
    p3 = tmp_path / "assets" / "gen" / "hero_stage_3_plague_juggernaut.png"
    for p in (p1, p2v, p2i, p3):
        assert p.is_file()
    assert p2v.read_bytes() != p2i.read_bytes()
    with Image.open(p1) as im1, Image.open(p3) as im3:
        assert im3.size[0] > im1.size[0]

    audit = json.loads((tmp_path / "assets" / "gen" / "art_prompts.json").read_text(encoding="utf-8"))
    assert "hero_stage_2_venom" in audit["slots"]
    assert audit["slots"]["hero_stage_2_venom"]["source"] == "recipe_renderer"


def test_assemble_playable_builds_complete_godot_project(monkeypatch, tmp_path):
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    spec = default_auto_synth_spec("用毒液和锈铁合成的地牢守卫，自动砍怪升级")
    report = assemble_playable(
        {
            "project_context": {"requirements": spec.requirements},
            "genre_match": {"genre": "auto_synth"},
            "auto_synth_spec": spec.model_dump(),
        },
        str(tmp_path),
        use_ai=False,
    )
    assert report["scene_written"] is True
    assert report["validation"]["valid"] is True
    assert validate_auto_synth_project(str(tmp_path))["missing"] == []

    proj = (tmp_path / "project.godot").read_text(encoding="utf-8")
    assert 'run/main_scene="res://scenes/main.tscn"' in proj
    assert "fuse_1=" in proj

    tscn = (tmp_path / "scenes" / "main.tscn").read_text(encoding="utf-8")
    assert 'type="Texture2D"' in tscn
    assert "res://scripts/hero_auto_fighter.gd" in tscn
    assert "res://scripts/fusion_controller.gd" in tscn
    for fname in REQUIRED_SCRIPTS:
        assert (tmp_path / "scripts" / fname).is_file()


def test_workflow_auto_synth_streaming_delivers_godot_project(monkeypatch, tmp_path):
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    monkeypatch.setenv("IMAGE_PREFER_PROVIDER", "none")

    from src.core.graph.workflow import GameDevWorkflow

    monkeypatch.setattr("src.core.paths.ensure_project_dir", lambda pid: tmp_path)
    monkeypatch.setattr("src.core.paths.project_dir", lambda pid: tmp_path)

    cfg = {
        "workflow": {"mode": "auto_synth"},
        "llm": {"stub": {"enabled": True}},
        "godot": {"project_path": str(tmp_path), "editor_path": ""},
    }
    wf = GameDevWorkflow(cfg)
    events = []

    async def cb(ev, data):
        events.append((ev, data))

    state = asyncio.run(
        wf.run_with_streaming(
            {
                "project_context": {
                    "engine": "godot",
                    "project_name": "test_auto_synth_delivery",
                    "requirements": "用毒液和锈铁合成的地牢守卫，自动砍怪升级",
                }
            },
            event_callback=cb,
        )
    )

    assert state["scene_status"] == "built"
    assert state["scene_path"] == "res://scenes/main.tscn"
    assert state["project_path"] and os.path.isdir(state["project_path"])
    assert validate_auto_synth_project(state["project_path"])["valid"] is True

    complete_events = [d for ev, d in events if ev == "complete"]
    assert len(complete_events) == 1
    payload = complete_events[0]
    assert payload["mode"] == "auto_synth"
    assert payload["delivery"] == "godot"
    assert "project.godot" in payload["godot_open_hint"]
    assert len(payload["stages"]) >= 3
    assert len(payload["materials"]) >= 3


def test_assembled_project_runs_cleanly_in_godot_headless(monkeypatch, tmp_path):
    godot = os.getenv("GODOT_EDITOR_PATH", "")
    if not godot or not os.path.exists(godot):
        candidate = r"D:\godot\Godot_v4.6.3-stable_win64.exe\Godot_v4.6.3-stable_win64_console.exe"
        godot = candidate if os.path.exists(candidate) else ""
    if not godot:
        pytest.skip("本机未安装 Godot 4")

    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    spec = default_auto_synth_spec("用毒液和锈铁合成的地牢守卫，自动砍怪升级")
    assemble_auto_synth_project(spec, str(tmp_path), use_ai_image=False)

    imp = subprocess.run(
        [godot, "--headless", "--path", str(tmp_path), "--import", "--quit"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    assert imp.returncode == 0
    assert "SCRIPT ERROR" not in imp.stderr

    run = subprocess.run(
        [godot, "--headless", "--path", str(tmp_path), "--quit-after", "180"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    assert run.returncode == 0
    assert "SCRIPT ERROR" not in run.stderr
    assert "Parse Error" not in run.stderr
