"""SFX 播放单例 — 资源消费端（音效）。

GameForge 会把 `assets/sfx/*.wav` 写进项目，但期二之后运行时脚本不再播放。
本脚本注册为 autoload `SFX`，场景/脚本通过 `SFX.play("jump")` 播放；
文件缺失时静默返回，不阻断玩法。
"""
extends Node

var _cache: Dictionary = {}


func play(name: String, volume_db: float = 0.0) -> void:
    var path := "res://assets/sfx/%s.wav" % name
    var stream: AudioStream = _cache.get(path)
    if stream == null:
        if not ResourceLoader.exists(path):
            return
        stream = load(path)
        if stream == null:
            return
        _cache[path] = stream
    var p := AudioStreamPlayer.new()
    p.stream = stream
    p.volume_db = volume_db
    add_child(p)
    p.finished.connect(p.queue_free)
    p.play()
