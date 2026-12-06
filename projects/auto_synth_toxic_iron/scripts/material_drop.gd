extends Area2D

signal collected(material_id: String)

var material_id: String = ""
var _hero: Node2D = null
var _age: float = 0.0
var _collected: bool = false
var _sprite: Sprite2D = null


static func _load_texture_safe(res_path: String) -> Texture2D:
	if res_path.is_empty():
		return null
	if ResourceLoader.exists(res_path):
		var loaded := ResourceLoader.load(res_path)
		if loaded is Texture2D:
			return loaded
	return null


func setup(mat_id: String, texture_path: String, hero_node: Node2D) -> void:
	material_id = mat_id
	_hero = hero_node

	var col := CollisionShape2D.new()
	var shape := CircleShape2D.new()
	shape.radius = 20.0
	col.shape = shape
	add_child(col)

	_sprite = Sprite2D.new()
	var tex := _load_texture_safe(texture_path)
	if tex != null:
		_sprite.texture = tex
	_sprite.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	add_child(_sprite)


func _process(delta: float) -> void:
	if _collected or _hero == null or not is_instance_valid(_hero):
		return
	_age += delta
	if _sprite != null:
		_sprite.position.y = sin(_age * 6.0) * 4.0

	var dist := global_position.distance_to(_hero.global_position)
	# 掉落 0.45 秒后自动磁吸飞向主角，保证玩家专注选择合成路径
	if _age > 0.45 or dist < 140.0:
		var dir := (_hero.global_position - global_position).normalized()
		global_position += dir * (280.0 + _age * 160.0) * delta
	if dist <= 34.0:
		_collected = true
		collected.emit(material_id)
		queue_free()
