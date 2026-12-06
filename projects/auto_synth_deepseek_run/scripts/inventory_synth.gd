extends Node

signal inventory_changed(counts: Dictionary)

var counts: Dictionary = {}
var materials_meta: Dictionary = {}
var fusion_tree: Array = []


func setup(materials: Array, rules: Array) -> void:
	counts.clear()
	materials_meta.clear()
	fusion_tree = rules.duplicate(true)
	for m in materials:
		if m is Dictionary and m.has("id"):
			var mid := str(m["id"])
			materials_meta[mid] = m
			counts[mid] = 0
	inventory_changed.emit(counts.duplicate(true))


func add_material(material_id: String, amount: int = 1) -> void:
	if material_id.is_empty():
		return
	counts[material_id] = int(counts.get(material_id, 0)) + amount
	inventory_changed.emit(counts.duplicate(true))


func rules_for_stage(stage_id: String) -> Array:
	var out: Array = []
	for rule in fusion_tree:
		if rule is Dictionary and str(rule.get("from_stage", "")) == stage_id:
			out.append(rule)
	return out


func required_counts(rule: Dictionary) -> Dictionary:
	var req: Dictionary = {}
	for mid in rule.get("materials", []):
		var key := str(mid)
		req[key] = int(req.get(key, 0)) + 1
	return req


func can_fuse(rule: Dictionary) -> bool:
	var req := required_counts(rule)
	if req.is_empty():
		return false
	for mid in req.keys():
		if int(counts.get(mid, 0)) < int(req[mid]):
			return false
	return true


func consume_for_rule(rule: Dictionary) -> bool:
	if not can_fuse(rule):
		return false
	var req := required_counts(rule)
	for mid in req.keys():
		counts[mid] = max(0, int(counts.get(mid, 0)) - int(req[mid]))
	inventory_changed.emit(counts.duplicate(true))
	return true
