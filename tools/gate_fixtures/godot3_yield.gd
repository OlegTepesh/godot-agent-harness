extends Node
## Godot 3 coroutine syntax: must not compile in Godot 4.


func _ready() -> void:
	yield(get_tree(), "idle_frame")
