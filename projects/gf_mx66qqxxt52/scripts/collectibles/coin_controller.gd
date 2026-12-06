## 金币 — 收集 + 浮动动画
extends Area2D

@export var score_value: int = 1

var _start_y: float = 0.0

func _ready() -> void:
    _start_y = global_position.y
    body_entered.connect(_on_body_entered)

func _process(delta: float) -> void:
    global_position.y = _start_y + sin(Time.get_ticks_msec() / 200.0) * 6.0

func _on_body_entered(body: Node) -> void:
    if body.is_in_group("player"):
        # 计分环：GameManager.collect_coin → add_score → score_changed → HUD
        var gm := get_tree().root.get_node_or_null("GameManager")
        if gm and gm.has_method("collect_coin"):
            gm.collect_coin()
        queue_free()
        SFX.play("coin")
