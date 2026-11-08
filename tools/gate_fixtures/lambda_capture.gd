extends Node
## Reassigning a captured local inside a lambda leaves the outer variable unchanged (captured by value):
## an error under confusable_capture_reassignment=2.


func _ready() -> void:
	var hit: bool = false
	var mark: Callable = func() -> void: hit = true
	mark.call()
	print(hit)
