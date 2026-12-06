# GameForge UI — Master Design System

Inspired by DeepSeek Harness: a chat-first agent workbench. Not a sci-fi HUD.

## Product

- **Pattern**: Agent harness — conversation in the center, session history on the left, artifacts on the right.
- **Job**: Describe a game → watch agents work → inspect code / scene / playable build.
- **Tone**: Calm, precise, documentary. Tool calls are first-class, not hidden.

## Style

- Clean utility, lots of whitespace, 1px hairline borders.
- No particle fields, scanlines, holographic corners, or neon glow stacks.
- Motion: 150–220ms opacity/transform only. Honor `prefers-reduced-motion`.

## Color

Light (default, matches DeepSeek Harness marketing):

| Token | Value | Use |
|---|---|---|
| `--bg` | `#F5F6F8` | App canvas |
| `--sidebar` | `#EEF0F4` | Left rail |
| `--surface` | `#FFFFFF` | Cards, composer, artifacts |
| `--text` | `#1C1D21` | Primary copy (≥ 12.8:1 on white) |
| `--muted` | `#6B7280` | Secondary (≥ 5.1:1) |
| `--line` | `#E4E6EB` | Borders |
| `--accent` | `#4D6BFE` | DeepSeek-adjacent blue, CTAs |
| `--accent-soft` | `#E8EEFF` | User bubble, selected row |
| `--good` | `#0F9D6E` | Done / success |
| `--warn` | `#C47B16` | Skip / timeout |
| `--err` | `#D64545` | Failure |

Dark:

| Token | Value |
|---|---|
| `--bg` | `#16171A` |
| `--sidebar` | `#121316` |
| `--surface` | `#1E1F24` |
| `--text` | `#ECEDEF` |
| `--muted` | `#9AA0AA` |
| `--line` | `#2A2C33` |
| `--accent` | `#6B86FF` |
| `--accent-soft` | `#243056` |

## Typography

- UI: `Inter`, `PingFang SC`, `Microsoft YaHei`, system-ui.
- Mono / traces: `IBM Plex Mono`, `ui-monospace`.
- Body 15px / 1.6. Chat column max ~720px.
- Do not use display fonts (Chakra Petch, Rajdhani, Share Tech Mono) on this surface.

## Layout

```
260px sessions | 1fr chat + composer | 380px artifacts
```

- Center is always the conversation. Workspace views never replace the thread.
- Artifact pane tabs: 设计 / 规划 / 代码 / 试玩 / 产物 / 审查 / 发布 / 日志.
- Composer is a single rounded surface, Enter sends, Shift+Enter newline.

## Interaction

- Touch targets ≥ 40px (icon buttons 36–40px with padding).
- Focus: 2px accent ring, 2px offset.
- Loading: disable send, show “Deep diving…” + live tool rows.
- Errors sit in-thread as a card, not only a toast.

## Anti-patterns

- Cyberpunk glass panels, galaxy WebGL, blinking status LEDs.
- Emoji as the only icon for primary actions.
- Auto-hijacking the user out of the chat thread into a dashboard page.
- Center column wider than ~80ch of prose.
