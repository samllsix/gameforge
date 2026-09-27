"""期二收尾·audio 上游补齐：本地音频模型接线。

背景：src/models/audio_model.py 的 TTS/SFX/BGM 三家 provider 全是
NotImplementedError 占位，audio_generator 产不出一个字节；而项目里
本来就有两套本地引擎没人接：
- src/engine/godot/audio_engine.py（MusicGen Small 本地模型，失败自动回退）
- src/engine/godot/sfx_engine 的兄弟 src/engine/godot/sfx_forge.py
  （numpy 程序化 8-bit 合成，零依赖保底）

本测试锁定接线后的契约：
1. provider="local" 的 Music/SFX 模型返回合法 wav 字节（RIFF 头可解析）
2. musicgen 不可用（无 torch/模型）时自动回退程序化合成，仍然有字节
3. 工厂默认 provider 从"未实现的 elevenlabs/suno"改为 local——
   不配 key 也能产出音频
4. audio_generator 用默认工厂（不打桩）端到端：bgm/sfx 真实落盘
"""
import asyncio
import wave
from unittest import mock

import pytest

from src.models.audio_model import (
    AudioFormat,
    AudioModelFactory,
    AudioType,
    MusicModel,
    SFXModel,
)


def _wav_info(data: bytes):
    import io

    with wave.open(io.BytesIO(data), "rb") as wf:
        return wf.getnchannels(), wf.getframerate(), wf.getnframes()


class TestLocalMusicModel:
    def test_musicgen_backend_used_when_available(self, monkeypatch):
        """musicgen 可用 → 走 AI 引擎（用假音频数组验证编码出口）。"""
        import numpy as np

        from src.engine.godot import audio_engine

        monkeypatch.setattr(audio_engine, "ENABLED", True)
        monkeypatch.setattr(audio_engine, "_check_imports", lambda: True)
        monkeypatch.setattr(
            audio_engine, "_generate_audio",
            lambda prompt, seconds, kind="bgm": (np.zeros(3200, dtype=np.float32), 32000),
        )
        model = MusicModel(provider="local")
        data = asyncio.run(model.generate("happy chiptune", AudioType.BGM, duration=12))

        assert data[:4] == b"RIFF"
        channels, framerate, frames = _wav_info(data)
        assert channels == 1 and framerate == 32000 and frames == 3200

    def test_falls_back_to_procedural_when_ai_unavailable(self, monkeypatch):
        """无 torch/模型 → 程序化芯片 BGM 保底（零依赖，仍然有字节）。"""
        from src.engine.godot import audio_engine

        monkeypatch.setattr(audio_engine, "_check_imports", lambda: False)
        model = MusicModel(provider="local")
        data = asyncio.run(model.generate("happy chiptune", AudioType.BGM, duration=12))

        assert data[:4] == b"RIFF"
        _, framerate, frames = _wav_info(data)
        assert framerate > 0 and frames > 1000, "程序化 BGM 应是秒级音频"

    def test_ai_failure_also_falls_back(self, monkeypatch):
        """AI 推理抛异常也不许炸出字节以外的错误——回退程序化。"""
        from src.engine.godot import audio_engine

        def _boom(prompt, seconds, kind="bgm"):
            raise RuntimeError("cuda oom")

        monkeypatch.setattr(audio_engine, "_check_imports", lambda: True)
        monkeypatch.setattr(audio_engine, "_generate_audio", _boom)
        model = MusicModel(provider="local")
        data = asyncio.run(model.generate("x", AudioType.BGM))
        assert data[:4] == b"RIFF"

    def test_supported_format_is_wav(self):
        model = MusicModel(provider="local")
        assert model.get_supported_formats() == [AudioFormat.WAV]


class TestLocalSfxModel:
    def test_known_name_uses_matching_preset(self):
        model = SFXModel(provider="local")
        data = asyncio.run(model.generate("jump sound", AudioType.SFX, duration=0.14))
        assert data[:4] == b"RIFF"
        _, framerate, frames = _wav_info(data)
        assert framerate > 0 and frames > 100

    def test_unknown_name_gets_generic_tick(self):
        model = SFXModel(provider="local")
        data = asyncio.run(model.generate("laser zap explosion", AudioType.SFX))
        assert data[:4] == b"RIFF"
        _, _, frames = _wav_info(data)
        assert frames > 100, "未知音效名也要产出可听字节，不许静默失败"

    def test_supported_format_is_wav(self):
        model = SFXModel(provider="local")
        assert model.get_supported_formats() == [AudioFormat.WAV]


class TestFactoryDefaults:
    def test_bgm_default_provider_is_local(self):
        """不配 provider/key 也要能生成——默认从 suno（未实现）改 local。"""
        model = AudioModelFactory.create_model(audio_type=AudioType.BGM)
        assert model.provider == "local"
        data = asyncio.run(model.generate("calm puzzle theme", AudioType.BGM, duration=6))
        assert data[:4] == b"RIFF"

    def test_sfx_default_provider_is_local(self):
        model = AudioModelFactory.create_model(audio_type=AudioType.SFX)
        assert model.provider == "local"
        data = asyncio.run(model.generate("coin pickup", AudioType.SFX))
        assert data[:4] == b"RIFF"

    def test_explicit_provider_still_honored(self):
        """显式指定未实现的 provider 时保持原语义（报未实现，不静默替换）。"""
        model = AudioModelFactory.create_model(audio_type=AudioType.BGM, provider="suno")
        assert model.provider == "suno"
        with pytest.raises(NotImplementedError):
            asyncio.run(model.generate("x", AudioType.BGM))


class TestAgentEndToEndWithLocalModels:
    def test_agent_writes_real_audio_files_without_stubs(self, tmp_path, monkeypatch):
        """不打桩工厂：bgm/sfx 真实落盘（dialogue 无本地 TTS，允许失败）。"""
        from src.agents.audio_generator import AudioGeneratorAgent

        monkeypatch.delenv("STEPFUN_TTS_API_KEY", raising=False)
        agent = AudioGeneratorAgent(config={})
        state = {
            "project_context": {"project_root": str(tmp_path)},
            "game_design_model": {
                "sfx": [{"name": "jump", "description": "jump sound"}],
                "bgm": [{"name": "main_theme", "description": "happy tune"}],
            },
        }
        result = asyncio.run(agent.execute(state))

        assets = result["audio_assets"]
        names = {v["name"] for v in assets.values()}
        assert {"jump", "main_theme"} <= names, f"本地模型应产出 bgm/sfx，实际: {names}"

        written = list(tmp_path.rglob("*.wav"))
        assert written, "音频文件必须落盘"
        for p in written:
            assert p.stat().st_size > 1000, f"{p.name} 不像是合法 wav"
