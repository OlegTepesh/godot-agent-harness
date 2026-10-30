extends Node
## Calls a method that does not exist on a typed class_name variable.


func _ready() -> void:
	var helper := SelftestHelper.new()
	helper.run()
