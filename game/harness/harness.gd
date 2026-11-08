extends Node
## Agent harness (autoload "Harness"). Inert unless a debug build is started with
## `-- --scenario=<name>`. Then it seeds Rng, swaps the main scene for the scenario, runs it for a
## fixed number of physics ticks, writes the state (and perf) JSON and prints one verdict line:
##   HARNESS RESULT: PASS|FAIL scenario=<name> seed=<n> ticks=<n> checks=<n>
## tools/godot.py looks for that line; a run without it counts as a crash.
## Flags: --scenario --seed --ticks | --seconds --state-out --perf-out, plus scenario-specific ones.

const SCENARIO_DIR := "res://harness/scenarios/"
const DEFAULT_TICKS := 600
const STALL_GRACE_TICKS := 120

var _options: HarnessOptions
var _scenario: HarnessScenario
var _perf: HarnessPerf
var _seed := 0
var _tick := 0
var _ticks_total := 0
var _start_frame := 0


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	set_physics_process(false)
	if not OS.is_debug_build():
		return
	_options = HarnessOptions.parse(OS.get_cmdline_user_args())
	if not _options.has("scenario"):
		return
	_start.call_deferred()


func _start() -> void:
	var scenario_name := _options.get_string("scenario", "")
	var path := SCENARIO_DIR + scenario_name + ".gd"
	if not ResourceLoader.exists(path):
		_report(false, PackedStringArray(["no scenario %s" % path]), 0)
		return
	var script := load(path) as GDScript
	var instance: Object = script.new()
	_scenario = instance as HarnessScenario
	if _scenario == null:
		_report(false, PackedStringArray(["%s does not extend HarnessScenario" % path]), 0)
		return

	_seed = _options.get_int("seed", 1)
	Rng.reseed(_seed)
	seed(_seed)
	_scenario.options = _options
	_replace_current_scene(_scenario)
	_scenario.setup()
	_ticks_total = _resolve_ticks()
	if _options.has("perf-out"):
		_start_perf()
	_start_frame = Engine.get_physics_frames()
	print("HARNESS START scenario=%s seed=%d ticks=%d" % [scenario_name, _seed, _ticks_total])
	set_physics_process(true)


func _physics_process(_delta: float) -> void:
	if _scenario.can_process():
		_tick += 1
		_scenario.on_tick(_tick)
	# A paused scenario stops counting ticks; give up once the wall of physics frames runs out.
	var stalled := Engine.get_physics_frames() - _start_frame > _ticks_total + STALL_GRACE_TICKS
	if _scenario.is_aborted() or _tick >= _ticks_total or stalled:
		_finish()


func _resolve_ticks() -> int:
	if _options.has("ticks"):
		return _options.get_int("ticks", DEFAULT_TICKS)
	if _options.has("seconds"):
		return roundi(_options.get_float("seconds", 10.0) * Engine.physics_ticks_per_second)
	var planned := _scenario.planned_ticks()
	return planned if planned > 0 else DEFAULT_TICKS


func _replace_current_scene(scene: Node) -> void:
	var tree := get_tree()
	var previous := tree.current_scene
	if previous != null:
		previous.queue_free()
	tree.root.add_child(scene)
	tree.current_scene = scene


func _start_perf() -> void:
	_perf = HarnessPerf.new()
	add_child(_perf)
	_perf.start(get_viewport().get_viewport_rid())
	_scenario.perf_step_started.connect(_perf.begin_step)
	_scenario.perf_system_time.connect(_perf.record_system)


func _finish() -> void:
	set_physics_process(false)
	var state := _scenario.collect_state()
	state["scenario"] = _options.get_string("scenario", "")
	state["seed"] = _seed
	state["tick"] = _tick
	state["ticks_planned"] = _ticks_total
	state["sim_time_s"] = float(_tick) / Engine.physics_ticks_per_second
	state["digest"] = JSON.stringify(_scenario.digest_source(), "", true).sha256_text().left(16)
	_scenario.evaluate(state)

	var failures := _scenario.failures()
	if _scenario.check_count() == 0:
		failures.append("the scenario checked nothing: evaluate() has no expect()")
	if _tick < _ticks_total and not _scenario.is_aborted():
		failures.append("the simulation stood still: %d ticks of %d passed" % [_tick, _ticks_total])
	state["failures"] = failures
	var passed := failures.is_empty()

	if _options.has("state-out"):
		HarnessIO.write_json(_options.get_string("state-out", ""), state)
	if _perf != null:
		_perf.write(_options.get_string("perf-out", ""), {
			"scenario": state["scenario"],
			"seed": _seed,
			"ticks": _tick,
			"state": state,
		})
	_report(passed, failures, _scenario.check_count())


func _report(passed: bool, failures: PackedStringArray, checks: int) -> void:
	for failure in failures:
		print("HARNESS FAIL: %s" % failure)
	print("HARNESS RESULT: %s scenario=%s seed=%d ticks=%d checks=%d" % [
		"PASS" if passed else "FAIL",
		_options.get_string("scenario", ""),
		_seed,
		_tick,
		checks,
	])
	get_tree().quit(0 if passed else 1)
