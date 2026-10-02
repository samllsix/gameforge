## HUD 管理器
extends CanvasLayer

# get_node_or_null：场景缺标签时不打 ERROR（$ 会误触冒烟失败）
@onready var _score_label: Label = get_node_or_null("ScoreLabel")
@onready var _health_label: Label = get_node_or_null("HealthLabel")

func _ready() -> void:
    var gm := get_tree().root.get_node_or_null("GameManager")
    if gm:
        if gm.has_signal("score_changed"):
            gm.score_changed.connect(_on_score_changed)
        if gm.has_signal("health_changed"):
            gm.health_changed.connect(_on_health_changed)

func _on_score_changed(new_score: int) -> void:
    if _score_label:
        _score_label.text = "Score: %d" % new_score

func _on_health_changed(new_health: int) -> void:
    if _health_label:
        _health_label.text = "HP: %d" % new_health
