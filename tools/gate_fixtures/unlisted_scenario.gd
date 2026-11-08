extends HarnessScenario
## A scenario that tools/scenarios.json does not list and not_in_gate does not exempt: the gate would never
## run it, so the lint stage must turn red.


func evaluate(_state: Dictionary) -> void:
	expect(true, "never runs")
