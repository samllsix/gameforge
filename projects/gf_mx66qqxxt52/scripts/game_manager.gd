## 游戏管理器 — 全局计分与状态（Autoload 单例）
extends Node

# ==================== 信号 ====================
signal score_changed(new_score: int)
signal health_changed(new_health: int)
signal game_over()
signal game_won()

# ==================== 私有变量 ====================
var _score: int = 0
var _health: int = 3
var _coins: int = 0
var _total_coins: int = 5

func _ready() -> void:
    # ALWAYS：树暂停时仍响应 Esc 恢复/重开（否则暂停后输入被一起停掉）
    process_mode = Node.PROCESS_MODE_ALWAYS

func add_score(amount: int) -> void:
    _score += amount
    score_changed.emit(_score)

func collect_coin() -> void:
    _coins += 1
    add_score(1)
    if _coins >= _total_coins:
        game_won.emit()
        SFX.play("coin")

func take_damage(amount: int = 1) -> void:
    _health -= amount
    health_changed.emit(_health)
    if _health <= 0:
        game_over.emit()
        SFX.play("death")

# ==================== 暂停与恢复（Esc） ====================
func toggle_pause() -> void:
    get_tree().paused = not get_tree().paused

func _unhandled_input(event: InputEvent) -> void:
    var key := event as InputEventKey
    if key and key.pressed and not key.echo and key.keycode == KEY_ESCAPE:
        toggle_pause()

# ==================== 重开 ====================
func restart() -> void:
    get_tree().paused = false
    SFX.play("click")
    _score = 0
    _health = 3
    _coins = 0
    score_changed.emit(_score)
    health_changed.emit(_health)
    get_tree().reload_current_scene()
