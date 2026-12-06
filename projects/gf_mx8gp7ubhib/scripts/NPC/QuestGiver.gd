## 任务发布者：继承 NpcInteraction，提供任务链与剧情分支
## 挂载于 Area2D 节点，作为 QuestGiver NPC 的交互子节点
class_name QuestGiver
extends NpcInteraction

# ==================== 信号 ====================
## 剧情分支被选择
signal branch_selected(npc: Node, branch_index: int, branch_text: String)
## 任务链推进
signal quest_chain_advanced(npc: Node, next_quest_id: String)

# ==================== 导出变量 ====================
## 前置任务 ID（为空则无前置）
@export var prerequisite_quest_id: String = ""
## 后续任务 ID（为空则任务链结束）
@export var next_quest_id: String = ""
## 剧情分支选项文本
@export var branch_options: Array[String] = []
## 分支对应的后续任务 ID（与 branch_options 一一对应）
@export var branch_next_quests: Array[String] = []

# ==================== 私有变量 ====================
var _prerequisite_met: bool = false
var _branch_chosen: bool = false

# ==================== 生命周期 ====================
func _ready() -> void:
	super._ready()
	_check_prerequisite()

# ==================== 公共方法 ====================
## 选择剧情分支
func choose_branch(index: int) -> void:
	if index < 0 or index >= branch_options.size():
		return
	_branch_chosen = true
	var text: String = branch_options[index]
	branch_selected.emit(self, index, text)
	# 推进任务链
	if index < branch_next_quests.size():
		var next_id: String = branch_next_quests[index]
		if next_id != "":
			quest_chain_advanced.emit(self, next_id)
			var mgr := get_tree().root.get_node_or_null("NpcManager")
			if mgr and mgr.has_method("advance_quest_chain"):
				mgr.advance_quest_chain(next_id)

## 获取分支选项
func get_branch_options() -> Array[String]:
	return branch_options

## 前置任务是否满足
func is_prerequisite_met() -> bool:
	return _prerequisite_met

# ==================== 私有方法 ====================
func _check_prerequisite() -> void:
	if prerequisite_quest_id == "":
		_prerequisite_met = true
		return
	var mgr := get_tree().root.get_node_or_null("NpcManager")
	if mgr and mgr.has_method("is_quest_completed"):
		_prerequisite_met = mgr.is_quest_completed(prerequisite_quest_id)
	else:
		_prerequisite_met = true

func _start_dialogue() -> void:
	# 前置任务未满足则不触发任务
	if not _prerequisite_met:
		dialogue_started.emit(self, ["你还没有完成我交代的事。"])
		return
	super._start_dialogue()
	# 若有分支选项，通知 NpcManager 展示
	if branch_options.size() > 0 and not _branch_chosen:
		var mgr := get_tree().root.get_node_or_null("NpcManager")
		if mgr and mgr.has_method("show_branches"):
			mgr.show_branches(self, branch_options)