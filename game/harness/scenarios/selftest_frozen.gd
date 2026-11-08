extends HarnessScenario
## Gate self-test fixture: the tree is paused, so this scenario MUST fail.
## Proves that a run cannot pass while the simulation stands still.

var _probe := Node3D.new()


func setup() -> void:
	add_child(_probe)
	get_tree().paused = true


func planned_ticks() -> int:
	return 60


func _physics_process(delta: float) -> void:
	_probe.position.x += delta


func collect_state() -> Dictionary:
	return {"probe_x": _probe.position.x}


func evaluate(state: Dictionary) -> void:
	var probe_x: float = state["probe_x"]
	expect(probe_x > 0.5, "the probe did not move — the simulation stands still")
