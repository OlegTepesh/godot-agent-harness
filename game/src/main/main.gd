extends Node3D
## Entry scene placeholder from godot-agent-harness: shows the project name over an empty world.
## Replace with the real entry scene; keep application/run/main_scene pointing at it.


func _ready() -> void:
	var title: String = ProjectSettings.get_setting("application/config/name", "Game")
	var layer := CanvasLayer.new()
	var label := Label.new()
	label.text = title
	label.position = Vector2(48, 48)
	label.add_theme_font_size_override("font_size", 40)
	layer.add_child(label)
	add_child(layer)
