# 动画管线规划（阶段 A/B/C）

> 状态：**阶段 A/B 已接入生产路径**（2026-10-02）。默认 `GAMEFORGE_PLAYER_ANIM_SOURCE=auto`。
> 阶段 C 只预留接口（`request_video_frames` / `extract_frames` / `register_video_provider`），没有视频生成 API 时回落模板。
> 本文回答「色块 → 动画」如何分阶段落地，以及「先身体部件、再视频抽帧」是否可行。

---

## 1. 现状（生产路径）

```
asset_forge (player.png)
    ↓
character_anim.build_player_animations()
    ↓
AI 一次生成横向 strip（idle 2 / run 4 / jump 2）
    ↓
PIL 等宽切帧 + 去底 + 128×128
    ↓
assets/gen/player/{idle,run,jump}_N.png + player_anim.json
    ↓
GodotSceneBuilder 挂 AnimatedSprite2D（M4-03 已接）
```

兜底：`procedural`（静态图 squash/bob）。
实测产物：`gf_mul5kfxkedy` 已是 `source=ai_strip`。

部件化管线已挂进 `character_anim`（`template` / `auto` 回落；`composite` 在有部件图时优先于模板）：

| 模块 | 能力 |
|---|---|
| `image/procedural/character_template.py` | 体素网格：头/躯干/四肢/武器，多套姿态 |
| `image/procedural/p2p_sprite.py` | palette 上色 → 帧 PNG（离线 <50ms） |
| `image/procedural/aseprite_runner.py` | Aseprite CLI 合成 sheet / 插值（可选） |

---

## 2. 「视频抽帧」可行性

| 路线 | 现状 | 结论 |
|---|---|---|
| AI 整条 strip → 切帧 | **已在生产** | `auto` / `ai` 的第一选择 |
| 部件 → 姿态网格 → 逐帧渲染 | **已挂生产** | `template`，也是 `auto` 在 AI 失败后的回落 |
| AI 部件图 → 拼合 → 每姿态出帧 | **已挂生产** | `composite`；`GAMEFORGE_PLAYER_PARTS=1` 才生图 |
| 视频生成模型 → ffmpeg / GIF 抽帧 | **接口已留，无生成 API** | `video`；无 provider 时回落模板 |

「视频抽帧」在当前技术栈等价于 **「姿态序列 → 逐帧导出 PNG」**，不是真视频。

---

## 3. 分阶段计划

### 阶段 A（推荐先做，1~2 天）

**目标**：部件/模板出帧与 AI strip **并列**，同一套 `player_anim.json` 契约。

| 步骤 | 内容 |
|---|---|
| A1 | `character_anim` 增加 `GAMEFORGE_PLAYER_ANIM_SOURCE=ai\|template\|auto` |
| A2 | `auto`：优先 AI strip；失败/超时 → `character_template`+`p2p_sprite` 出帧 |
| A3 | 模板出帧复用现有 `_normalize_frame` / `_write_frames` / `player_anim.json` |
| A4 | 单测：template 源能产出 idle/run/jump + JSON；开关关闭时行为不变 |
| A5 | 用 `gf_mul5kfxkedy` 对比两源动画截图 |

**Tradeoff**：造型上限低于 AI，但帧间一致、可离线、可参数化（换色）。
**不动 Godot 侧**（`AnimatedSprite2D` / `scene_builder` 零改动）。

### 阶段 B（中期）

**目标**：AI 部件图 → 确定性拼合 → 姿态帧。

| 步骤 | 内容 |
|---|---|
| B1 | art_director 增加「部件槽」提示词（head/torso/weapon） |
| B2 | `asset_forge` 可选生成部件 PNG（或与 player 同风格锚） |
| B3 | 拼合器：按角色骨架锚点对齐（中心/脚底/朝向） |
| B4 | 每姿态（idle/run/jump）输出一帧 → 走 A3 契约 |
| B5 | 拼合失败 → 回落 A（模板）→ 再回落 procedural |

**Tradeoff**：风格更丰富，但错位风险高，需要锚点与质量门（IoU/透明边）。

### 阶段 C（长期 / 依赖外部能力）

**目标**：真视频生成 + 抽帧。

| 前置 | 说明 |
|---|---|
| 视频模型 API | 当前 `ai_image_client` 只有文生图/图编辑 |
| 抽帧 | ffmpeg / OpenCV，固定 fps 导出 PNG |
| 一致性 | 多段视频拼接时角色风格漂移 |

**结论**：无 API 前不做实现；文档预留接口名即可。

---

## 4. 与现有修复的关系

| 已完成 | 对动画的意义 |
|---|---|
| 贴图消费端（forge_assets + Texture2D） | 有 `player.png` 底图，程序化兜底可用 |
| M4-03 `build_scene_tscn` 消费视觉意图 | 角色色/尺寸已进 `.tscn` |
| 玩家 `AnimatedSprite2D` 挂载 | 序列帧能播（player_controller 查直接子节点） |
| M4-06 art_director → IR | 未来 B 阶段部件提示词的入口 |
| M4-04/05 模板 + 坐标参数化 | 多品类出帧更稳，布局不雷同 |

---

## 5. 建议执行顺序

```
[已完成] 贴图 / 音效 / 模板坐标 / 美术接入 / AnimatedSprite2D 挂载
    ↓
[已完成 A] character_anim 多源出帧（ai | template | auto，默认 auto）
    ↓
[已完成 B] 部件槽 + 可选生图（GAMEFORGE_PLAYER_PARTS）+ 骨架拼合
    ↓
[接口已留 C] request_video_frames / extract_frames；无 provider 时回落模板
```

默认源已按推荐取 `auto`：AI 条带成功就用条带，失败再试已有部件图，再失败用模板，最后才是程序化拉伸。
