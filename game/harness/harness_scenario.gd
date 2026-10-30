class_name HarnessScenario
extends Node3D
## Base class for harness scenarios (game/harness/scenarios/<name>.gd).
## Build the world in setup(), advance it in on_tick(), report in collect_state(), judge in evaluate().
## A scenario that checks nothing fails: every run must prove the game actually did something.

## Starts a perf segment; an empty label means "do not record" (warm-up, settling).
signal perf_step_started(label: String, info: Dictionary)
## Time one of our systems took this tick, for the per-system breakdown.
signal perf_system_time(system: String, ms: float)

var options: HarnessOptions

var _failures := PackedStringArray()
var _checks := 0
var _aborted := false


## Build the world. Called once, before the first tick.
func setup() -> void:
	pass


## Ticks the scenario needs when --ticks/--seconds are not given; 0 = harness default.
func planned_ticks() -> int:
	return 0


## Called by the harness every physics tick while the scenario can process.
func on_tick(_tick: int) -> void:
	pass


## What the scenario reports; merged into the state dump.
func collect_state() -> Dictionary:
	return {}


## Values that must be identical for the same seed; hashed into the state digest.
func digest_source() -> Dictionary:
	return {}


## Called once at the end with the final state; judge the run with expect().
func evaluate(_state: Dictionary) -> void:
	pass


func expect(condition: bool, message: String) -> void:
	_checks += 1
	if not condition:
		_failures.append(message)


## Stops the run at the next tick with a failure.
func fail_now(message: String) -> void:
	_failures.append(message)
	_aborted = true


func perf_step(label: String, info: Dictionary = {}) -> void:
	perf_step_started.emit(label, info)


func perf_system(system: String, ms: float) -> void:
	perf_system_time.emit(system, ms)


## Prints a mark that tools/capture.py turns into a contact-sheet frame.
func mark(label: String) -> void:
	print("HARNESS MARK frame=%d label=%s" % [Engine.get_process_frames(), label])


func failures() -> PackedStringArray:
	return _failures


func check_count() -> int:
	return _checks


func is_aborted() -> bool:
	return _aborted
