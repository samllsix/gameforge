# GameForge 生成项目结构说明（Godot 4.x）

> **本文档描述 GameForge 实际产出的 Godot 项目长什么样。**
> 基线：2026-09-28 实测样本 `projects/gf_mul8nbqnhoq`（当前代码产出）。
> 历史版本曾描述过 `components/`、`addons/ai_native/` 等并不存在的目录，已按实测重写。

## 目录结构（当前真实产物）

```
<project_id>/
├── project.godot            # 项目配置（run/main_scene、[input] 输入映射、autoload）
├── icon.png                 # 项目图标（128x128；另有 icon.png.import）
├── export_presets.cfg       # 导出预设（Web + Windows Desktop），由 export_kit 生成
├── .scene_ir.json           # 场景中间表示（IR），预览端点据此重建场景
├── scenes/
│   └── main.tscn            # 主场景。路径固定，project.godot / 预览 / 基线检查 / 导出都只认它
├── scripts/                 # LLM 生成的 GDScript（按角色分目录）
│   ├── game_manager.gd      # 全局管理（含 .gd.uid）
│   ├── player/
│   ├── enemy/
│   ├── collectibles/
│   └── ui/                  # ui_manager.gd 等；HUD 由 ensure_hud_layer 注入 CanvasLayer
├── assets/
│   └── sfx/                 # 8-bit 音效 wav（baseline_checker 要求 ≥4 个）
├── .gameforge/
│   └── builds/              # Web / Windows 导出产物
└── .godot/                  # Godot 导入缓存（引擎生成，勿手改）
```

**注意：当前产物没有 `addons/` 目录。** 2026-09-04~09-05 的旧产物有
`addons/gameforge/runtime/*.gd`（GameForge 随包发布的运行时脚本，含 `mover/bouncer/pickup/
parallax_bg/hud/player/game_flow/grid_runtime` 等）。期二重构后改为 **LLM 直出脚本到 `scripts/`**，
运行时 addons 不再随项目生成——`baseline_checker.py` 同时兼容新旧两套结构。

## 运行方式

1. 用 Godot 4.x 打开 `project.godot`（或直接把项目目录拖进 Godot 项目管理器）
2. 按 <kbd>F5</kbd> 运行游戏
3. 首次打开时 Godot 会为 `assets/` 与 `icon.png` 生成 `.import` 缓存，属正常现象

命令行 headless 冒烟（GameForge 内部用的同一路径）：

```bash
godot --headless --path <project_id> --quit-after 60
```

## 操作说明（platformer 类样本）

- <kbd>A</kbd>/<kbd>D</kbd> 或 <kbd>←</kbd>/<kbd>→</kbd>：左右移动
- <kbd>Space</kbd>：跳跃
- <kbd>Esc</kbd>：暂停 / 恢复

具体按键取决于 `GDM.input_map` 与 `project.godot` 的 `[input]` 段，不同品类不一样
（`grid` 类品类走方向键网格移动，无跳跃）。

## ⚠️ 已知缺口：资源的"消费端"缺失（2026-09-28 实测）

**资源被生成了，但游戏里没被使用。** 两个面：

| 资源 | 生成端 | 消费端 | 实测证据 |
|---|---|---|---|
| 贴图 | ❌ 2026-09-25 起**不再生成** | ❌ 无绑定 | 近 7 个项目 `main.tscn` 的 `type="Texture2D"` 引用 **0 条**、`assets/gen` **0 张**；09-04~09-05 的旧项目中 **14 个为 10 条 / 11 张**（另 2 个偏少，1 个网格品类设计上为 0） |
| 音效 | ✅ 仍在生成 `assets/sfx/*.wav` | ❌ 无播放 | 近 7 个项目**全部 0 处** `AudioStreamPlayer` / `assets/sfx` 引用（其中 5 个项目 wav 文件存在但没人放）；旧项目有 3 个文件在放 |

**根因（贴图）**：`f66d04b`（09-25「合并 origin/L 最新进度」）删除了 `api/main.py` 预览端点里
`forge_assets` + `write_project` 的调用；而 `forge_assets` 的唯一调用方
`scene_to_godot.write_project` 此后**全仓已无生产调用方**（只剩 4 个测试文件 + `.tmp` 冒烟脚本）。
当前 `.tscn` 由 `workflow.py:864` 的 `GodotSceneBuilder.build_tscn` 生成，
其 `_add_ext_resource` **只发 `type="Script"`**，从不发 `Texture2D`。

**根因（音效）**：旧结构里播放音效的是 `addons/gameforge/runtime/{game_flow,pickup,player}.gd`
（`AudioStreamPlayer.new()` + `load("res://assets/sfx/...")`）。期二改为 LLM 直出脚本后，
运行时脚本不再随项目生成，**这份"资源消费"职责没有被迁移到新路径**。

**为什么门禁没拦住**：`baseline_checker` 的两项检查都是**单向**的——

- `sfx_assets`：只验 `assets/sfx/` 下 wav **文件数 ≥4**，不验是否被播放 → 5 个 wav 躺着也算过
- `ext_resources`：只验"`.tscn` **引用的**资源是否存在"，不验"本该有的引用是否缺失" → 0 条贴图引用时 `missing` 为空 → 通过

**影响面**：所有 Web/预览/导出产物的视觉退化为纯色块 + 无音效；
`ART_QUALITY_PLAN.md` 的 P0~P4 美术质量工作（像素化 / 调色板 / i2i 一致性）**全部无法生效**，
因为生图调用根本不会发生。

**状态**：贴图消费端 **已接回生产路径（2026-09-28）**，详见下方；音效播放端仍缺。
详见 `docs/research/04_场景生成调研.md` §4.3。

### ✅ 贴图消费端已恢复（生产路径）

workflow 的 headless 场景写盘（`run` / `run_with_streaming` 共用 pipeline）现在走：

```text
scene_ir → asset_forge.forge_assets（生成 assets/gen/*.png）
        → GodotSceneBuilder.build_tscn(assets=..., pixel_scale=32)
        → .tscn 绑定 ext_resource type="Texture2D" + Sprite2D
        → headless ensure_imported（编辑器路径可用时）
```

| 文件 | 作用 |
|---|---|
| `src/engine/godot/scene_asset_wiring.py` | 生产接线：resolve IR / forge / build / import |
| `src/engine/godot/scene_builder.py` | `assets` + `pixel_scale`；角色→槽位贴图；相机对准实体中心 |
| `src/core/graph/workflow.py` | 两处场景落盘改为 `build_production_tscn` |
| `src/engine/godot/baseline_checker.py` | 正向检查 `texture_consumption`：有 `assets/gen/*.png` 却 0 条 Texture2D → 失败 |

无 AI key / 开关关闭 / 生成失败时 assets 为空，**回退色块**；`pixel_scale` 生产默认 32，
把 IR「游戏单位」放大到像素空间，避免「大片清屏灰 + 几乎看不见的实体」。

## 与旧产物（≤2026-09-05）的差异对照

| 项 | 旧产物 | 当前产物 |
|---|---|---|
| 场景脚本来源 | `addons/gameforge/runtime/*.gd`（GameForge 发布） | `scripts/**`（LLM 生成） |
| 贴图 | `assets/gen/*.png` 11 张 + `.tscn` 10 条 Texture2D 引用 | 无 |
| 音效播放 | `runtime/*.gd` 运行时 `load()` 播放 | 无（wav 文件仍在） |
| 主场景 | `scenes/main.tscn` | 同左（路径未变） |
