extends Node
## Type inference from Variant through load(): the classic := trap.


func _ready() -> void:
	var scene := load("res://src/main/main.tscn").instantiate()
	add_child(scene)
