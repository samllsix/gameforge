# 期三 · M4-03 方案：`EntityIR` 增加视觉字段

> 状态：**6/6 步已实施**（2026-09-28 补齐第 4 步）。schema / prompt / scene_ir_to_desc /
> `build_scene_tscn` / asset_forge / 回归与测试均已落地。
> 编号：M4-03（根项）；M4-04 / M4-05 / M4-06 依赖本方案，本文不展开
> 调研依据：2026-09 源码逐条实查（非仅凭提交信息），关键位置均带 `文件:行号`

---

## 1. 问题定义

`EntityIR`（`src/agents/scene_ir.py:43-48`）当前只有五个字段：

```
name / role / count / spawn_zone / script
```

全部是**玩法语义**，零视觉信息。后果：场景的视觉是 (role, theme/genre) 的纯函数——
`_ROLE_TO_COLOR`（`src/agents/scene_ir_to_desc.py:180-189`）按 role 查色，
`_ROLE_TO_SCALE`（`:144-157`）按 role 查尺寸。同 role 的实体永远同色同尺寸，
"废弃医院里的幽灵"和"草地里的史莱姆"都是同一个 enemy_red 色块。

00 文档的论断：**产出必然是纯色块，配不上叫"游戏"**。本方案给 IR 补上视觉表达能力。

### 缺口的精确定位

同一个文件里，**出口 schema 已经有视觉字段**：

- `SceneObject.sprite / color / material / particle_effect`（`scene_ir.py:133-136`）

即：终点有能力表达视觉，中间表示没有。M4-03 = 在 IR 侧补上与出口对齐的**语义级**视觉字段，
由确定性转换层决定如何落地。这不是"出口缺能力"，是"中途丢信息"。

---

## 2. 现状实查（三处消费者 + 回归面）

### 2.1 `.tscn` 生成（`src/engine/godot/scene_to_godot.py`，2061 行）

- `build_scene_tscn(scene_ir, ...)`（`:105`）按 role 把实体分流入 platforms/players/enemies/npcs/pickups/decorations/boundary 六个渲染策略（`:151-157`）
- 视觉来源只有两个：theme 调色板 `_theme_for`（`:122`）+ asset_forge 产出的贴图槽位 `assets` dict（`:199-210`，槽位为 player/enemy/pickup/background/ground/platform/decoration/npc）
- 既有 hack：敌人色相变体轮换 enemy/enemy2/enemy3（`:207-210`）——"同 role 多视觉"目前靠轮换硬顶，没有 IR 层表达
- grid 品类（snake/pong/merge_2048/breakout/sokoban/minesweeper，`GRID_GENRES` `:102`）实体蓝图不进场景树，由 runtime 自绘（`:161-162`）

### 2.2 `.scene_ir.json` 序列化 / 配方库

- 落盘：`workflow.py:_persist_scene_ir`（`:684-714`）`model_dump()` → `projects/<pid>/.scene_ir.json`
- 读回：`api/main.py:_load_project_scene_ir`（`:978-997`）`SceneIR(**ir_data)`，预览端点依赖
- 配方库：`core/recipes.py` 存/取 `scene_ir` dict（`:112` 存、`:188` 取）；**历史配方无该字段，调用方容忍缺失**（`:111`、`:187` 注释）
- 状态通道：`game_state.py:188` `scene_ir: Optional[Dict[str, Any]]`，图内声明通道
- 这三处全是 dict 透传——**新字段只要带默认值，旧文件天然兼容，零迁移**

### 2.3 确定性转换（`src/agents/scene_ir_to_desc.py`）

- `ir_to_scene_description`（`:17`）→ `_build_scene_object`（`:192-244`）：
  type/scale/components/tag/color 全部是 role 的纯函数
- 从不设置 `sprite` / `material` / `particle_effect`（SceneObject 支持，但这条路径不产）

### 2.4 其他消费方（改动时需同步检查）

| 位置 | 关系 |
|---|---|
| `scene_generator/__init__.py:237-276` | LLM prompt 约定 entities JSON 格式——**加字段必须同步改这里** |
| `scene_ir.py:184 repair_scene_ir` | LLM 输出的修复入口 |
| `scene_templates.py:157-243 fill_template` | 模板造 IR（只造现有 5 字段） |
| `scene_to_godot.py:2012 default_scene_ir` | 无 LLM 默认蓝图（20 品类） |
| `layout_planner.py:437-448 plan_layout` | 只用 genre/difficulty/layout/entities，视觉字段不影响坐标 |
| `asset_forge.py:526-696 forge_assets` | 按 entities 的 role 映射生图槽位（`:570`） |
| `art_director.py:194 plan_art` | 主题包解析产出槽位提示词；**注意 `theme` 常为游戏标题**（`:66` 注释，P0-1 踩坑记录） |

### 2.5 回归面

138 处测试引用 scene_ir/SceneIR/EntityIR，大量用 `EntityIR(name=..., role=...)`
和 `default_scene_ir()` 构造（test_layout_planner / test_character_anim / test_asset_forge /
test_art_director / test_genre_specs / test_recipe_reuse / test_p0_scene_ir_pipeline 等）。
**结论：新字段必须全部 Optional + 默认 None，否则测试面全爆。**

---

## 3. 方案设计

### 3.1 设计原则

1. **语义级，不精确**：IR 是"抽象中间表示"（prompt 原话，`scene_generator:281`）。
   视觉字段是**意图**（`color="暗红"`、`sprite="ghost"`），不是精确值（RGBA 数组、像素坐标）。
   精确值继续由转换层的色板/role 规则产出。IR 一旦开始承载精确值，就变成了第二份场景描述，
   LLM 输出质量和校验噪音都会恶化。
2. **向后兼容零迁移**：全部 Optional 默认 None；旧 `.scene_ir.json`、旧配方、旧测试构造方式原样工作。
3. **转换层兜底**：非法/无法解析的视觉值 → 回退现有 role 规则，与现有 validator 风格一致
   （`scene_ir.py:50-67` 非法 role/spawn_zone 静默回退默认）。
4. **单向下钻**：LLM → IR（带视觉意图）→ repair → 两个转换端各自消费。IR 不反向依赖转换端。

### 3.2 字段定义（`EntityIR` 新增，平铺四项）

| 字段 | 类型 | 语义 | 示例 |
|---|---|---|---|
| `color` | `Optional[str] = None` | 颜色意图：中文/英文色名或 `#RRGGBB` | `"暗红"`、`"red"`、`"#8B0000"` |
| `size` | `Optional[str] = None` | 尺寸档位（相对 role 默认的倍率修饰） | `"small"` / `"large"` / `"huge"` |
| `sprite` | `Optional[str] = None` | 贴图意图（喂 asset_forge 的生图关键词/槽位纠偏） | `"ghost"`、`"oak_tree"`、`"gold_coin"` |
| `animation` | `Optional[str] = None` | 动画意图（受控词表） | `"bob"` / `"run"` / `"spin"` / `"none"` |

**为什么平铺不嵌套**：EntityIR 现有风格全平铺；LLM 输出平铺 JSON 比嵌套子对象更稳；
`model_dump()` 后旧消费者看到的就是四个新 key，dict 透传层无感。

**为什么 color 是 str 不是 RGBA**：转换层已色板化（`_PALETTES` / `_theme_for`），
str 进转换层解析可保持"AI 贴图与程序化几何同一色彩体系"（`art_director.py:183-191` 的既有设计）；
且避免 LLM 输出浮点数组的校验噪音。

**为什么 size 是档位不是数值**：IR 抽象度定位。`small=0.5× / large=2× / huge=3×` 的映射
放在转换层（`_ROLE_TO_SCALE` 之上做乘法修饰），IR 只表达"比同类大/小"。

### 3.3 各字段的消费方式（转换层规则）

| 字段 | `ir_to_scene_description._build_scene_object` | `scene_to_godot.build_scene_tscn` |
|---|---|---|
| `color` | 优先解析（色名→palette / `#RRGGBB`→RGBA），失败回退 `_ROLE_TO_COLOR` | 作为 Color 调制/Node  modulate，失败回退 theme 调色板 |
| `size` | 对 `_ROLE_TO_SCALE` 结果乘倍率 | 对节点 scale 乘倍率（经 layout_planner feel 之后） |
| `sprite` | 写入 `SceneObject.sprite`（出口字段已存在，当前无人写） | 纠偏 asset_forge 槽位选择（如 `sprite="ghost"` 的 enemy 不用 enemy 默认贴图） |
| `animation` | 本期不落 SceneObject（无对应字段），仅 IR 携带 | player 角色接既有 AnimatedSprite2D 机制（`player_anim`，`:118`）；其余角色落空 |

### 3.4 grid 品类

视觉字段对 6 个 grid 品类**无效**（实体不进场景树）。方案：schema 层不拒绝（保持简单），
两个转换端在 grid 分支自然忽略。文档层面明确告知，不做额外代码。

---

## 4. 影响面清单（逐文件）

| # | 文件 | 改动 | 破坏性 |
|---|---|---|---|
| 1 | `src/agents/scene_ir.py` | `EntityIR` 加 4 字段（Optional 默认 None）；可选：color 格式 validator（宽松，非法回退 None） | 无 |
| 2 | `src/agents/scene_generator/__init__.py` | LLM prompt 的 entities JSON 格式说明加 4 个**可选**字段（`:264-266` 附近） | 无（prompt 变更，需检查有无 prompt 断言测试） |
| 3 | `src/agents/scene_ir.py repair_scene_ir` | 无需修复逻辑（None 即缺省） | 无 |
| 4 | `src/agents/scene_ir_to_desc.py` | `_build_scene_object` 消费 color/size/sprite（第 3.3 节规则） | 无（全兜底） |
| 5 | `src/engine/godot/scene_to_godot.py` | `build_scene_tscn` 消费 color/size/sprite/animation | 无（全兜底） |
| 6 | `src/engine/godot/asset_forge.py` | `sprite` 提示进入槽位/keyword 选择（最小接入，M4-06 的前置） | 无 |
| 7 | `.scene_ir.json` / 配方库 / game_state | 零改动（dict 透传） | 无 |
| 8 | 测试 | 新增 `tests/unit/test_scene_ir_visual_fields.py` | 新增 |

---

## 5. 明确不做（范围边界）

- 不动 `SceneObject` / `SceneDescription`（出口 schema 已有视觉字段）
- 不做 M4-04（15 品类模板化）、M4-05（坐标参数化）、M4-06（美术链接入）——
  各自依赖本方案落地后独立立项
- 不给 grid 品类做视觉特化
- 不做画法/风格描述进 IR（"怎么画"归 art_director 的生图漏斗，见 `art_director.py:203-206` 的设计决议）

---

## 6. 风险与缓解

| 风险 | 缓解 |
|---|---|
| LLM 输出的视觉字段质量不稳（幻觉色名、乱码 sprite） | 全 Optional + 转换层白名单/容错解析，非法值回退现有 role 规则（与现有 validator 同风格） |
| prompt 变长长导致 LLM 遵循度下降 | 4 字段标注"可选，拿不准就省略"；system prompt 保持"抽象 IR，不要完整场景 JSON"定位 |
| `theme` 已有"游戏标题"歧义前科（P0-1） | 新字段不复用 theme 语义；color 用受控词表 + `#RRGGBB` 混合，sprite 自由文本但只在 asset_forge 侧做关键词包含匹配，不做精确查找失败即炸 |
| 回归面大（138 处引用） | 字段全默认值 + 落地前先跑全量 pytest 对照 583 基线 |
| animation 落地深浅争议 | 本期只做"IR 携带 + player 角色接现有动画机制"，其余落空——先让字段存在，再按验收反馈加深 |

---

## 7. 测试计划

新增 `tests/unit/test_scene_ir_visual_fields.py`：

1. **兼容性**：`EntityIR(name=..., role=...)` 不传新字段 → 四个新字段为 None；`SceneIR(**旧dict)` 正常
2. **旧文件**：缺新字段的 `.scene_ir.json` → `_load_project_scene_ir` 加载正常
3. **转换消费**：`color="暗红"` → `_build_scene_object` 产出的 color 区别于 role 默认；`size="large"` → scale 放大
4. **sprite**：`sprite` 提示进入 `SceneObject.sprite`；`build_scene_tscn` 中 enemy 带 `sprite="ghost"` 时不失纹理
5. **容错**：`color="炫彩滥炸黑"` / `sprite="%%%"` → 不炸，回退 role 默认
6. **配方 roundtrip**：带新字段的 scene_ir 存/取配方后字段保留
7. **grid 品类**：snake 品类带视觉字段 → `build_scene_tscn` 不炸且行为不变

回归：全量 `pytest -q`，对照基线 583 passed，不允许下降（00 文档 §5 要求）。

---

## 8. 落地顺序（如获批，预计 6 步）

1. schema 加 4 字段 + 兼容性单测（零行为变化，可单独提交）
2. LLM prompt 更新 + repair 容错确认
3. `ir_to_scene_description` 消费 color/size/sprite
4. `scene_to_godot.build_scene_tscn` 消费（含 animation 最小落地）
5. `asset_forge` 槽位提示最小接入
6. 全量回归 + 按仓库惯例提交（`期三·项1 (M4-03): ...`）

---

## 9. 待审批决策点

1. **color 取值域**：中文/英文色名 + `#RRGGBB`（建议）｜仅受控词表｜RGBA 浮点数组
2. **size 档位**：small/large/huge 三档（建议）｜连续倍率浮点
3. **sprite 自由文本**（建议，asset_forge 侧容错）｜受控词表
4. **animation 本期深度**：仅 IR 携带 + player 接现有 AnimatedSprite2D（建议）｜本期不做｜全角色铺满
5. **color validator**：宽松（非法回退 None，建议）｜严格（非法值直接报错）

### 9.1 已定案（2026-09-28，含两处对提案的收紧）

五项全部采纳原建议，另有两处必须调整（都源于代码事实，不是偏好）：

| # | 决策 | 结论 |
|---|---|---|
| 1 | color 取值域 | ✅ 色名 + `#RRGGBB`，中英文色名均收（需求是中文） |
| 2 | size 档位 | ✅ 采纳，但**显式保留 `medium` 作恒等档**。若把 `medium` 当非法值回退，LLM 显式输出 medium 时会得到「看起来该生效却没生效」的困惑结果 |
| 3 | sprite | ✅ 自由文本 + asset_forge 侧关键词包含匹配 |
| 4 | animation 深度 | ✅ 仅 IR 携带 + player 接现有 `player_anim` 机制 |
| 5 | color validator | ✅ 宽松回退 None |

**收紧一：`size` 不能只乘 `scale`，必须同步乘碰撞体。**
`scene_ir_to_desc.py:211-218` 的 `BoxCollision` 尺寸按 role 写死
（ground `[20,1]` / pickup `[0.5,0.5]` / platform `[4,0.5]`）。只改 scale 会得到
「看起来变大但撞不到」的实体。故 scale 与 collision size 同步缩放。

**收紧二：`sprite` 写进 `SceneObject.sprite` 不等于生效。**
`ir_to_scene_description` 是 `model_dump(exclude_none=True)`，而
`scene_to_godot.build_scene_tscn` 的纹理来源是 `assets` dict 的**固定槽位键**
（`:199-210`），不读这个字符串。所以 `sprite="ghost"` 真正生效靠
asset_forge 的 prompt 纠偏；`SceneObject.sprite` 只是意图透出。

---

## 10. 实施状态（2026-09-28）

| # | 提案 §8 步骤 | 状态 | 落地位置 |
|---|---|---|---|
| 1 | schema 加 4 字段 + 兼容性单测 | ✅ 完成 | `src/agents/scene_ir.py`：`_SIZE_MULTIPLIER` / `_COLOR_NAMES` / `_COLOR_RGB` + 4 个归一化函数 + `EntityIR` 4 个 Optional 字段与 validator + 3 个派生 property |
| 2 | LLM prompt 更新 | ✅ 完成 | `src/agents/scene_generator/__init__.py`：entities JSON 格式后新增「实体可选视觉字段」段，4 字段均标注可选 + 「拿不准就省略」 |
| 3 | `ir_to_scene_description` 消费 color/size/sprite | ✅ 完成 | `src/agents/scene_ir_to_desc.py:_build_scene_object`：mult 同乘 scale 与碰撞体、intent 色覆盖 role 默认、sprite 透出 `SceneObject.sprite` |
| 4 | `scene_to_godot.build_scene_tscn` 消费 | ✅ 完成（2026-09-28） | 顶部 import `role_intents`；实体分类后算 `_intents`；玩家/敌人无贴图色块按 IR color 覆写默认色；玩家/敌人/NPC/道具 ColorRect offset、Sprite scale 与 pivot 同乘 mult（`_px` 辅助函数，mult=1 时保持整数形态）；grid 品类 `_intents={}` 自然忽略 |
| 5 | `asset_forge` 槽位提示最小接入 | ✅ 完成 | `src/engine/godot/asset_forge.py`：`role_intents` → 按 role 取 sprite 追加到槽位提示词 |
| 6 | 全量回归 + 提交 | ✅ 完成（2026-09-28 当日补跑） | 全量 `pytest -q`：**897 passed / 2 skipped / 0 failed**（882 collected；scene_intent 归一化 bug 修复 + M1-06 reducer 测试 13 个 + 发布门禁修复链新增测试后转绿）。随后按仓库惯例提交（`65c8e7a` / `c6f68a9` / `543c289` 等，未 push） |

### 10.1 新增/改动文件

| 文件 | 改动 |
|---|---|
| `src/agents/scene_ir.py` | `EntityIR` 加 `color`/`size`/`sprite`/`animation` 四字段（Optional 默认 None）+ 三个 field_validator + `size_multiplier`/`color_rgba`/`has_animation` 派生 property；新增 `_SIZE_MULTIPLIER`（含 `medium` 恒等档）、`_VALID_ANIMATIONS`、`_COLOR_NAMES`、`_COLOR_RGB` 与 `normalize_color_intent` / `color_intent_to_rgba` / `size_multiplier` / `normalize_animation` 四个模块级函数 |
| `src/agents/scene_generator/__init__.py` | LLM prompt 增补 4 个可选视觉字段说明 |
| `src/agents/scene_ir_to_desc.py` | `_build_scene_object` 消费 color/size/sprite（含收紧一） |
| `src/engine/godot/scene_intent.py` | **新增**。视觉意图桥接模块：`intent_to_rgb_255` / `intent_to_rgba_01` / `intent_multiplier` / `role_intents` / `normalize_sprite_hint`。独立成模块的两个理由：① `scene_to_godot.py` 已 83KB，解析容错逻辑不该再塞进去；② 两个渲染端共用同一套解析，保证「IR 声明暗红」在两个出口得到同一个 RGB |
| `src/engine/godot/asset_forge.py` | sprite 意图 → 槽位提示词追加 |
| `tests/unit/test_scene_ir_visual_fields.py` | **新增** ~30 个测试（兼容性 / 归一化 / validator / 转换消费 / 桥接模块 / grid / 配方 roundtrip / 平铺序列化） |
| `tests/unit/test_asset_forge.py` | +1 `test_forge_appends_sprite_intent_to_slot_prompt` |
| `docs/M4-03_EntityIR视觉字段方案.md` | 状态改为已实施 + 补 §9.1 定案与 §10 实施状态（第 4 步 2026-09-28 补齐） |

### 10.2 第 4 步（`build_scene_tscn`）的接法 — 已落地

桥接函数已就绪，接入点与语义（2026-09-28 已接入）：

```python
# build_scene_tscn 内，实体分类之后
from src.engine.godot.scene_intent import role_intents  # 文件顶部
_intents = role_intents(entities)   # grid 品类时强制为 {}（实体不进场景树）
```

| 分区 | 接法 |
|---|---|
| 敌人 Visual 色块（`:495`） | 无贴图时 `_rgba([220,80,80],1.0)` → `_rgba(_enemy_rgb or [220,80,80], 1.0)` |
| 敌人/道具/NPC 尺寸（`:496-499` / `:545-549` / `:515-518`） | offset 与 Sprite scale 同乘 `mult`；`range` 等玩法参数不动 |
| 玩家色块（`:376-383`） | 无贴图无帧时 `_rgba([120,220,255],1.0)` → `_rgba(_player_rgb or [120,220,255], 1.0)` |
| 玩家/敌人/NPC/道具尺寸 | `_px(base, mult)` 统一格式化 ColorRect offset、Sprite position/scale、pivot；mult=1.0 时输出与改动前相同的整数形态 |
| 动画（player 角色） | `animation` 词表已归一；本期仅 IR 携带，`.tscn` 侧不新增节点 |

**为何不能只改 offset 不改 Sprite scale**：玩家/敌人/道具的 Sprite2D scale 是
`48/512`、`28/512`、`20/512` 这类硬编码（`:461`、`:505`、`:561`），
只放大 ColorRect 会让色块与贴图错位。已同步缩放。

### 10.3 未验证项

- **LLM prompt 变更的遵循度未实测**（需真实 LLM 调用）。
- `build_scene_tscn` 消费已由单测覆盖（`test_build_scene_tscn_*`）：
  玩家/敌人 color、size 缩放、非法色回退、grid 忽略、animation 不落 `.tscn`。

### 10.4 实施后修复：scene_intent 颜色桥接漏归一化（2026-09-28）

全量回归（提交前补跑）暴露 `test_intent_to_rgba_01_matches_scene_ir_helper` 失败，
根因是桥接模块把**原始值**直接传给只吃归一化值的 `color_intent_to_rgba`：

- `intent_to_rgb_255` / `intent_to_rgba_01` 未调用已 import 的 `normalize_color_intent`；
- 后果：中文色名（"暗红"）、英文同义词（crimson/navy/teal…）、`#RGB` 短格式
  全部解析为 None——恰好覆盖 LLM 最常见的输出形态；
- `role_intents` 路径不受影响（`EntityIR` validator 已归一），单测抓不到是因为
  fake 直接构造已归一的值；
- 修法：两个函数各补一行 `normalize_color_intent(value)`（幂等，归一化值不受影响）。

教训与 P3/P4 时期同源：**桥接/薄封装层最容易漏掉被封装函数的前置契约**，
且只有端到端断言（原始输入 → 最终输出）能抓住，中间层单测会漏。
