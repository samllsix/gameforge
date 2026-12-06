extends CharacterBody2D

signal hp_changed(current_hp: float, max_hp: float)
signal stage_changed(stage_data: Dictionary)
signal died

var stage_id: String = ""
var stage_data: Dictionary = {}
var attack_mode: String = "melee"
var damage: float = 22.0
var attack_range: float = 105.0
var attack_cooldown: float = 0.68
var max_hp: float = 140.0
var current_hp: float = 140.0
var move_speed: float = 195.0
var base_scale: float = 1.0
var fx_texture_path: String = "res://assets/gen/fx_synth.png"

var _attack_timer: float = 0.0
var _hurt_flash: float = 0.0
var _lunge_offset: Vector2 = Vector2.ZERO
var _is_dead: bool = false
var _projectiles_parent: Node2D = null

@onready var sprite: Sprite2D = $Sprite2D


static func load_texture_safe(res_path: String) -> Texture2D:
	if res_path.is_empty():
		return null
	if ResourceLoader.exists(res_path):
		var loaded := ResourceLoader.load(res_path)
		if loaded is Texture2D:
			return loaded
	return null


func setup(initial_stage: Dictionary, projectiles_parent: Node2D, fx_path: String = "") -> void:
	_projectiles_parent = projectiles_parent
	if not fx_path.is_empty():
		fx_texture_path = fx_path
	_is_dead = false
	apply_stage(initial_stage, false)
	current_hp = max_hp
	hp_changed.emit(current_hp, max_hp)


func apply_stage(new_stage: Dictionary, play_fx: bool = true) -> void:
	stage_data = new_stage.duplicate(true)
	stage_id = str(new_stage.get("id", "stage_1"))
	attack_mode = str(new_stage.get("attack_mode", "melee"))
	damage = float(new_stage.get("damage", 22.0))
	attack_range = float(new_stage.get("attack_range", 105.0))
	attack_cooldown = maxf(0.18, float(new_stage.get("attack_cooldown", 0.68)))
	var old_max := max_hp
	max_hp = maxf(40.0, float(new_stage.get("max_hp", 140.0)))
	move_speed = maxf(90.0, float(new_stage.get("move_speed", 195.0)))
	base_scale = maxf(0.75, float(new_stage.get("scale", 1.0)))

	if play_fx:
		current_hp = minf(max_hp, current_hp + maxf(25.0, (max_hp - old_max) + max_hp * 0.25))
	else:
		current_hp = max_hp

	var tex_path := str(new_stage.get("texture", ""))
	if sprite != null:
		var tex := load_texture_safe(tex_path)
		if tex != null:
			sprite.texture = tex
		sprite.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
		sprite.scale = Vector2(base_scale, base_scale)

	if play_fx:
		_spawn_synth_fx()

	hp_changed.emit(current_hp, max_hp)
	stage_changed.emit(stage_data)


func _physics_process(delta: float) -> void:
	if _is_dead:
		return

	_attack_timer = maxf(0.0, _attack_timer - delta)
	_lunge_offset = _lunge_offset.lerp(Vector2.ZERO, minf(1.0, delta * 14.0))
	if sprite != null:
		sprite.position = _lunge_offset
		if _hurt_flash > 0.0:
			_hurt_flash = maxf(0.0, _hurt_flash - delta)
			sprite.modulate = Color(1.0, 0.35, 0.35, 1.0) if _hurt_flash > 0.0 else Color.WHITE

	# 玩家轻度微调移动（不按键时 100% 自动寻敌作战）
	var manual_dir := Input.get_vector("move_left", "move_right", "move_up", "move_down")
	var target := _find_nearest_enemy()

	if manual_dir.length() > 0.1:
		velocity = manual_dir.normalized() * move_speed
	elif target != null:
		var to_target := target.global_position - global_position
		var dist := to_target.length()
		var desired_dist := attack_range * (0.78 if attack_mode == "ranged" else 0.72)
		if dist > desired_dist:
			velocity = to_target.normalized() * move_speed
		elif attack_mode == "ranged" and dist < attack_range * 0.42:
			velocity = -to_target.normalized() * (move_speed * 0.65)
		else:
			velocity = velocity.lerp(Vector2.ZERO, minf(1.0, delta * 10.0))
	else:
		# 无怪时巡逻回竞技场中央
		var center := Vector2(640.0, 410.0)
		var to_center := center - global_position
		velocity = to_center.normalized() * (move_speed * 0.55) if to_center.length() > 32.0 else Vector2.ZERO

	move_and_slide()
	global_position.x = clampf(global_position.x, 80.0, 1200.0)
	global_position.y = clampf(global_position.y, 200.0, 620.0)

	if target != null:
		var dir := target.global_position - global_position
		if sprite != null and absf(dir.x) > 4.0:
			sprite.flip_h = dir.x < 0.0
		if dir.length() <= attack_range and _attack_timer <= 0.0:
			_perform_attack(target)
			_attack_timer = attack_cooldown


func _find_nearest_enemy() -> Node2D:
	var enemies := get_tree().get_nodes_in_group("enemies")
	var best: Node2D = null
	var best_dist := INF
	for node in enemies:
		if not (node is Node2D) or not is_instance_valid(node):
			continue
		if node.has_method("is_alive") and not node.is_alive():
			continue
		var d := global_position.distance_to(node.global_position)
		if d < best_dist:
			best_dist = d
			best = node
	return best


func _perform_attack(target: Node2D) -> void:
	var dir := (target.global_position - global_position).normalized()
	if dir.length() < 0.01:
		dir = Vector2.RIGHT
	var recipe_dict: Dictionary = stage_data.get("sprite_recipe", {}) if stage_data.get("sprite_recipe") is Dictionary else {}
	var rim_hex := str(recipe_dict.get("rim_hex", "#ff8c2b"))
	var accent_color := Color.html(rim_hex) if rim_hex.begins_with("#") else Color(1.0, 0.55, 0.2)

	if attack_mode == "ranged":
		_spawn_projectile(dir, accent_color)
		_lunge_offset = -dir * 6.0
	elif attack_mode == "shield":
		_spawn_ring_pulse(attack_range, accent_color)
		for node in get_tree().get_nodes_in_group("enemies"):
			if node is Node2D and is_instance_valid(node):
				var enemy_node: Node2D = node as Node2D
				var d: float = global_position.distance_to(enemy_node.global_position)
				if d <= attack_range + 22.0 and enemy_node.has_method("take_damage"):
					var push: Vector2 = (enemy_node.global_position - global_position).normalized() * 65.0
					enemy_node.take_damage(damage, push)
	else:
		_lunge_offset = dir * 16.0
		_spawn_slash_arc(dir, accent_color)
		var hit_any := false
		for node in get_tree().get_nodes_in_group("enemies"):
			if node is Node2D and is_instance_valid(node):
				var d := global_position.distance_to(node.global_position)
				if d <= attack_range + 28.0 and node.has_method("take_damage"):
					node.take_damage(damage, dir * 32.0)
					hit_any = true
		if not hit_any and target.has_method("take_damage"):
			target.take_damage(damage, dir * 32.0)


func _spawn_slash_arc(dir: Vector2, color: Color) -> void:
	var arc := Polygon2D.new()
	var pts := PackedVector2Array()
	var base_angle := dir.angle()
	pts.append(Vector2.ZERO)
	for i in range(7):
		var a := base_angle - 0.75 + (1.5 * float(i) / 6.0)
		pts.append(Vector2(cos(a), sin(a)) * (attack_range * 0.72))
	arc.polygon = pts
	arc.color = Color(color.r, color.g, color.b, 0.55)
	arc.global_position = global_position
	var host: Node = _projectiles_parent if _projectiles_parent != null else get_parent()
	host.add_child(arc)
	var tw := arc.create_tween()
	tw.tween_property(arc, "modulate:a", 0.0, 0.18)
	tw.tween_callback(arc.queue_free)


func _spawn_ring_pulse(radius: float, color: Color) -> void:
	var ring := Polygon2D.new()
	var pts := PackedVector2Array()
	for i in range(18):
		var a := TAU * float(i) / 18.0
		pts.append(Vector2(cos(a), sin(a)) * radius)
	ring.polygon = pts
	ring.color = Color(color.r, color.g, color.b, 0.35)
	ring.global_position = global_position
	ring.scale = Vector2(0.3, 0.3)
	var host: Node = _projectiles_parent if _projectiles_parent != null else get_parent()
	host.add_child(ring)
	var tw := ring.create_tween()
	tw.set_parallel(true)
	tw.tween_property(ring, "scale", Vector2(1.05, 1.05), 0.24)
	tw.tween_property(ring, "modulate:a", 0.0, 0.24)
	tw.chain().tween_callback(ring.queue_free)


func _spawn_projectile(dir: Vector2, color: Color) -> void:
	var bolt := Node2D.new()
	bolt.global_position = global_position + dir * 24.0
	var poly := Polygon2D.new()
	poly.polygon = PackedVector2Array([
		Vector2(-10, -4), Vector2(12, 0), Vector2(-10, 4), Vector2(-6, 0)
	])
	poly.color = color
	bolt.add_child(poly)
	bolt.rotation = dir.angle()
	var host: Node = _projectiles_parent if _projectiles_parent != null else get_parent()
	host.add_child(bolt)

	var speed := 480.0
	var dmg := damage
	var life := 0.9
	var state := {"t": 0.0}
	# 用 Timer 驱动弹幕飞行与命中，零额外脚本依赖
	var ticker := Timer.new()
	ticker.wait_time = 0.02
	ticker.autostart = true
	bolt.add_child(ticker)
	ticker.timeout.connect(func() -> void:
		if not is_instance_valid(bolt):
			return
		var dt := 0.02
		state["t"] = float(state["t"]) + dt
		bolt.global_position += dir * speed * dt
		for node in get_tree().get_nodes_in_group("enemies"):
			if node is Node2D and is_instance_valid(node):
				if node.global_position.distance_to(bolt.global_position) <= 32.0:
					if node.has_method("take_damage"):
						node.take_damage(dmg, dir * 24.0)
					bolt.queue_free()
					return
		if float(state["t"]) >= life:
			bolt.queue_free()
	)


func _spawn_synth_fx() -> void:
	var fx := Sprite2D.new()
	var tex := load_texture_safe(fx_texture_path)
	if tex != null:
		fx.texture = tex
	fx.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	fx.global_position = global_position
	fx.scale = Vector2(0.5, 0.5)
	var host: Node = _projectiles_parent if _projectiles_parent != null else get_parent()
	host.add_child(fx)
	var tw := fx.create_tween()
	tw.set_parallel(true)
	tw.tween_property(fx, "scale", Vector2(2.2, 2.2), 0.42)
	tw.tween_property(fx, "modulate:a", 0.0, 0.42)
	tw.chain().tween_callback(fx.queue_free)

	if sprite != null:
		var pop := sprite.create_tween()
		pop.tween_property(sprite, "scale", Vector2(base_scale * 1.32, base_scale * 1.32), 0.14)
		pop.tween_property(sprite, "scale", Vector2(base_scale, base_scale), 0.18)


func take_damage(amount: float) -> void:
	if _is_dead:
		return
	current_hp = maxf(0.0, current_hp - amount)
	_hurt_flash = 0.14
	hp_changed.emit(current_hp, max_hp)
	if current_hp <= 0.0:
		_is_dead = true
		died.emit()
