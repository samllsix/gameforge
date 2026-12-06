## 交互提示 UI：显示 "按 E 交谈" 等提示
## 挂载于 CanvasLayer 下的 Label 或 PanelContainer
class_name InteractionPrompt
extends CanvasLayer

# ==================== 信号 ====================
signal prompt_shown(text: String)
signal prompt_hidden()

# ==================== 节点引用 ====================
@onready var prompt_label: Label = get_node_or_null("PromptLabel")
@onready var prompt_panel: PanelContainer = get_node_or_null("PromptPanel")

# ==================== 导出变量 ====================
## 提示淡入淡出时长
@export var fade_duration: float = 0.2

# ==================== 私有变量 ====================
var _tween: Tween = null

# ==================== 生命周期 ====================
func _ready() -> void:
	visible = false
	if prompt_panel:
		prompt_panel.modulate.a = 0.0

# ==================== 公共方法 ====================
## 显示提示
func show_prompt(text: String) -> void:
	if prompt_label:
		prompt_label.text = text
	visible = true
	if _tween and _tween.is_valid():
		_tween.kill()
	_tween = create_tween()
	if prompt_panel:
		_tween.tween_property(prompt_panel, "modulate:a", 1.0, fade_duration)
	prompt_shown.emit(text)

## 隐藏提示
func hide_prompt() -> void:
	if _tween and _tween.is_valid():
		_tween.kill()
	_tween = create_tween()
	if prompt_panel:
		_tween.tween_property(prompt_panel, "modulate:a", 0.0, fade_duration)
	_tween.tween_callback(func() -> void: visible = false)
	prompt_hidden.emit()