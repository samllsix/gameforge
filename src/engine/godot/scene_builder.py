"""GameForge - Godot 场景构建器

将场景描述 JSON 转换为 Godot .tscn 文件格式。
支持 Godot 3.x 和 4.x 的场景格式差异。

生产路径（workflow）会传入：
- ``assets``：asset_forge.forge_assets 产出的 {槽位: res://路径}，用于绑定 Texture2D
- ``pixel_scale``：scene_ir_to_desc 的「游戏单位」→ 像素空间倍率（生产用 32）
  不传时保持 1.0，单测/旧路径行为不变。
"""

import json
import os
from typing import Any, Dict, List, Optional, Tuple

import structlog

logger = structlog.get_logger()


# Godot 节点类型映射 — 从通用角色到 Godot 类型
ROLE_TO_GODOT_TYPE = {
    # 2D 节点
    "player": "CharacterBody2D",
    "enemy": "CharacterBody2D",
    "npc": "CharacterBody2D",
    "ground": "StaticBody2D",
    "wall": "StaticBody2D",
    "platform": "StaticBody2D",
    "obstacle": "StaticBody2D",
    "coin": "Area2D",
    "pickup": "Area2D",
    "trigger": "Area2D",
    "hazard": "Area2D",
    "projectile": "RigidBody2D",
    "physics_object": "RigidBody2D",
    "camera": "Camera2D",
    "ui": "CanvasLayer",
    "light": "PointLight2D",
    "sprite": "Sprite2D",
    "animated_sprite": "AnimatedSprite2D",
    "label": "Label",
    "tilemap": "TileMap",
    # 3D 节点
    "player_3d": "CharacterBody3D",
    "enemy_3d": "CharacterBody3D",
    "ground_3d": "StaticBody3D",
    "camera_3d": "Camera3D",
    "light_3d": "DirectionalLight3D",
    "mesh": "MeshInstance3D",
    "rigid_body": "RigidBody3D",
    # 通用
    "spawner": "Node2D",
    "manager": "Node",
    "container": "Node2D",
    "root": "Node2D",
}

# Godot 原始形状节点
PRIMITIVE_TO_GODOT = {
    "Cube": "MeshInstance3D",
    "Sphere": "MeshInstance3D",
    "Capsule": "MeshInstance3D",
    "Cylinder": "MeshInstance3D",
    "Plane": "MeshInstance3D",
    "Quad": "MeshInstance3D",
}

# entity.role → asset_forge 槽位键（与 asset_forge._SPEC 对齐）
_ROLE_TO_ASSET_SLOT = {
    "player": "player",
    "enemy": "enemy",
    "npc": "npc",
    "pickup": "pickup",
    "coin": "pickup",
    "decoration": "decoration",
    "ground": "ground",
    "platform": "platform",
    "boundary": "platform",
    "obstacle": "enemy",
}

# AI 精灵默认原生尺寸（asset_forge._SPEC[key]["pixel"]）；缺省按 512 处理
_SLOT_NATIVE_SIZE = {
    "player": 32,
    "enemy": 32,
    "npc": 32,
    "pickup": 16,
    "decoration": 32,
    "ground": 32,
    "platform": 32,
    "background": 340,
}

# 生产路径：scene_ir_to_desc 的游戏单位 → 像素空间（player≈1 → 32px）
DEFAULT_PIXEL_SCALE = 32.0


def ensure_hud_layer(tscn_text: str, ui_script_path: str) -> str:
    """确保场景里有 HUD 层：CanvasLayer + ui_manager 脚本 + ScoreLabel/HealthLabel。

    ui_manager.gd（extends CanvasLayer，@onready 取 $ScoreLabel/$HealthLabel）
    没有挂载节点就是死代码——玩家看不到分数/血量。幂等：已有 CanvasLayer 或
    已引用该脚本时原样返回；空文本直接返回。
    """
    if not tscn_text or not tscn_text.strip():
        return tscn_text
    if "CanvasLayer" in tscn_text or ui_script_path in tscn_text:
        return tscn_text

    import re

    lines = tscn_text.split("\n")
    header_idx = next((i for i, l in enumerate(lines) if l.startswith("[gd_scene")), None)
    if header_idx is None:
        return tscn_text

    m = re.search(r"load_steps=(\d+)", lines[header_idx])
    if m:
        steps = int(m.group(1)) + 1
        lines[header_idx] = lines[header_idx].replace(
            f"load_steps={m.group(1)}", f"load_steps={steps}"
        )
    else:
        lines[header_idx] = lines[header_idx].replace(
            "format=3", f"load_steps=2 format=3", 1
        )
    ids = [int(x) for x in re.findall(r'\[ext_resource [^\]]*id="(\d+)"', tscn_text)]
    new_id = str(max(ids) + 1) if ids else "1"
    lines.insert(header_idx + 1, f'[ext_resource type="Script" path="{ui_script_path}" id="{new_id}"]')
    lines.insert(header_idx + 2, "")

    lines.extend([
        '[node name="HUD" type="CanvasLayer" parent="."]',
        f'script = ExtResource("{new_id}")',
        "",
        '[node name="ScoreLabel" type="Label" parent="HUD"]',
        "offset_left = 16.0",
        "offset_top = 12.0",
        "offset_right = 260.0",
        "offset_bottom = 44.0",
        "theme_override_font_sizes/font_size = 24",
        'text = "Score: 0"',
        "",
        '[node name="HealthLabel" type="Label" parent="HUD"]',
        "offset_left = 16.0",
        "offset_top = 44.0",
        "offset_right = 260.0",
        "offset_bottom = 76.0",
        "theme_override_font_sizes/font_size = 20",
        'text = "HP: 3"',
        "",
    ])
    return "\n".join(lines)


class GodotSceneBuilder:
    """Godot 场景构建器

    将场景描述 JSON 转换为 Godot .tscn 文件内容。
    """

    def __init__(self, godot_version: int = 4):
        self.godot_version = godot_version
        self._node_counter = 0
        self._ext_resources: List[Dict[str, str]] = []
        self._sub_resources: List[Dict[str, Any]] = []
        self._ext_res_counter = 0
        self._sub_res_counter = 0
        self._assets: Dict[str, str] = {}
        self._pixel_scale: float = 1.0
        self._project_path: str = ""

    def _sx(self, value: float) -> float:
        """坐标/尺寸 → 像素空间（pixel_scale=1 时原样）。"""
        return float(value) * self._pixel_scale

    def _asset_for_role(self, role: str) -> Optional[str]:
        """role → 已落盘的 res:// 贴图路径；无则 None。"""
        if not role or not self._assets:
            return None
        slot = _ROLE_TO_ASSET_SLOT.get(str(role).lower())
        if not slot:
            return None
        path = self._assets.get(slot)
        if not path:
            return None
        # 只绑定磁盘上真实存在的文件（防 tscn 悬空引用）
        if path.startswith("res://"):
            rel = path[len("res://"):].replace("/", os.sep)
            if self._project_path and not os.path.isfile(os.path.join(self._project_path, rel)):
                return None
        return path

    def _load_player_anim(self) -> Dict[str, Any]:
        """读取 assets/gen/player_anim.json（character_anim / asset_forge 产出）。"""
        if not self._project_path:
            return {}
        path = os.path.join(self._project_path, "assets", "gen", "player_anim.json")
        if not os.path.isfile(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("anims"):
                return data
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("scene_builder.player_anim_load_failed", error=str(e))
        return {}

    def _build_player_animation(self, parent_name: str, role: str) -> List[str]:
        """Player 角色：有序列帧时挂 AnimatedSprite2D（player_controller 查直接子节点）。"""
        if role != "player" or not self._player_anim:
            return []
        anims = self._player_anim.get("anims") or {}
        if not anims:
            return []
        edge = float(self._player_anim.get("frame_edge") or 128)
        if edge <= 0:
            edge = 128.0

        # 注册帧纹理
        frame_tex_ids: Dict[str, str] = {}
        ordered: List[Any] = []
        for anim_name in ("idle", "run", "jump"):
            meta = anims.get(anim_name)
            if not meta:
                continue
            for fr in meta.get("frames") or []:
                path = fr.get("path")
                if not path or path in frame_tex_ids:
                    continue
                if self._project_path:
                    rel = path[len("res://"):].replace("/", os.sep) if path.startswith("res://") else path
                    disk = os.path.join(self._project_path, rel)
                    if not os.path.isfile(disk):
                        continue
                frame_tex_ids[path] = self._add_ext_resource(path, "Texture2D")
                ordered.append((anim_name, path, fr.get("index", 0), meta))

        if not ordered:
            return []

        sf_id = f"SpriteFrames_{parent_name}"
        self._sub_resources.append({
            "type": "SpriteFrames",
            "id": sf_id,
            "properties": {},
        })
        anim_blocks: List[str] = []
        for anim_name in ("idle", "run", "jump"):
            meta = anims.get(anim_name)
            if not meta:
                continue
            frames_arr: List[str] = []
            for fr in meta.get("frames") or []:
                path = fr.get("path")
                tid = frame_tex_ids.get(path)
                if not tid:
                    continue
                frames_arr.append(
                    "{\n"
                    f'"duration": 1.0,\n'
                    f'"texture": ExtResource("{tid}")\n'
                    "}"
                )
            if not frames_arr:
                continue
            loop = "true" if meta.get("loop", True) else "false"
            fps = float(meta.get("fps", 8))
            anim_blocks.append(
                "{\n"
                '"frames": [\n' + ",\n".join(frames_arr) + "\n],\n"
                f'"loop": {loop},\n'
                f'"name": &"{anim_name}",\n'
                f'"speed": {fps}\n'
                "}"
            )
        # SpriteFrames.animations 需写进 sub_resource 属性（组装时会输出）
        for s in self._sub_resources:
            if s["id"] == sf_id:
                s["properties"] = {"animations": "[" + ",\n".join(anim_blocks) + "]"}
                break

        # 显示尺寸对齐实体像素尺寸（player 默认 1 单位 * pixel_scale）
        disp = max(8.0, 1.0 * self._pixel_scale)
        scale = disp / edge
        return [
            f'[node name="AnimatedSprite2D" type="AnimatedSprite2D" parent="{parent_name}"]',
            f'sprites = SubResource("{sf_id}")',
            f"position = Vector2(0, 0)",
            f"scale = Vector2({scale:.4f}, {scale:.4f})",
            "texture_filter = 1",
            'animation = &"idle"',
            'autoplay = "idle"',
            "frame = 0",
        ]

    def _add_ext_resource(self, path: str, res_type: str = "Script") -> str:
        """注册一个外部资源，返回其 ID（如已存在则复用）。"""
        for r in self._ext_resources:
            if r["path"] == path:
                return r["id"]
        self._ext_res_counter += 1
        res_id = str(self._ext_res_counter)
        self._ext_resources.append({"path": path, "type": res_type, "id": res_id})
        return res_id

    def _add_sub_resource(self, res_type: str, properties: Dict[str, Any]) -> str:
        """注册一个子资源，返回其 ID。相同类型+属性的子资源自动去重。"""
        prop_key = json.dumps(properties, sort_keys=True, default=str)
        dedup_key = f"{res_type}:{prop_key}"
        if hasattr(self, '_sub_res_dedup') and dedup_key in self._sub_res_dedup:
            return self._sub_res_dedup[dedup_key]
        if not hasattr(self, '_sub_res_dedup'):
            self._sub_res_dedup = {}
        self._sub_res_counter += 1
        sub_id = f"sub_{self._sub_res_counter}"
        self._sub_resources.append({"type": res_type, "id": sub_id, "properties": properties})
        ref = f"SubResource(\"{sub_id}\")"
        self._sub_res_dedup[dedup_key] = ref
        return ref

    def build_tscn(
        self,
        scene_desc: Dict[str, Any],
        *,
        assets: Optional[Dict[str, str]] = None,
        pixel_scale: float = 1.0,
        project_path: str = "",
    ) -> str:
        """将场景描述转换为 .tscn 文件内容

        Args:
            scene_desc: 场景描述 JSON
            assets: asset_forge 槽位路径 dict（生产路径传入；缺省只出色块）
            pixel_scale: 游戏单位→像素倍率（生产用 DEFAULT_PIXEL_SCALE=32）
            project_path: 项目根目录，用于校验 assets 路径真实存在

        Returns:
            .tscn 文件内容
        """
        self._node_counter = 0
        self._ext_resources = []
        self._sub_resources = []
        self._ext_res_counter = 0
        self._sub_res_counter = 0
        self._sub_res_dedup = {}
        self._assets = dict(assets or {})
        self._player_anim: Dict[str, Any] = {}
        try:
            self._pixel_scale = float(pixel_scale) if pixel_scale else 1.0
        except (TypeError, ValueError):
            self._pixel_scale = 1.0
        if self._pixel_scale <= 0:
            self._pixel_scale = 1.0
        self._project_path = str(project_path or "")
        self._player_anim = self._load_player_anim()

        scene_name = scene_desc.get("scene_name", "GameScene")
        is_2d = self._detect_dimension(scene_desc)

        # 构建节点行（同时收集 ext_resource 和 sub_resource）
        node_lines: List[str] = []

        # 根节点
        root_type = "Node2D" if is_2d else "Node3D"
        node_lines.append(f'[node name="{scene_name}" type="{root_type}"]')
        node_lines.append('')

        # 背景色 / 背景贴图
        camera = scene_desc.get("camera", {})
        bg_color = camera.get("background_color")
        bg_size = camera.get("viewport_size") or [640, 360]
        bg_asset = self._assets.get("background") if is_2d else None
        if is_2d and (bg_color or bg_asset):
            node_lines.extend(self._build_background(bg_color, bg_size, bg_asset=bg_asset))
            node_lines.append('')

        # 相机（生产像素空间下取实体包围盒中心，避免角色落在视口外）
        if camera:
            node_lines.extend(self._build_camera(camera, is_2d, scene_desc))
            node_lines.append('')

        # 光照
        lighting = scene_desc.get("lighting", {})
        if lighting:
            node_lines.extend(self._build_light(lighting, is_2d))
            node_lines.append('')

        # 游戏对象
        for obj in scene_desc.get("game_objects", []):
            node_lines.extend(self._build_game_object(obj, is_2d))
            node_lines.append('')

        # 组装最终输出：header → ext_resource → sub_resource → node
        load_steps = 1 + len(self._ext_resources) + len(self._sub_resources)

        lines = [f'[gd_scene load_steps={load_steps} format=3]', '']

        for r in self._ext_resources:
            lines.append(f'[ext_resource type="{r["type"]}" path="{r["path"]}" id="{r["id"]}"]')
        if self._ext_resources:
            lines.append('')

        for s in self._sub_resources:
            lines.append(f'[sub_resource type="{s["type"]}" id="{s["id"]}"]')
            for k, v in s["properties"].items():
                lines.append(f'{k} = {self._format_value(v)}')
            lines.append('')

        lines.extend(node_lines)

        return "\n".join(lines)

    @staticmethod
    def _component_to_script_name(comp_type: str) -> str:
        """将组件类型转换为 GDScript 文件名（snake_case），去除 Controller 后缀。"""
        import re
        if comp_type.endswith("Controller"):
            comp_type = comp_type[:-len("Controller")]
        s = re.sub(r'(?<!^)(?=[A-Z])', '_', comp_type).lower()
        s = s.replace("__", "_").strip("_")
        return s if s else ""

    # autoload 单例脚本（game_manager.gd 等，project.godot [autoload] 已注册）：
    # 挂到场景节点会产生第二个实例（Esc 被两个实例各处理一次等于没反应），
    # 因此实体级/组件级挂载都跳过它们——场景里留个同名空节点无害。
    _AUTOLOAD_SCRIPTS = {"res://scripts/game_manager.gd"}

    @staticmethod
    def _resolve_script(script_class: str) -> Optional[str]:
        """脚本类名 → res:// 真实路径。

        优先走 godot_templates 注册表（scripts/<sub>/<file>.gd，与 code_generator
        产物一致）；未命中回退旧约定 scripts/{snake}.gd（由 sanitizer/基线检查
        的 ext_resources 项兜底拦截不存在的引用）。
        """
        from src.agents.code_generator.godot_templates import resolve_script_path

        resolved = resolve_script_path(script_class)
        if resolved:
            return None if resolved in GodotSceneBuilder._AUTOLOAD_SCRIPTS else resolved
        snake = GodotSceneBuilder._component_to_script_name(script_class)
        path = f"res://scripts/{snake}.gd" if snake else None
        return None if path in GodotSceneBuilder._AUTOLOAD_SCRIPTS else path

    # 角色 → 节点组。coin/enemy/hazard 模板靠 body.is_in_group("player")
    # 判定收集/伤害，不加组 = 玩法死链（老 scene_to_godot 一直有，新构建器漏了）。
    _ROLE_TO_GROUP: Dict[str, str] = {"player": "player", "enemy": "enemy"}

    @classmethod
    def _node_groups(cls, role: str) -> str:
        """节点头里的 groups=[...] 片段（无组时返回空串）。"""
        group = cls._ROLE_TO_GROUP.get((role or "").lower())
        return f' groups=["{group}"]' if group else ""

    @staticmethod
    def _format_value(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        elif isinstance(value, (int, float)):
            return str(value)
        elif isinstance(value, str):
            if value.startswith("SubResource") or value.startswith("ExtResource"):
                return value
            _UNQUOTED_PREFIXES = ("Color(", "Vector2(", "Vector3(", "Transform3D(")
            if any(value.startswith(p) for p in _UNQUOTED_PREFIXES):
                return value
            return f'"{value}"'
        elif isinstance(value, (list, tuple)):
            if len(value) == 2:
                return f'Vector2({value[0]}, {value[1]})'
            elif len(value) == 3:
                return f'Vector3({value[0]}, {value[1]}, {value[2]})'
            return str(list(value))
        return str(value)

    @staticmethod
    def _resolve_shape_type(comp_type: str, is_2d: bool) -> str:
        if "Box" in comp_type:
            return "RectangleShape2D" if is_2d else "BoxShape3D"
        if "Circle" in comp_type or "Sphere" in comp_type:
            return "CircleShape2D" if is_2d else "SphereShape3D"
        if "Capsule" in comp_type:
            return "CapsuleShape2D" if is_2d else "CapsuleShape3D"
        return "RectangleShape2D" if is_2d else "BoxShape3D"

    def _build_shape_properties(self, comp: Dict[str, Any], is_2d: bool,
                                shape_type: str = "") -> Dict[str, Any]:
        """构建碰撞形状的属性 — 根据形状类型返回正确的属性名。"""
        props = comp.get("properties", {})
        size = props.get("size", [1, 1])
        if isinstance(size, str):
            size = size.strip("[]").split(",")
            size = [float(s.strip()) for s in size]

        # 碰撞体必须与可视尺寸同步缩放（否则「看起来变大但撞不到」）
        w = self._sx(float(size[0])) if len(size) > 0 else 1.0
        h = self._sx(float(size[1])) if len(size) > 1 else 1.0

        if shape_type in ("CircleShape2D", "SphereShape3D"):
            return {"radius": w / 2}
        if shape_type in ("CapsuleShape2D", "CapsuleShape3D"):
            return {"radius": w / 2, "height": h}
        if is_2d:
            return {"size": (w, h)}
        d = self._sx(float(size[2])) if len(size) > 2 else 1.0
        return {"size": (w, h, d)}

    def _detect_dimension(self, scene_desc: Dict[str, Any]) -> bool:
        """检测是 2D 还是 3D 场景"""
        camera = scene_desc.get("camera", {})
        if camera.get("orthographic", False):
            return True
        if camera.get("type", "").endswith("2D"):
            return True

        # 检查游戏对象类型
        for obj in scene_desc.get("game_objects", []):
            obj_type = obj.get("type", "")
            if obj_type in ("Sprite", "Sprite2D", "AnimatedSprite2D", "TileMap"):
                return True
            for comp in obj.get("components", []):
                comp_type = comp.get("type", "")
                if "2D" in comp_type:
                    return True

        return False

    def _build_background(
        self,
        bg_color: Optional[List[float]],
        viewport_size: Optional[List[float]] = None,
        bg_asset: Optional[str] = None,
    ) -> List[str]:
        """构建 2D 背景 — ColorRect；有 background 贴图时叠加 Sprite2D。

        之前的实现使用 MeshInstance2D + StandardMaterial3D + QuadMesh，
        是 Godot 4 渲染管线的非法组合，会导致场景加载失败。
        这里改用 ColorRect：纯 CanvasItem，无 3D 材质依赖。

        注意：ColorRect 的 anchor_* 属性只在父节点是 Control 时生效；
        我们的父是 Node2D，所以 anchor_* 被忽略。
        必须显式给 size：把 viewport 整个铺满。
        """
        r, g, b = (bg_color[0], bg_color[1], bg_color[2]) if bg_color else (0.12, 0.12, 0.14)
        a = (bg_color[3] if bg_color and len(bg_color) > 3 else 1.0) if bg_color else 1.0
        w = float(viewport_size[0]) if viewport_size and len(viewport_size) > 0 else 640.0
        h = float(viewport_size[1]) if viewport_size and len(viewport_size) > 1 else 360.0
        # 像素空间：背景至少覆盖「视口 × 2.5」，防止相机偏移后露出清屏色
        if self._pixel_scale != 1.0:
            w = max(w, 1600.0)
            h = max(h, 900.0)
        half_w, half_h = w / 2.0, h / 2.0
        # 默认 anchor_*=0 让 offset_* 决定矩形位置；
        # 负的 offset_left/top 让矩形覆盖 (-w/2,-h/2)..(w/2,h/2)，中心对齐
        lines = [
            '[node name="Background" type="ColorRect" parent="."]',
            'anchor_left = 0.0',
            'anchor_top = 0.0',
            'anchor_right = 0.0',
            'anchor_bottom = 0.0',
            f'offset_left = {-half_w}',
            f'offset_top = {-half_h}',
            f'offset_right = {half_w}',
            f'offset_bottom = {half_h}',
            f'color = Color({r}, {g}, {b}, {a})',
            'z_index = -100',
            'mouse_filter = 2',
        ]
        if bg_asset:
            tex_id = self._add_ext_resource(bg_asset, "Texture2D")
            native = float(_SLOT_NATIVE_SIZE.get("background", 340))
            # 贴图铺满背景框：scale = 显示尺寸 / 原生尺寸
            scale_x = w / native
            scale_y = h / (native * 768.0 / 1360.0)
            lines.extend([
                '[node name="BGArt" type="Sprite2D" parent="Background"]',
                f'texture = ExtResource("{tex_id}")',
                'centered = true',
                'z_index = -99',
                f'position = Vector2({half_w}, {half_h})',
                f'scale = Vector2({scale_x:.4f}, {scale_y:.4f})',
                'texture_filter = 1',
            ])
        return lines

    def _entity_centroid_2d(self, scene_desc: Dict[str, Any]) -> Tuple[float, float]:
        """2D 实体位置包围盒中心（已乘 pixel_scale）；无实体时回原点。"""
        xs: List[float] = []
        ys: List[float] = []
        for obj in scene_desc.get("game_objects", []) or []:
            pos = obj.get("position") or [0, 0, 0]
            try:
                xs.append(self._sx(float(pos[0])))
                ys.append(self._sx(float(pos[1])))
            except (TypeError, ValueError, IndexError):
                continue
        if not xs:
            return 0.0, 0.0
        return sum(xs) / len(xs), sum(ys) / len(ys)

    def _build_camera(
        self, camera: Dict[str, Any], is_2d: bool, scene_desc: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """构建相机节点"""
        self._node_counter += 1
        camera_type = "Camera2D" if is_2d else "Camera3D"
        pos = camera.get("position", [0, 0, 5])

        lines = [
            f'[node name="Camera" type="{camera_type}" parent="."]',
        ]

        if is_2d:
            if self._pixel_scale != 1.0:
                # 像素空间：1 world unit ≈ 1 pixel；zoom=1 才能让实体尺寸与视口匹配。
                # 相机对准实体中心，避免 IR 小坐标 + 大 zoom 导致「画面几乎全空」。
                cx, cy = self._entity_centroid_2d(scene_desc or {})
                lines.append("zoom = Vector2(1.0, 1.0)")
                lines.append(f"position = Vector2({cx:.2f}, {cy:.2f})")
            else:
                ortho_size = camera.get("orthographic_size", 5)
                zoom_val = 1.0 / max(ortho_size, 0.1)
                zoom_val = max(0.3, min(zoom_val, 2.0))
                lines.append(f'zoom = Vector2({zoom_val}, {zoom_val})')
                lines.append(f'position = Vector2({pos[0]}, {pos[1]})')
        else:
            px, py, pz = self._sx(pos[0]), self._sx(pos[1]), self._sx(pos[2])
            lines.append(
                f'transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, {px}, {py}, {pz})'
            )

        return lines

    def _build_light(self, lighting: Dict[str, Any], is_2d: bool) -> List[str]:
        """构建光照节点"""
        light_type = lighting.get("type", "directional")
        intensity = lighting.get("intensity", 1.0)
        rotation = lighting.get("rotation", [0, 0, 0])

        if is_2d:
            lines = [
                f'[node name="Light" type="DirectionalLight2D" parent="."]',
                f'energy = {intensity}',
            ]
        else:
            godot_light_type = "DirectionalLight3D" if light_type == "directional" else "OmniLight3D"
            lines = [
                f'[node name="Light" type="{godot_light_type}" parent="."]',
                f'light_energy = {intensity}',
                f'rotation_degrees = Vector3({rotation[0]}, {rotation[1]}, {rotation[2]})',
            ]

        return lines

    def _build_game_object(self, obj: Dict[str, Any], is_2d: bool) -> List[str]:
        """构建游戏对象节点"""
        name = obj.get("name", f"Object_{self._node_counter}")
        self._node_counter += 1

        # 确定节点类型
        obj_type = obj.get("type", "")
        role = obj.get("role", "")
        node_type = self._resolve_node_type(obj_type, role, is_2d)

        # 位置/旋转/缩放（生产像素空间）
        raw_pos = obj.get("position", [0, 0, 0])
        raw_scale = obj.get("scale", [1, 1, 1])
        pos = [self._sx(raw_pos[0]) if len(raw_pos) > 0 else 0.0,
               self._sx(raw_pos[1]) if len(raw_pos) > 1 else 0.0,
               self._sx(raw_pos[2]) if len(raw_pos) > 2 else 0.0]
        rotation = obj.get("rotation", [0, 0, 0])
        scale = [self._sx(raw_scale[0]) if len(raw_scale) > 0 else 1.0,
                 self._sx(raw_scale[1]) if len(raw_scale) > 1 else 1.0,
                 self._sx(raw_scale[2]) if len(raw_scale) > 2 else 1.0]
        # 不缩放时保持与改动前一致的原始数值形态（避免 .tscn 全量漂移）
        if self._pixel_scale == 1.0:
            pos = list(raw_pos) if isinstance(raw_pos, (list, tuple)) else [0, 0, 0]
            scale = list(raw_scale) if isinstance(raw_scale, (list, tuple)) else [1, 1, 1]
            while len(pos) < 3:
                pos.append(0)
            while len(scale) < 3:
                scale.append(1)

        lines = [
            f'[node name="{name}" type="{node_type}" parent="."{self._node_groups(role)}]',
        ]

        # 变换 — Node 类型不支持 position/transform 属性
        # 注意：不在父节点上设置 scale，因为子节点（CollisionShape/Mesh）已自带正确尺寸。
        # 若父节点有 scale，子节点的尺寸会被二次放大，导致碰撞体和视觉变大 N倍。
        _NO_TRANSFORM_TYPES = {"Node"}
        if node_type not in _NO_TRANSFORM_TYPES:
            if is_2d:
                lines.append(f'position = Vector2({pos[0]}, {pos[1]})')
                if rotation[2] != 0:
                    lines.append(f'rotation_degrees = {rotation[2]}')
            else:
                lines.append(f'transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, {pos[0]}, {pos[1]}, {pos[2]})')

        # 脚本组件：直接挂载到当前节点
        _IGNORED_COMPONENTS = {"rigidbody2d", "rigidbody", "rigidbody3d",
                                "charactercontroller", "transform", "audio_source",
                                "mesh_renderer", "mesh_filter", "sprite_renderer",
                                "characterbody2d", "characterbody3d", "staticbody2d",
                                "staticbody3d", "area2d", "area3d", "rigidbody2d",
                                "camera2d", "camera3d", "node2d", "node3d", "node",
                                "collisionShape2d", "collisionshape3d", "sprite2d",
                                "animatedsprite2d", "tilemap", "canvlasayer",
                                "directionallight2d", "directionallight3d",
                                "pointlight2d", "pointlight3d", "label"}
        for comp in obj.get("components", []):
            comp_type = comp.get("type", "")
            if not comp_type:
                continue
            if "Collider" in comp_type or "Collision" in comp_type:
                continue
            if comp_type.lower() in _IGNORED_COMPONENTS:
                continue
            script_path = self._resolve_script(comp_type)
            if script_path:
                res_id = self._add_ext_resource(script_path, "Script")
                lines.append(f'script = ExtResource("{res_id}")')
                break

        # 实体级 script 字段（SceneIR entities[].script，如 "PlayerController"）：
        # 组件没挂上时按类名解析补挂，保证"场景声明了脚本就一定挂载"。
        if not any(l.startswith("script = ExtResource") for l in lines):
            entity_script = obj.get("script")
            if entity_script:
                script_path = self._resolve_script(str(entity_script))
                if script_path:
                    res_id = self._add_ext_resource(script_path, "Script")
                    lines.append(f'script = ExtResource("{res_id}")')

        # 碰撞形状：作为子节点（尺寸随 pixel_scale）
        for comp in obj.get("components", []):
            comp_type = comp.get("type", "")
            if "Collider" in comp_type or "Collision" in comp_type:
                shape_lines = self._build_collision_shape(comp, name, is_2d)
                lines.extend(shape_lines)

        # 可视化：有 color 时建 Mesh；有贴图时再叠 Sprite2D / AnimatedSprite2D
        color = obj.get("color")
        tex_path = self._asset_for_role(role) if is_2d else None
        has_anim = False
        if is_2d and (color or tex_path) and node_type not in _NO_TRANSFORM_TYPES:
            lines.extend(self._build_visual_node(name, color, scale, is_2d, tex_path=tex_path, role=role))
        if is_2d and role == "player":
            anim_lines = self._build_player_animation(name, role)
            if anim_lines:
                # 有序列帧时去掉本实体下的静态 Sprite，避免双重视觉叠在一起
                lines = self._drop_child_sprite_nodes(lines, name)
                lines.extend(anim_lines)

        return lines

    @staticmethod
    def _drop_child_sprite_nodes(lines: List[str], parent_name: str) -> List[str]:
        """删掉 parent_name 下的静态 Sprite 子节点块（有动画时避免叠画）。"""
        needle = f'[node name="Sprite" type="Sprite2D" parent="{parent_name}"]'
        out: List[str] = []
        i = 0
        while i < len(lines):
            if lines[i] == needle:
                i += 1
                while i < len(lines) and not lines[i].startswith("[node "):
                    i += 1
                continue
            out.append(lines[i])
            i += 1
        return out

    def _build_visual_node(
        self,
        parent_name: str,
        color: Optional[List[float]],
        scale: List[float],
        is_2d: bool,
        tex_path: Optional[str] = None,
        role: str = "",
    ) -> List[str]:
        """构建可视化子节点。

        - 2D：ColorRect 色块兜底；有贴图时 ColorRect 透明 + Sprite2D 精灵
        - 3D：MeshInstance3D + BoxMesh（合法 3D 用法）
        """
        if is_2d:
            w = abs(float(scale[0])) if len(scale) > 0 else 1.0
            h = abs(float(scale[1])) if len(scale) > 1 else 1.0
            if w < 0.05:
                w = 0.05
            if h < 0.05:
                h = 0.05

            rgb = [0.8, 0.8, 0.8, 1.0]
            if color:
                rgb = [
                    float(color[0]) if len(color) > 0 else 0.8,
                    float(color[1]) if len(color) > 1 else 0.8,
                    float(color[2]) if len(color) > 2 else 0.8,
                    float(color[3]) if len(color) > 3 else 1.0,
                ]
            r, g, b, a = rgb
            # 有贴图时色块透明，避免双重视觉叠在一起
            if tex_path:
                a = 0.0
            lines = [
                f'[node name="Mesh" type="ColorRect" parent="{parent_name}"]',
                'anchor_left = 0.0',
                'anchor_top = 0.0',
                'anchor_right = 0.0',
                'anchor_bottom = 0.0',
                f'offset_left = -{w / 2}',
                f'offset_top = -{h / 2}',
                f'offset_right = {w / 2}',
                f'offset_bottom = {h / 2}',
                f'color = Color({r}, {g}, {b}, {a})',
                'mouse_filter = 2',
            ]
            if tex_path:
                tex_id = self._add_ext_resource(tex_path, "Texture2D")
                slot = _ROLE_TO_ASSET_SLOT.get((role or "").lower(), "player")
                native = float(_SLOT_NATIVE_SIZE.get(slot, 32))
                # 显示尺寸对齐 ColorRect；Sprite2D 默认 centered，原点在实体中心
                disp = max(w, h)
                sprite_scale = disp / native if native > 0 else 1.0
                lines.extend([
                    f'[node name="Sprite" type="Sprite2D" parent="{parent_name}"]',
                    f'texture = ExtResource("{tex_id}")',
                    'centered = true',
                    'position = Vector2(0, 0)',
                    f'scale = Vector2({sprite_scale:.4f}, {sprite_scale:.4f})',
                    'texture_filter = 1',
                ])
            return lines
        else:
            sx = abs(float(scale[0])) if len(scale) > 0 else 1.0
            sy = abs(float(scale[1])) if len(scale) > 1 else 1.0
            sz = abs(float(scale[2])) if len(scale) > 2 else 1.0
            if color:
                cr, cg, cb = color[0], color[1], color[2]
                ca = color[3] if len(color) > 3 else 1.0
            else:
                cr, cg, cb, ca = 0.8, 0.8, 0.8, 1.0
            mat_ref = self._add_sub_resource("StandardMaterial3D", {
                "albedo_color": f"Color({cr}, {cg}, {cb}, {ca})",
            })
            mesh_props = {
                "size": f"Vector3({sx}, {sy}, {sz})",
                "material": mat_ref,
            }
            mesh_ref = self._add_sub_resource("BoxMesh", mesh_props)
            return [
                f'[node name="Mesh" type="MeshInstance3D" parent="{parent_name}"]',
                f'mesh = {mesh_ref}',
            ]

    def _resolve_node_type(self, obj_type: str, role: str, is_2d: bool) -> str:
        """解析节点类型"""
        # 优先使用角色映射
        if role and role.lower() in ROLE_TO_GODOT_TYPE:
            return ROLE_TO_GODOT_TYPE[role.lower()]

        # 使用类型映射
        if obj_type in PRIMITIVE_TO_GODOT:
            return PRIMITIVE_TO_GODOT[obj_type]

        # 类型名称直接匹配
        type_lower = obj_type.lower()
        if "2d" in type_lower:
            return obj_type
        if "3d" in type_lower:
            return obj_type

        # 默认
        if is_2d:
            return "Node2D"
        return "Node3D"

    def _build_collision_shape(self, comp: Dict[str, Any], parent_name: str, is_2d: bool) -> List[str]:
        """构建碰撞形状节点（作为 parent_name 的子节点）。"""
        comp_type = comp.get("type", "")
        shape_type = self._resolve_shape_type(comp_type, is_2d)
        props = self._build_shape_properties(comp, is_2d, shape_type)
        shape_ref = self._add_sub_resource(shape_type, props)

        collision_type = "CollisionShape2D" if is_2d else "CollisionShape3D"
        lines = [
            f'[node name="CollisionShape" type="{collision_type}" parent="{parent_name}"]',
            f'shape = {shape_ref}',
        ]
        return lines
