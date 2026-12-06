extends Node

signal stage_evolved(old_stage_id: String, new_stage: Dictionary, rule: Dictionary)

var _inventory: Node = null
var _hero: Node = null
var _stages_map: Dictionary = {}


func setup(inventory_node: Node, hero_node: Node, stages: Array) -> void:
	_inventory = inventory_node
	_hero = hero_node
	_stages_map.clear()
	for st in stages:
		if st is Dictionary and st.has("id"):
			_stages_map[str(st["id"])] = st


func available_rules() -> Array:
	if _inventory == null or _hero == null:
		return []
	return _inventory.rules_for_stage(str(_hero.stage_id))


func try_fuse_index(index: int) -> bool:
	var rules := available_rules()
	if index < 0 or index >= rules.size():
		return false
	return try_fuse_rule(rules[index])


func try_fuse_rule(rule: Dictionary) -> bool:
	if _inventory == null or _hero == null:
		return false
	var target_id := str(rule.get("to_stage", ""))
	if not _stages_map.has(target_id):
		return false
	if not _inventory.consume_for_rule(rule):
		return false
	var old_id := str(_hero.stage_id)
	var new_stage: Dictionary = _stages_map[target_id]
	_hero.apply_stage(new_stage, true)
	stage_evolved.emit(old_id, new_stage, rule)
	return true
