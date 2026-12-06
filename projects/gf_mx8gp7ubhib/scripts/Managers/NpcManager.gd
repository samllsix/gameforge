## NPC 管理器（Autoload）：统一管理所有 NPC 交互、对话 UI、任务链、提示 UI
## 在 project.godot 中注册为 Autoload: NpcManager="*res://scripts/Managers/NpcManager.gd"
extends Node

# ==================== 信号 ====================
signal quest_accepted(quest_id: String)
signal quest_completed(quest_id: String)
signal quest_progress_updated(quest_id: String, progress: int, target: int)
signal dialogue_opened(npc: Node)
signal dialogue_closed()
signal prompt_updated(text: String)

# ==================== 私有变量 ====================
var _registered_npcs: Array[Node] = []
var _active_quests: Dictionary = {}
var _completed_quests: Dictionary = {}
var _dialogue_ui: Node = null
var _prompt_ui: Node = null
var _current_npc: Node = null

# ==================== 生命周期 ====================
func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	call_deferred("_find_ui")

# ==================== 公共方法 ====================
## 注册 NPC
func register_npc(npc: Node) -> void:
	if npc == null or npc in _registered_npcs:
		return
	_registered_npcs.append(npc)
	if npc.has_signal("dialogue_started"):
		npc.dialogue_started.connect(_on_dialogue_started)
	if npc.has_signal("quest_accepted"):
		npc.quest_accepted.connect(_on_quest_accepted)
	if npc.has_signal("branch_selected"):
		npc.branch_selected.connect(_on_branch_selected)

## 打开对话
func open_dialogue(npc: Node) -> void:
	_current_npc = npc
	if _dialogue_ui and _dialogue_ui.has_method("open"):
		var npc_name: String = "NPC"
		if npc.has_method("get_npc_name"):
			npc_name = npc.get_npc_name()
		var lines: Array[String] = []
		if npc.has_method("get_dialogue_lines"):
			lines = npc.get_dialogue_lines()
		_dialogue_ui.open(npc_name, lines)
		dialogue_opened.emit(npc)

## 接取任务
func accept_quest(quest_id: String, title: String, description: String, target: int) -> void:
	if quest_id == "" or _active_quests.has(quest_id) or _completed_quests.has(quest_id):
		return
	_active_quests[quest_id] = {
		"title": title,
		"description": description,
		"progress": 0,
		"target": target,
	}
	quest_accepted.emit(quest_id)

## 更新任务进度
func update_quest_progress(quest_id: String, amount: int = 1) -> void:
	if not _active_quests.has(quest_id):
		return
	var q: Dictionary = _active_quests[quest_id]
	q["progress"] = int(q["progress"]) + amount
	quest_progress_updated.emit(quest_id, int(q["progress"]), int(q["target"]))
	if int(q["progress"]) >= int(q["target"]):
		_complete_quest(quest_id)

## 任务是否完成
func is_quest_completed(quest_id: String) -> bool:
	return _completed_quests.has(quest_id)

## 推进任务链
func advance_quest_chain(next_quest_id: String) -> void:
	if next_quest_id == "":
		return
	# 通知所有 NPC 检查前置
	for npc in _registered_npcs:
		if npc and npc.has_method("_check_prerequisite"):
			npc._check_prerequisite()

## 显示剧情分支
func show_branches(npc: Node, options: Array[String]) -> void:
	if _dialogue_ui and _dialogue_ui.has_method("show_branches"):
		_dialogue_ui.show_branches(options)

## 显示提示
func show_prompt(text: String) -> void:
	if _prompt_ui and _prompt_ui.has_method("show_prompt"):
		_prompt_ui.show_prompt(text)
	prompt_updated.emit(text)

## 隐藏提示
func hide_prompt() -> void:
	if _prompt_ui and _prompt_ui.has_method("hide_prompt"):
		_prompt_ui.hide_prompt()
	prompt_updated.emit("")

## 获取活跃任务
func get_active_quests() -> Dictionary:
	return _active_quests

# ==================== 私有方法 ====================
func _find_ui() -> void:
	var root := get_tree().root
	_dialogue_ui = _find_node_by_class(root, "DialogueUI")
	_prompt_ui = _find_node_by_class(root, "InteractionPrompt")
	if _dialogue_ui and _dialogue_ui.has_signal("dialogue_closed"):
		_dialogue_ui.dialogue_closed.connect(_on_dialogue_closed)
	if _dialogue_ui and _dialogue_ui.has_signal("branch_chosen"):
		_dialogue_ui.branch_chosen.connect(_on_branch_chosen)

func _find_node_by_class(node: Node, class_name_str: String) -> Node:
	if node.get_script() != null:
		var script: Script = node.get_script()
		if script.get_global_name() == class_name_str:
			return node
	for child in node.get_children():
		var found := _find_node_by_class(child, class_name_str)
		if found:
			return found
	return null

func _complete_quest(quest_id: String) -> void:
	if not _active_quests.has(quest_id):
		return
	_completed_quests[quest_id] = true
	_active_quests.erase(quest_id)
	quest_completed.emit(quest_id)

func _on_dialogue_started(npc: Node, _lines: Array) -> void:
	open_dialogue(npc)

func _on_quest_accepted(_npc: Node, quest_id: String) -> void:
	if not _active_quests.has(quest_id):
		pass

func _on_branch_selected(npc: Node, index: int, _text: String) -> void:
	if npc and npc.has_method("choose_branch"):
		npc.choose_branch(index)

func _on_dialogue_closed() -> void:
	_current_npc = null
	dialogue_closed.emit()

func _on_branch_chosen(index: int) -> void:
	if _current_npc and _current_npc.has_method("choose_branch"):
		_current_npc.choose_branch(index)