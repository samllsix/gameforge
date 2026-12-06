extends CharacterBody2D

signal enemy_died(drop_material: String, world_pos: Vector2)

var enemy_id: String = ""
var max_hp: float = 45.0
var current_hp: float = 45.0
var move_speed: float = 90.0
var contact_damage: float = 10.0
var drop_material: String = "toxic_slime"

var _hero: Node2D = null
var _attack_cd: float = 0.0
var _hit_flash: float = 0.0
var _dead: bool = false
var _sprite: Sprite2D = null
var _hp_fill: ColorRect = null


static func _load_texture_safe(res_path: String) -> Texture2D:
	if res_path.is_empty():
		return null
	if ResourceLoader.exists(res_path):
		var loaded := ResourceLoader.load(res_path)
		if loaded is Texture2D:
			return loaded
	return null


func setup(data: Dictionary, hp_scale: float, hero_node: Node2D) -> void:
	add_to_group("enemies")
	enemy_id = str(data.get("id", "enemy"))
	max_hp = maxf(15.0, float(data.get("hp", 45.0)) * hp_scale)
	current_hp = max_hp
	move_speed = maxf(45.0, float(data.get("speed", 90.0)))
	contact_damage = maxf(4.0, float(data.get("damage", 10.0)))
	drop_material = str(data.get("drop_material", "toxic_slime"))
	_hero = hero_node

	var col := CollisionShape2D.new()
	var shape := CircleShape2D.new()
	shape.radius = 22.0
	col.shape = shape
	add_child(col)

	_sprite = Sprite2D.new()
	var tex := _load_texture_safe(str(data.get("texture", "")))
	if tex != null:
		_sprite.texture = tex
	_sprite.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	add_child(_sprite)

	var hp_bg := ColorRect.new()
	hp_bg.color = Color(0.08, 0.06, 0.14, 0.85)
	hp_bg.size = Vector2(44, 6)
	hp_bg.position = Vector2(-22, -46)
	add_child(hp_bg)

	_hp_fill = ColorRect.new()
	_hp_fill.color = Color(0.95, 0.28, 0.34, 1.0)
	_hp_fill.size = Vector2(42, 4)
	_hp_fill.position = Vector2(-21, -45)
	add_child(_hp_fill)


func is_alive() -> bool:
	return not _dead


func _physics_process(delta: float) -> void:
	if _dead or _hero == null or not is_instance_valid(_hero):
		return
	_attack_cd = maxf(0.0, _attack_cd - delta)
	if _hit_flash > 0.0 and _sprite != null:
		_hit_flash = maxf(0.0, _hit_flash - delta)
		_sprite.modulate = Color(1.4, 1.4, 1.4, 1.0) if _hit_flash > 0.0 else Color.WHITE

	var to_hero := _hero.global_position - global_position
	var dist := to_hero.length()
	if _sprite != null and absf(to_hero.x) > 3.0:
		_sprite.flip_h = to_hero.x < 0.0

	if dist > 44.0:
		velocity = to_hero.normalized() * move_speed
		move_and_slide()
	else:
		velocity = Vector2.ZERO
		if _attack_cd <= 0.0 and _hero.has_method("take_damage"):
			_hero.take_damage(contact_damage)
			_attack_cd = 0.95


func take_damage(amount: float, knockback: Vector2 = Vector2.ZERO) -> void:
	if _dead:
		return
	current_hp = maxf(0.0, current_hp - amount)
	_hit_flash = 0.1
	global_position += knockback
	if _hp_fill != null:
		_hp_fill.size.x = 42.0 * (current_hp / maxf(1.0, max_hp))
	if current_hp <= 0.0:
		_dead = true
		remove_from_group("enemies")
		enemy_died.emit(drop_material, global_position)
		queue_free()
