extends Node2D

signal wave_started(wave_index: int, total_waves: int)
signal all_waves_cleared
signal enemy_dropped_material(material_id: String, world_pos: Vector2)

const ENEMY_SCRIPT := preload("res://scripts/enemy_unit.gd")

var _waves: Array = []
var _enemy_map: Dictionary = {}
var _hero: Node2D = null
var _enemies_parent: Node2D = null

var _wave_idx: int = -1
var _to_spawn: int = 0
var _spawn_interval: float = 1.4
var _spawn_timer: float = 0.4
var _alive_count: int = 0
var _active: bool = false


func setup(waves: Array, enemies: Array, hero_node: Node2D, enemies_parent: Node2D) -> void:
	_waves = waves.duplicate(true)
	_enemy_map.clear()
	for e in enemies:
		if e is Dictionary and e.has("id"):
			_enemy_map[str(e["id"])] = e
	_hero = hero_node
	_enemies_parent = enemies_parent
	_wave_idx = -1
	_alive_count = 0
	_active = true
	_start_next_wave()


func stop() -> void:
	_active = false


func _process(delta: float) -> void:
	if not _active:
		return
	if _to_spawn > 0:
		_spawn_timer -= delta
		if _spawn_timer <= 0.0:
			_spawn_one()
			_to_spawn -= 1
			_spawn_timer = _spawn_interval
	elif _alive_count <= 0:
		_start_next_wave()


func _start_next_wave() -> void:
	_wave_idx += 1
	if _wave_idx >= _waves.size():
		_active = false
		all_waves_cleared.emit()
		return
	var wave_data: Dictionary = _waves[_wave_idx]
	_to_spawn = max(1, int(wave_data.get("count", 6)))
	_spawn_interval = maxf(0.35, float(wave_data.get("spawn_interval", 1.4)))
	_spawn_timer = 0.5
	wave_started.emit(_wave_idx + 1, _waves.size())


func _spawn_one() -> void:
	if _enemies_parent == null or _hero == null or _enemy_map.is_empty():
		return
	var wave_data: Dictionary = _waves[_wave_idx]
	var pool: Array = wave_data.get("enemy_ids", [])
	var eid := str(pool[randi() % pool.size()]) if not pool.is_empty() else str(_enemy_map.keys()[0])
	var enemy_data: Dictionary = _enemy_map.get(eid, _enemy_map.values()[0])
	var hp_scale := maxf(0.5, float(wave_data.get("hp_scale", 1.0)))

	var enemy := CharacterBody2D.new()
	enemy.set_script(ENEMY_SCRIPT)
	var from_left := randi() % 2 == 0
	enemy.global_position = Vector2(
		48.0 if from_left else 1232.0,
		randf_range(230.0, 595.0)
	)
	_enemies_parent.add_child(enemy)
	enemy.setup(enemy_data, hp_scale, _hero)
	_alive_count += 1
	enemy.enemy_died.connect(func(mat_id: String, pos: Vector2) -> void:
		_alive_count = max(0, _alive_count - 1)
		enemy_dropped_material.emit(mat_id, pos)
	)
