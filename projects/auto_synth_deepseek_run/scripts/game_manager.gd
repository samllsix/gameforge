extends Node2D

const DROP_SCRIPT := preload("res://scripts/material_drop.gd")
const SPEC_DATA := preload("res://scripts/spec_data.gd")

var spec: Dictionary = {}
var _stages_map: Dictionary = {}
var _materials_map: Dictionary = {}
var _game_over: bool = false

@onready var hero: CharacterBody2D = $Hero
@onready var spawner: Node2D = $WaveSpawner
@onready var inventory: Node = $InventorySynth
@onready var fusion: Node = $FusionController
@onready var enemies_root: Node2D = $Enemies
@onready var drops_root: Node2D = $Drops
@onready var projectiles_root: Node2D = $Projectiles
@onready var hud_layer: CanvasLayer = $HUD
@onready var bg_sprite: Sprite2D = $Background
@onready var ground_sprite: Sprite2D = $Ground

var _title_label: Label
var _wave_label: Label
var _stage_label: Label
var _hp_bar: ProgressBar
var _hp_text: Label
var _mat_box: HBoxContainer
var _fuse_box: VBoxContainer
var _banner_label: Label
var _end_panel: PanelContainer
var _end_label: Label


func _ready() -> void:
	spec = _load_game_spec()
	_index_spec()
	_ensure_scene_textures()
	_build_hud()
	_start_run()


func _load_game_spec() -> Dictionary:
	var raw: String = str(SPEC_DATA.SPEC_JSON)
	var parsed = JSON.parse_string(raw)
	if parsed is Dictionary:
		return parsed
	return {}


func _index_spec() -> void:
	_stages_map.clear()
	for st in spec.get("stages", []):
		if st is Dictionary and st.has("id"):
			_stages_map[str(st["id"])] = st
	_materials_map.clear()
	for m in spec.get("materials", []):
		if m is Dictionary and m.has("id"):
			_materials_map[str(m["id"])] = m


func _ensure_scene_textures() -> void:
	var assets: Dictionary = spec.get("assets", {})
	if bg_sprite != null and bg_sprite.texture == null:
		var bg_tex: Texture2D = hero.load_texture_safe(str(assets.get("background", "res://assets/gen/background.png")))
		if bg_tex != null:
			bg_sprite.texture = bg_tex
	if ground_sprite != null and ground_sprite.texture == null:
		var g_tex: Texture2D = hero.load_texture_safe(str(assets.get("ground", "res://assets/gen/ground.png")))
		if g_tex != null:
			ground_sprite.texture = g_tex


func _start_run() -> void:
	_game_over = false
	for child in enemies_root.get_children():
		child.queue_free()
	for child in drops_root.get_children():
		child.queue_free()
	for child in projectiles_root.get_children():
		child.queue_free()
	if _end_panel != null:
		_end_panel.visible = false

	hero.global_position = Vector2(640.0, 420.0)
	var hero_cfg: Dictionary = spec.get("hero", {})
	var init_id := str(hero_cfg.get("initial_stage_id", ""))
	var init_stage: Dictionary = _stages_map.get(init_id, _stages_map.values()[0] if not _stages_map.is_empty() else {})
	var assets_dict: Dictionary = spec.get("assets", {}) if spec.get("assets") is Dictionary else {}
	var fx_path := str(assets_dict.get("fx_synth", "res://assets/gen/fx_synth.png"))

	if not hero.hp_changed.is_connected(_on_hero_hp_changed):
		hero.hp_changed.connect(_on_hero_hp_changed)
	if not hero.stage_changed.is_connected(_on_hero_stage_changed):
		hero.stage_changed.connect(_on_hero_stage_changed)
	if not hero.died.is_connected(_on_hero_died):
		hero.died.connect(_on_hero_died)

	if not inventory.inventory_changed.is_connected(_on_inventory_changed):
		inventory.inventory_changed.connect(_on_inventory_changed)
	if not fusion.stage_evolved.is_connected(_on_stage_evolved):
		fusion.stage_evolved.connect(_on_stage_evolved)

	if not spawner.wave_started.is_connected(_on_wave_started):
		spawner.wave_started.connect(_on_wave_started)
	if not spawner.all_waves_cleared.is_connected(_on_all_waves_cleared):
		spawner.all_waves_cleared.connect(_on_all_waves_cleared)
	if not spawner.enemy_dropped_material.is_connected(_on_enemy_dropped_material):
		spawner.enemy_dropped_material.connect(_on_enemy_dropped_material)

	hero.setup(init_stage, projectiles_root, fx_path)
	inventory.setup(spec.get("materials", []), spec.get("fusion_tree", []))
	fusion.setup(inventory, hero, spec.get("stages", []))
	spawner.setup(spec.get("waves", []), spec.get("enemies", []), hero, enemies_root)
	_refresh_fusion_buttons()


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("restart"):
		_start_run()
		return
	if _game_over:
		return
	if event.is_action_pressed("fuse_1"):
		fusion.try_fuse_index(0)
	elif event.is_action_pressed("fuse_2"):
		fusion.try_fuse_index(1)
	elif event.is_action_pressed("fuse_3"):
		fusion.try_fuse_index(2)


func _on_enemy_dropped_material(material_id: String, world_pos: Vector2) -> void:
	var mat_meta: Dictionary = _materials_map.get(material_id, {})
	var drop := Area2D.new()
	drop.set_script(DROP_SCRIPT)
	drop.global_position = world_pos
	drops_root.add_child(drop)
	drop.setup(material_id, str(mat_meta.get("texture", "")), hero)
	drop.collected.connect(func(mid: String) -> void:
		inventory.add_material(mid, 1)
	)


func _on_hero_hp_changed(cur: float, max_val: float) -> void:
	if _hp_bar != null:
		_hp_bar.max_value = maxf(1.0, max_val)
		_hp_bar.value = cur
	if _hp_text != null:
		_hp_text.text = "HP %d / %d" % [int(cur), int(max_val)]


func _on_hero_stage_changed(stage_data: Dictionary) -> void:
	if _stage_label != null:
		_stage_label.text = "%s  [ATK %d · %s]" % [
			str(stage_data.get("name_zh", "一阶")),
			int(stage_data.get("damage", 20)),
			str(stage_data.get("attack_mode", "melee")).to_upper(),
		]
	_refresh_fusion_buttons()


func _on_stage_evolved(_old_id: String, new_stage: Dictionary, _rule: Dictionary) -> void:
	_show_banner("进化完成 → %s" % str(new_stage.get("name_zh", "")))
	_refresh_fusion_buttons()


func _on_inventory_changed(_counts: Dictionary) -> void:
	_refresh_materials_hud()
	_refresh_fusion_buttons()


func _on_wave_started(wave_num: int, total: int) -> void:
	if _wave_label != null:
		_wave_label.text = "波次 %d / %d" % [wave_num, total]
	_show_banner("第 %d 波怪潮来袭！" % wave_num)


func _on_all_waves_cleared() -> void:
	_game_over = true
	_show_end_panel("胜利！全部怪潮已击退", Color(0.28, 0.96, 0.56))


func _on_hero_died() -> void:
	_game_over = true
	spawner.stop()
	_show_end_panel("战败！按 R 或点击按钮重开", Color(0.98, 0.36, 0.4))


func _show_banner(text: String) -> void:
	if _banner_label == null:
		return
	_banner_label.text = text
	_banner_label.modulate = Color(1, 1, 1, 1)
	var tw := _banner_label.create_tween()
	tw.tween_interval(1.4)
	tw.tween_property(_banner_label, "modulate:a", 0.0, 0.45)


func _show_end_panel(msg: String, accent: Color) -> void:
	if _end_panel == null or _end_label == null:
		return
	_end_label.text = msg
	_end_label.add_theme_color_override("font_color", accent)
	_end_panel.visible = true


func _build_hud() -> void:
	for child in hud_layer.get_children():
		child.queue_free()

	var root := Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hud_layer.add_child(root)

	# 顶部信息条
	var top := PanelContainer.new()
	top.position = Vector2(18, 14)
	top.size = Vector2(1244, 62)
	root.add_child(top)

	var top_row := HBoxContainer.new()
	top_row.add_theme_constant_override("separation", 20)
	top.add_child(top_row)

	_title_label = Label.new()
	_title_label.text = str(spec.get("title", "自动阻击合成"))
	top_row.add_child(_title_label)

	_wave_label = Label.new()
	_wave_label.text = "波次 1"
	top_row.add_child(_wave_label)

	_stage_label = Label.new()
	_stage_label.text = "一阶"
	top_row.add_child(_stage_label)

	_hp_bar = ProgressBar.new()
	_hp_bar.custom_minimum_size = Vector2(220, 22)
	_hp_bar.show_percentage = false
	top_row.add_child(_hp_bar)

	_hp_text = Label.new()
	_hp_text.text = "HP"
	top_row.add_child(_hp_text)

	# 中央提示条
	_banner_label = Label.new()
	_banner_label.position = Vector2(360, 92)
	_banner_label.size = Vector2(560, 36)
	_banner_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_banner_label.modulate = Color(1, 0.85, 0.35, 0)
	root.add_child(_banner_label)

	# 左下材料栏
	var mat_panel := PanelContainer.new()
	mat_panel.position = Vector2(18, 636)
	mat_panel.size = Vector2(560, 68)
	root.add_child(mat_panel)

	_mat_box = HBoxContainer.new()
	_mat_box.add_theme_constant_override("separation", 14)
	mat_panel.add_child(_mat_box)

	# 右下合成进化栏
	var fuse_panel := PanelContainer.new()
	fuse_panel.position = Vector2(760, 520)
	fuse_panel.size = Vector2(502, 184)
	root.add_child(fuse_panel)

	_fuse_box = VBoxContainer.new()
	_fuse_box.add_theme_constant_override("separation", 6)
	fuse_panel.add_child(_fuse_box)

	# 胜负弹窗
	_end_panel = PanelContainer.new()
	_end_panel.position = Vector2(420, 260)
	_end_panel.size = Vector2(440, 150)
	_end_panel.visible = false
	root.add_child(_end_panel)

	var end_v := VBoxContainer.new()
	end_v.alignment = BoxContainer.ALIGNMENT_CENTER
	end_v.add_theme_constant_override("separation", 16)
	_end_panel.add_child(end_v)

	_end_label = Label.new()
	_end_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	end_v.add_child(_end_label)

	var retry := Button.new()
	retry.text = "重新开始 (R)"
	retry.pressed.connect(_start_run)
	end_v.add_child(retry)


func _refresh_materials_hud() -> void:
	if _mat_box == null:
		return
	for child in _mat_box.get_children():
		child.queue_free()
	for m in spec.get("materials", []):
		if not (m is Dictionary):
			continue
		var mid := str(m.get("id", ""))
		var item := HBoxContainer.new()
		var icon := TextureRect.new()
		icon.custom_minimum_size = Vector2(32, 32)
		icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		icon.texture = hero.load_texture_safe(str(m.get("texture", "")))
		item.add_child(icon)
		var lbl := Label.new()
		lbl.text = "%s ×%d" % [str(m.get("name_zh", mid)), int(inventory.counts.get(mid, 0))]
		item.add_child(lbl)
		_mat_box.add_child(item)


func _refresh_fusion_buttons() -> void:
	if _fuse_box == null:
		return
	for child in _fuse_box.get_children():
		child.queue_free()
	var header := Label.new()
	header.text = "材料合成变身（点击或按 1/2/3，不同材料→不同形态）"
	_fuse_box.add_child(header)

	var rules: Array = fusion.available_rules()
	if rules.is_empty():
		var max_lbl := Label.new()
		max_lbl.text = "已达最高进化形态！"
		_fuse_box.add_child(max_lbl)
		return

	for idx in range(rules.size()):
		var rule: Dictionary = rules[idx]
		var target_id := str(rule.get("to_stage", ""))
		var target_stage: Dictionary = _stages_map.get(target_id, {})
		var req: Dictionary = inventory.required_counts(rule)
		var req_parts: Array = []
		for mid in req.keys():
			var mat_entry: Dictionary = _materials_map.get(mid, {}) if _materials_map.get(mid) is Dictionary else {}
			var m_name := str(mat_entry.get("name_zh", mid))
			req_parts.append("%s %d/%d" % [m_name, int(inventory.counts.get(mid, 0)), int(req[mid])])
		var ready: bool = bool(inventory.can_fuse(rule))
		var btn := Button.new()
		var key_hint := "[%d] " % (idx + 1) if idx < 3 else ""
		btn.text = "%s%s  (%s)" % [
			key_hint,
			str(target_stage.get("name_zh", target_id)),
			" + ".join(req_parts),
		]
		btn.disabled = not ready
		var rule_copy := rule.duplicate(true)
		btn.pressed.connect(func() -> void:
			fusion.try_fuse_rule(rule_copy)
		)
		_fuse_box.add_child(btn)
