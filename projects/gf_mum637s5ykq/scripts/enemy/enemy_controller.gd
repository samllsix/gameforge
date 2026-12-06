## 敌人控制器 — 左右巡逻
extends CharacterBody2D

@export var move_speed: float = 60.0
@export var patrol_distance: float = 120.0

var _start_x: float = 0.0
var _dir: int = 1
var _gravity: float = ProjectSettings.get_setting("physics/2d/default_gravity", 980.0)

func _ready() -> void:
    _start_x = global_position.x

func _physics_process(delta: float) -> void:
    if abs(global_position.x - _start_x) >= patrol_distance:
        _dir *= -1
    velocity.x = _dir * move_speed
    velocity.y += _gravity * delta
    move_and_slide()

func _on_body_entered(body: Node) -> void:
    if body.is_in_group("player"):
        if body.has_method("take_damage"):
            body.take_damage(1)
