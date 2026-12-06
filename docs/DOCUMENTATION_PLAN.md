# GameForge 文档体系落地计划

> 状态：**待评审** ｜ 版本：v1.0 ｜ 范围：全仓库（`src/` 13 模块、`godot_plugin/`、`tools/`、CI）
> 目标：把当前「散落的 25 份工作文档」整理为「有入口、有分层、有唯一真源、可被 CI 校验」的文档体系。

---

## 0. 执行摘要

**核心判断：GameForge 不缺文档内容，缺的是文档结构。**

现状是 **25 份 Markdown 已被写出（其中 22 份在 `docs/` 下，含 `research/` 7 份），但它们彼此零交叉链接**，没有索引、没有分层、没有唯一真源。具体三个结构性问题：

1. **无入口** — `docs/` 下 22 份 md 内部链接数为 0，README 只链到 `docs/API_KEYS.md` 一份。新读者无法从任何地方发现其余 21 份。
2. **无分层** — 面向用户的「怎么用」与面向作者的「期二项 5 修了什么」混放在同一目录，9 份规划/调研文档与用户文档平级。
3. **无唯一真源** — Agent 层架构在 [DESIGN_INTENT](DESIGN_INTENT.md)、[tech-analysis](gameforge-tech-analysis.md)、[02_Agent层调研](research/02_Agent层调研.md)、[01_工作流编排调研](research/01_工作流编排调研.md)、README、CLAUDE.md 六处各有一份**互不同步**的描述。

**同时存在 5 个用户级硬缺口**（有代码、零文档）：

| 缺口 | 对应实体 | 证据 |
|---|---|---|
| API 参考 | 51 个端点 | README「API 文档」章节仅 52 行，全是接口名表格，**无请求/响应 schema、无错误码、无 SSE 事件格式** |
| 配置参考 | 51 个环境变量 + 9 个配置节 | [.env.example](.env.example)、[config/config.yaml](config/config.yaml) 无任何配套说明 |
| 部署指南 | Docker + compose ×2 | 只有 MCP 专用部署指南，**无平台整体部署文档** |
| 开发环境 | 34,297 行 Python / 136 文件 | 无 `CONTRIBUTING.md`；CLAUDE.md 的命令是给 Agent 的，不是给人的 |
| CI 说明 | 本轮确认为**完全缺失** | 无 `.github/workflows`；[README](README.md:571) 路线图 `CI/CD 集成` 未勾选 |

**结论：本计划的重心不是「多写文档」，而是「建立索引 + 补齐 5 个用户级缺口 + 定义唯一真源 + 让 CI 守住它」。**

---

## 1. 现状审计

### 1.1 文档清单（25 份既有文档，全中文；本计划本身不计入）

| 分层（现状） | 文件 | 大小 | 性质 |
|---|---|---|---|
| 用户级 | [README.md](README.md) | 26 KB | 主入口，14 章节 |
| 用户级 | [docs/API_KEYS.md](API_KEYS.md) | 7 KB | API Key 申请 |
| 用户级 | [docs/MCP_README.md](MCP_README.md) | 9 KB | MCP 模块说明 |
| 用户级 | [docs/MCP_DEPLOYMENT_GUIDE.md](MCP_DEPLOYMENT_GUIDE.md) | 12 KB | MCP 专用部署 |
| 用户级 | [docs/README_GODOT.md](README_GODOT.md) | 7 KB | 生成物结构说明 |
| 作者级 | [docs/DESIGN_INTENT.md](DESIGN_INTENT.md) | 27 KB | 设计意图档案（最权威） |
| 作者级 | [docs/gameforge-tech-analysis.md](gameforge-tech-analysis.md) | 26 KB | 技术分析 |
| 作者级 | [docs/QUALITY_DIAGNOSIS.md](QUALITY_DIAGNOSIS.md) | 21 KB | 生成质量诊断 |
| 作者级 | [docs/ROADMAP.md](ROADMAP.md) | 6 KB | 演进路线图 |
| 规划级 | [docs/gameforge-optimization-plan.md](gameforge-optimization-plan.md) | 8 KB | 优化方案定稿 |
| 规划级 | [docs/AGENT_SERVICE_PLAN.md](AGENT_SERVICE_PLAN.md) | 8 KB | Agent 服务方案 |
| 规划级 | [docs/ANIM_PIPELINE_PLAN.md](ANIM_PIPELINE_PLAN.md) | 5 KB | 动画管线规划 |
| 规划级 | [docs/ART_QUALITY_PLAN.md](ART_QUALITY_PLAN.md) | 17 KB | 美术质量方案 |
| 规划级 | [docs/M4-03_EntityIR视觉字段方案.md](M4-03_EntityIR视觉字段方案.md) | 19 KB | 期三方案 |
| 规划级 | [docs/realtime-preview-design.md](realtime-preview-design.md) | 22 KB | 实时预览 2.0 设计 |
| 调研级 | [docs/research/00–06](research/) 共 7 份 | 89 KB | 六模块诊断 + 总纲 |
| 其他 | [CLAUDE.md](CLAUDE.md) | 8 KB | Agent 指令（非人类文档） |
| 其他 | [agent_skills/audio_gen/overview.md](agent_skills/audio_gen/overview.md) | 6 KB | 技能说明 |

### 1.2 代码侧规模（文档必须覆盖的实体）

| 模块 | 文件数 | 行数 | 文档现状 |
|---|---|---|---|
| `src/engine/` | 24 | 9,141 | 仅 [06_Godot引擎集成调研](research/06_Godot引擎集成调研.md)（调研视角） |
| `src/agents/` | 24 | 7,350 | 见 §1.3 重复问题 |
| `src/core/` | 18 | 5,279 | 无 |
| `src/api/` | 6 | 2,356 | README 52 行 |
| `src/mcp/` | 11 | 2,517 | [MCP_README](MCP_README.md) |
| `src/image/` | 13 | 2,325 | 分散在 ART_QUALITY_PLAN |
| `src/utils/` | 12 | 2,188 | 无 |
| `src/sandbox/` | 11 | 1,232 | 无 |
| `src/eval/` | 5 | 596 | 无 |
| 其余 4 模块 | 12 | 1,319 | 无 |
| **合计** | **136** | **34,297** | — |

测试：73 个 `test_*.py`（unit 70 / integration 1 / e2e 0）。
GDScript：26 文件 1,434 行。API 端点：51 个（`@app.get/post/put/delete` 装饰器计数，集中于 `src/api/main.py` 单文件 1,698 行 / 1,422 非空行）。

### 1.3 唯一真源冲突清单（必须裁决）

| 事实 | 当前被描述的处数 | 裁决方向 |
|---|---|---|
| Agent 层架构与职责 | 6（README、CLAUDE.md、DESIGN_INTENT、tech-analysis、02、01） | → `docs/architecture/agents.md` 唯一真源，其余改为链接 |
| 9 阶段流水线 `PIPELINE_PHASES` | 4 | → 同上 |
| CodeReviewer/Refactor/Debugger 已并入 `run_pipeline()` | 5（含「历史角色」措辞） | → 架构文档陈述现状，历史沿革移入 DESIGN_INTENT |
| 场景生成是否图外并行 | 4（含 2 处「✅ 已修」与 2 处「❌ 仍存在」**自相矛盾**） | → 需实测后裁决，写死结论 |
| `tools/gd-guard/bin/` 是否存在 | 3 处均称「不存在」 | 与 CI 计划联动（见 §5） |

> **注**：第 4 项是**实质性矛盾**——[00_总体串联方案](research/00_总体串联方案.md:139) 记 M1-09/M2-06/M4-01 为「✅ 已修」，[04_场景生成调研](research/04_场景生成调研.md:73) 仍描述为「❌ 跑在图外」。这是文档体系失去唯一真源后的直接后果，必须在 P0 阶段用一次真机验证结清。

---

## 2. 目标文档体系

### 2.1 四层结构（Diátaxis 变体，按读者意图分层）

```
Layer 1  README.md                      ← 5 分钟认知（唯一入口）
Layer 2  docs/guide/                    ← 学习：我要把它跑起来
Layer 3  docs/reference/                ← 查阅：精确参数与契约
Layer 4  docs/architecture/             ← 理解：为什么这样设计
Layer 5  docs/dev/                      ← 参与：怎么改、怎么验
         docs/decisions/                ← 归档：当时为何这么定
         docs/planning/                 ← 归档：未来要做什么
```

### 2.2 目标目录树

```
game_project/
├── README.md                          # 保留，瘦身 + 指向 docs/
├── CONTRIBUTING.md                    # 【新建】贡献指南
├── docs/
│   ├── README.md                      # 【新建】文档索引 / 导航枢纽 ★核心
│   ├── guide/
│   │   ├── quickstart.md              # 【新建】5 分钟跑通
│   │   ├── configuration.md           # 【新建】51 个 env + 9 配置节
│   │   ├── deployment.md              # 【新建】Docker/compose/裸机
│   │   ├── godot-plugin.md            # 【新建】插件安装使用
│   │   └── generated-project.md       # ← 迁移 README_GODOT.md
│   ├── reference/
│   │   ├── api.md                     # 【新建】51 端点完整契约 ★核心
│   │   ├── cli.md                     # 【新建】gameforge 子命令
│   │   ├── agents.md                  # 【新建】Agent 清单与 I/O 契约
│   │   ├── mcp.md                     # ← 合并 MCP_README.md
│   │   ├── api-keys.md                # ← 迁移 API_KEYS.md
│   │   └── troubleshooting.md         # 【新建】错误码 → 处置
│   ├── architecture/
│   │   ├── overview.md                # 【新建】唯一真源 ★核心
│   │   ├── agents.md                  # 【新建】Agent 层唯一真源
│   │   ├── pipeline.md                # 【新建】9 阶段流水线
│   │   ├── engine.md                  # 【新建】Godot 集成
│   │   ├── image.md                   # 【新建】图像/美术管线
│   │   ├── sandbox.md                 # 【新建】沙箱工作区
│   │   └── security.md                # 【新建】gd-guard + 中间件栈
│   ├── dev/
│   │   ├── setup.md                   # 【新建】开发环境
│   │   ├── testing.md                 # 【新建】73 测试文件怎么跑
│   │   ├── ci.md                      # 【新建】CI 使用与维护 ★
│   │   ├── style.md                   # 【新建】代码与文档规范
│   │   └── release.md                 # 【新建】版本与发布
│   ├── decisions/                     # ← 迁移 DESIGN_INTENT + tech-analysis
│   │   ├── README.md                  # 【新建】决策索引
│   │   ├── design-intent.md
│   │   └── tech-analysis.md
│   ├── planning/                      # ← 迁移全部规划类文档
│   │   ├── README.md                  # 【新建】规划索引 + 状态表
│   │   ├── roadmap.md
│   │   ├── optimization.md
│   │   ├── agent-service.md
│   │   ├── animation.md
│   │   ├── art-quality.md
│   │   ├── entityir-visual.md
│   │   └── realtime-preview.md
│   ├── research/                      # 保留（已成体系，仅补索引）
│   │   └── README.md                  # 【新建】00–06 导航
│   ├── mcp-deployment.md              # ← 迁移 MCP_DEPLOYMENT_GUIDE.md
│   ├── quality-diagnosis.md           # ← 迁移 QUALITY_DIAGNOSIS.md
│   └── assets/                        # ← 迁移全部 png/jpg/html
└── .github/workflows/
    ├── ci.yml                         # 【新建】见 §5
    └── docs.yml                       # 【新建】文档校验
```

**迁移原则：所有既有文档一律 `git mv` 保历史，不改内容；新内容只写进新建文件。**

### 2.3 命名与格式规范

| 项 | 规定 |
|---|---|
| 文件名 | 小写 kebab-case（`.md`）；中文名仅保留在 `research/` |
| 语言 | 正文中文；代码/命令/API 名/文件路径用英文原文 |
| 标题 | 每文件唯一 H1，等于文件名语义 |
| Frontmatter | 新建文档必须含 `status`（draft/review/stable/deprecated）、`owner`、`updated`（YYYY-MM-DD） |
| 链接 | 一律**相对路径 Markdown 链接**，禁止裸文件名，禁止目录外绝对路径 |
| 图 | 存 `docs/assets/`，正文用相对路径引用；HTML 可视化需附 `.md` 摘要 |
| 术语 | 建立 `docs/GLOSSARY.md`：Agent / Phase / Recipe / GDM / EntityIR / gd-guard / 快路径 |
| 每层入口 | 每个子目录必须有 `README.md` 作索引 |

---

## 3. 交付物清单与验收标准

> 验收标准均为**可机器检查或可人工复现**，不接受「写完了」这类主观描述。

### P0 — 结构止血（必须最先做）

| ID | 交付物 | 验收标准 |
|---|---|---|
| P0-1 | `docs/README.md` 文档索引 | 覆盖全部既有 25 份 + 新建文档；`pytest`/脚本可验证「docs 下每个 .md 都被索引引用」 |
| P0-2 | `docs/architecture/overview.md` | §1.3 六处重复描述收敛为链接；含模块依赖图（继承已有 PNG） |
| P0-3 | `docs/architecture/agents.md` | 实测代码后写死 Agent 清单与 I/O；**消除 §1.3 第 4 项矛盾** |
| P0-4 | 迁移既有文档到目标树 | `git log --follow` 对每个迁移文件可追溯；仓库内**无失效相对链接**（脚本校验） |
| P0-5 | `docs/GLOSSARY.md` | ≥ 12 个核心术语，每个含代码位置锚点 |

### P1 — 补齐用户级硬缺口

| ID | 交付物 | 验收标准 |
|---|---|---|
| P1-1 | `docs/reference/api.md` | 覆盖全部 51 端点（与 `grep -c '@app\.\(get\|post\|put\|delete\)' src/api/main.py` 数量一致，可脚本核对）；每端点含方法/路径/请求体/响应体/错误码；SSE 事件格式有单独小节；附 curl 示例 |
| P1-2 | `docs/guide/configuration.md` | 51 个 env 变量与 `.env.example` **逐条对齐**（脚本 diff 无缺漏）；9 个配置节逐字段说明；含默认值与安全提示 |
| P1-3 | `docs/guide/quickstart.md` | 全新环境按文档操作可跑通 `/health` 与一次 `generate`；含 Windows 路径说明 |
| P1-4 | `docs/guide/deployment.md` | 覆盖 `docker-compose.yml` 与 `docker-compose.prod.yml` 差异、Prometheus 接入；含回滚步骤 |
| P1-5 | `docs/guide/godot-plugin.md` | 插件安装 → 启用 → 面板出现 → 与后端握手，全流程可复现 |
| P1-6 | `docs/dev/setup.md` + `CONTRIBUTING.md` | 含 `pip install -e ".[dev]"`、`.env` 配置、测试跑法、PR 流程；**修正 [CLAUDE.md](CLAUDE.md:150) 中的 `python -m src.db.init`**（该文件不存在，实测 `src/db/init.py` 为 False） |
| P1-7 | `docs/dev/testing.md` | 说明 73 文件的 unit/integration/e2e 分布（e2e 当前为 0，需注明）；slow/integration/e2e marker 用法；覆盖率跑法 |

### P2 — CI 与治理

| ID | 交付物 | 验收标准 |
|---|---|---|
| P2-1 | `.github/workflows/ci.yml` | 见 §5；在 PR 上实际跑绿；含 gd-guard 三平台产物 |
| P2-2 | `docs/dev/ci.md` | 说明检查项、本地复现命令、失败排查、如何加新检查 |
| P2-3 | `.github/workflows/docs.yml` | 校验：失效链接、索引覆盖、env 变量对齐、文件名规范；**任一不通过则 CI 失败** |
| P2-4 | `docs/dev/style.md` | §2.3 规范成文，含反例 |
| P2-5 | `docs/dev/release.md` | 版本号策略、CHANGELOG 约定、`tools/install_godot.py` 的 SHA512 钉死流程 |
| P2-6 | `docs/reference/troubleshooting.md` | 按错误码/症状组织；至少覆盖 `/health` 降级、gd-guard 不可用、Godot 编译失败、LLM 兜底 |

### P3 — 深化（可延后）

| ID | 交付物 | 验收标准 |
|---|---|---|
| P3-1 | `docs/architecture/engine.md` | Godot 集成：CLI/HTTP/WebSocket 三通道职责边界 |
| P3-2 | `docs/architecture/image.md` | 像素化管线、调色板、VLM 审查 |
| P3-3 | `docs/architecture/security.md` | 8 层中间件栈 + gd-guard 信任锚 + 沙箱边界 |
| P3-4 | `docs/architecture/sandbox.md` | 工作区生命周期：create/modify/merge/rollback |
| P3-5 | `docs/reference/cli.md` | `gameforge` 全部子命令（`generate`/`workflow` 等） |
| P3-6 | 架构图重绘 | 将 §1.3 收敛后的架构落到 PNG/HTML，并附 `.md` 文字版 |
| P3-7 | 双语化 | 评估是否为 `README.md` + `quickstart.md` 增英文版 |

---

## 4. 里程碑排期

| 里程碑 | 内容 | 交付物数 | 出口判据 |
|---|---|---|---|
| **M1 · 结构止血** | P0-1 ~ P0-5 | 5 | `docs/README.md` 可导航全部文档；六处重复描述已收敛；无失效链接 |
| **M2 · 用户可用** | P1-1 ~ P1-3 | 3 | 新用户仅凭文档可跑通 quickstart 并调用 API |
| **M3 · 完整覆盖** | P1-4 ~ P1-7 | 4 | 部署/插件/开发/测试四类读者均有专属入口 |
| **M4 · CI 守门** | P2-1 ~ P2-6 | 6 | PR 触发 CI 并跑绿；文档校验失败可阻断合并 |
| **M5 · 深化** | P3-1 ~ P3-7 | 7 | 13 个 `src/` 模块全部有对应架构文档 |

**依赖关系**：M1 → M2/M3（索引先立）；P0-3 的 Agent 实测结论 → P1-1 的 `/api/v1/agents` 契约；M4 的 `docs.yml` 依赖 M1–M3 产出稳定（先有文档才能校验）。

---

## 5. CI 方案（本轮确认纳入，GitHub Actions 为主）

远端为 `git@github.com:samllsix/gameforge.git`，仓库内**当前无 `.github/` 目录**。

### 5.1 `ci.yml` 检查项

| Job | 命令 | 说明 |
|---|---|---|
| lint | `ruff check src/ tests/` | 已在 `pyproject.toml` 配置 `select`/`ignore` |
| format | `black --check src/ tests/` + `isort --check-only` | `line-length = 88` |
| types | `mypy src/` | 已配 `disallow_untyped_defs = true`，预计需渐进放宽 |
| test | `pytest -m "not slow" --cov=src` | 矩阵 Python 3.11 / 3.12 / 3.13（`requires-python` 区间） |
| gd-guard | `cargo build --release` × 3 平台 → `tools/gd-guard/bin/<平台>/` | **补上 [05_gd-guard闸门调研](research/05_gd-guard闸门调研.md:122) 记录的缺口** |

### 5.2 与文档计划的联动

- `tools/gd-guard/bin/` 从「不存在」变为「CI 产出」，[05_gd-guard闸门调研](research/05_gd-guard闸门调研.md) 与 [README](README.md:198) 中「CI 预编译三平台二进制」的表述**从承诺变为事实**——P2-1 完成后需回头更新这 3 处描述。
- `docs.yml` 是文档体系的**强制执行机制**：没有它，§2.2 的目录规范会在数周内退化回现状。

### 5.3 待决问题

| # | 问题 | 建议 |
|---|---|---|
| Q1 | `mypy src/` 严格模式下 34k 行存量代码能否通过？ | 首次运行后按模块分批放宽，或只对新增文件强制 |
| Q2 | e2e 测试当前为 0，是否纳入 CI？ | 暂不纳入，M5 后再评估 |
| Q3 | gd-guard 二进制是否入库还是仅作为 CI artifact？ | 建议仅 artifact + 缓存，避免仓库膨胀 |
| Q4 | 是否引入文档站（MkDocs Material）？ | M1 后评估；当前纯 Markdown 即可满足 |

---

## 6. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 文档再次漂移（历史上已发生） | 高 | `docs.yml` 把「索引覆盖 + env 对齐 + 链接有效」变成 CI 硬门禁；每个新建文档带 `updated` 字段 |
| M1 迁移面大，易产生失效链接 | 中 | 迁移前先跑链接基线；一次性完成 + 脚本校验；不夹带内容修改 |
| §1.3 第 4 项矛盾若人工裁决错误 | 中 | 以真机运行结果为准，不采信任何一份文档的自述 |
| 51 个 env 变量对齐工作量大且易漏 | 中 | 用脚本从 `.env.example` 生成骨架，人工补语义 |
| `docs/` 中 HTML/PNG 与 md 混放 | 低 | P0-4 一并迁入 `docs/assets/` |
| 文档写作挤占开发 | 低 | 按里程碑推进，M2 结束即已产生用户可见价值 |

---

## 7. 立即可执行的下一步

1. **确认本计划**（尤其 §2.2 目标树与 §5.3 的 Q1–Q3）。
2. 执行 P0-4 迁移（`git mv`，零内容改动），先获得干净基线。
3. 写 `docs/README.md` 索引（P0-1）——**这一份的收益最大，它让另外 24 份从「不存在」变为「可见」**。
4. 用真机实测裁决 §1.3 第 4 项，写 `docs/architecture/agents.md`（P0-3）。
5. 并行启动 P1-1（API 参考）与 P1-2（配置参考）——**这两个是外部使用者最痛的缺口**，且可由代码脚本化生成骨架。

---

## 附录 A：本次审计的核查方法

| 结论 | 核查手段 |
|---|---|
| 无 CI | 逐项 `Test-Path` 探测 18 个标准 CI 配置路径，全部 False；`Get-ChildItem .git/hooks` 无自定义钩子；无 `.pre-commit-config.yaml` |
| 25 份文档 | `Get-ChildItem -Recurse -Filter *.md` 排除 `.venv`/`.git`/`node_modules`/`.workbuddy`/`data`/`projects`/`logs` → 25（`docs/` 15 + `docs/research/` 7 + `README.md` + `CLAUDE.md` + `agent_skills/audio_gen/overview.md`） |
| 零交叉链接 | 正则 `\]\([^)]*\.md[^)]*\)` 与 `\[\[` 扫描 `docs/`，匹配数为 0 |
| 51 个端点 | ✅ 修正案：`grep -c '@app\.(get\|post\|put\|delete\|websocket)' src/api/main.py` → 51。初次统计为 53，误将 `FastAPI(` 与 `include_router` 计入 |
| 51 个 env 变量 | `Select-String '^[A-Z][A-Z0-9_]*=' .env.example` 计数 |
| 34,297 行 Python | 136 个 `.py` 逐文件 `Measure-Object -Line` 求和（该口径**不含空行**；含空行总数更高） |
| `src/db/init.py` 不存在 | `Test-Path` → False；**[CLAUDE.md](CLAUDE.md:150) 记载的命令已失效** |

## 附录 B：待用户裁决项汇总

- [ ] §2.2 目标目录树是否采纳（含 5 层分层与英文文件名）
- [ ] §2.3 是否引入 frontmatter（`status`/`owner`/`updated`）
- [ ] §5.3 Q1：mypy 严格度策略
- [ ] §5.3 Q3：gd-guard 二进制入库 or artifact
- [ ] §5.3 Q4：是否上文档站（MkDocs）
- [ ] P3-7：是否需要英文版
