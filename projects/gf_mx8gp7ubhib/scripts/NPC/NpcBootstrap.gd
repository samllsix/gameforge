## NPC 启动器：在场景加载时自动注册所有 NPC 到 NpcManager
## 挂载于场景根节点或 NPC 容器节点
class_name NpcBootstrap
extends Node

# ==================== 生命周期 ====================
func _ready() -> void:
	call_deferred("_register_all_npcs")

# ==================== 私有方法 ====================
func _register_all_npcs() -> void:
	var mgr := get_tree().root.get_node_or_null("NpcManager")
	if mgr == null:
		return
	_scan_and_register(self, mgr)

func _scan_and_register(node: Node, mgr: Node) -> void:
	if node is NpcInteraction:
		if mgr.has_method("register_npc"):
			mgr.register_npc(node)
	for child in node.get_children():
		_scan_and_register(child, mgr)