## 对话 UI：显示 NPC 对话、任务信息、剧情分支选项
class_name DialogueUI
extends CanvasLayer

# ==================== 信号 ====================
signal dialogue_closed()
signal branch_chosen(index: int)

# ==================== 节点引用 ====================
@onready var panel: PanelContainer = get_node_or_null("Panel")
@onready var name_label: Label = get_node_or_null("Panel/VBox/NameLabel")
@onready var text_label: RichTextLabel = get_node_or_null("Panel/VBox/TextLabel")
@onready var choices_container: VBoxContainer = get_node_or_null("Panel/VBox/Choices")
@onready var continue_button: Button = get_node_or_null("Panel/VBox/ContinueButton")

# ==================== 私有变量 ====================
var _lines: Array[String] = []
var _current_index: int = 0
var _is_open: bool = false

# ==================== 生命周期 ====================
func _ready() -> void:
	visible = false
	if continue_button:
		continue_button.pressed.connect(_on_continue_pressed)

func _unhandled_input(event: InputEvent) -> void:
	if not _is_open:
		return
	if event.is_action_pressed("ui_accept") or event.is_action_pressed("interact"):
		_on_continue_pressed()
		get_viewport().set_input_as_handled()

# ==================== 公共方法 ====================
## 打开对话
func open(npc_name: String, lines: Array[String]) -> void:
	_lines = lines
	_current_index = 0
	_is_open = true
	visible = true
	if name_label:
		name_label.text = npc_name
	_clear_choices()
	_show_current_line()

## 关闭对话
func close() -> void:
	_is_open = false
	visible = false
	_lines.clear()
	_clear_choices()
	dialogue_closed.emit()

## 显示剧情分支
func show_branches(options: Array[String]) -> void:
	_clear_choices()
	if choices_container == null:
		return
	for i in range(options.size()):
		var btn := Button.new()
		btn.text = options[i]
		btn.pressed.connect(_on_branch_pressed.bind(i))
		choices_container.add_child(btn)
	if continue_button:
		continue_button.visible = false

## 是否打开
func is_open() -> bool:
	return _is_open

# ==================== 私有方法 ====================
func _show_current_line() -> void:
	if _current_index < _lines.size():
		if text_label:
			text_label.text = _lines[_current_index]
		if continue_button:
			continue_button.visible = true
			continue_button.text = "继续" if _current_index < _lines.size() - 1 else "结束"
	else:
		close()

func _on_continue_pressed() -> void:
	_current_index += 1
	if _current_index >= _lines.size():
		close()
	else:
		_show_current_line()

func _on_branch_pressed(index: int) -> void:
	branch_chosen.emit(index)
	_clear_choices()
	close()

func _clear_choices() -> void:
	if choices_container == null:
		return
	for child in choices_container.get_children():
		child.queue_free()