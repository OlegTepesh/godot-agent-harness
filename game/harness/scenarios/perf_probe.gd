extends HarnessScenario
## Harness probe, not game code: N capsules on one MultiMesh wander inside a circular arena.
## Validates the perf and capture pipelines until the project has its own load scenario
## (then point tools/scenarios.json and perf.py --scenario at that one).
## Flags: --steps=300,600,1000 (instance counts), --step-seconds=4, --settle-seconds=0.5,
## --warmup-seconds=2 (shader compilation, not recorded).

const ARENA_RADIUS := 30.0
const SPEED := 3.0
const FLOATS_PER_INSTANCE := 12  # Transform3D in MultiMesh buffer layout

var _steps := PackedInt32Array()
var _step_ticks := 0
var _settle_ticks := 0
var _warmup_ticks := 0
var _count := 0
var _positions := PackedVector3Array()
var _velocities := PackedVector3Array()
var _buffer := PackedFloat32Array()
var _multimesh := MultiMesh.new()
var _travelled := 0.0
var _steps_reached := 0


func setup() -> void:
	_steps = options.get_int_list("steps", PackedInt32Array([300]))
	var tps := Engine.physics_ticks_per_second
	_step_ticks = roundi(options.get_float("step-seconds", 2.0) * tps)
	_settle_ticks = roundi(options.get_float("settle-seconds", 0.5) * tps)
	_warmup_ticks = roundi(options.get_float("warmup-seconds", 0.0) * tps)
	var max_count := 0
	for count in _steps:
		max_count = maxi(max_count, count)
	_spawn(max_count)
	_build_world()
	_set_count(_steps[0])
	perf_step("")


func planned_ticks() -> int:
	return _warmup_ticks + _steps.size() * _step_ticks


func on_tick(tick: int) -> void:
	var local := tick - _warmup_ticks
	if local > 0:
		var step := (local - 1) / _step_ticks
		var in_step := (local - 1) % _step_ticks
		if step < _steps.size():
			if in_step == 0:
				_set_count(_steps[step])
				_steps_reached = step + 1
				perf_step("")
				mark("n=%d" % _count)
			elif in_step == _settle_ticks:
				perf_step("n=%d" % _count, {"count": _count})
	var started := Time.get_ticks_usec()
	_move(1.0 / Engine.physics_ticks_per_second)
	perf_system("move", (Time.get_ticks_usec() - started) / 1000.0)
	started = Time.get_ticks_usec()
	_multimesh.buffer = _buffer
	perf_system("multimesh_sync", (Time.get_ticks_usec() - started) / 1000.0)


func collect_state() -> Dictionary:
	return {
		"count": _count,
		"steps": Array(_steps),
		"steps_reached": _steps_reached,
		"travelled_m": snappedf(_travelled, 0.01),
	}


func digest_source() -> Dictionary:
	var first := _positions[0]
	var last := _positions[_count - 1]
	return {
		"count": _count,
		"first": [snappedf(first.x, 0.001), snappedf(first.z, 0.001)],
		"last": [snappedf(last.x, 0.001), snappedf(last.z, 0.001)],
	}


func evaluate(state: Dictionary) -> void:
	var travelled: float = state["travelled_m"]
	var steps_reached: int = state["steps_reached"]
	expect(travelled > 1.0, "the objects did not move — the simulation was not running")
	expect(steps_reached == _steps.size(), "not every load step was reached")


func _spawn(max_count: int) -> void:
	_positions.resize(max_count)
	_velocities.resize(max_count)
	_buffer.resize(max_count * FLOATS_PER_INSTANCE)
	for i in max_count:
		var angle := Rng.randf_range(0.0, TAU)
		var radius := sqrt(Rng.randf()) * ARENA_RADIUS
		_positions[i] = Vector3(cos(angle) * radius, 0.6, sin(angle) * radius)
		var heading := Rng.randf_range(0.0, TAU)
		_velocities[i] = Vector3(cos(heading), 0.0, sin(heading)) * SPEED
		var base := i * FLOATS_PER_INSTANCE
		_buffer[base] = 1.0
		_buffer[base + 5] = 1.0
		_buffer[base + 10] = 1.0
		_write_origin(i)


func _set_count(count: int) -> void:
	_count = count
	_multimesh.visible_instance_count = count


func _move(delta: float) -> void:
	for i in _count:
		var next := _positions[i] + _velocities[i] * delta
		if Vector2(next.x, next.z).length() > ARENA_RADIUS:
			_velocities[i] = -_velocities[i]
			next = _positions[i]
		_travelled += _positions[i].distance_to(next) if i == 0 else 0.0
		_positions[i] = next
		_write_origin(i)


func _write_origin(i: int) -> void:
	var base := i * FLOATS_PER_INSTANCE
	var p := _positions[i]
	_buffer[base + 3] = p.x
	_buffer[base + 7] = p.y
	_buffer[base + 11] = p.z


func _build_world() -> void:
	var capsule := CapsuleMesh.new()
	capsule.radius = 0.3
	capsule.height = 1.2
	var material := StandardMaterial3D.new()
	material.albedo_color = Color(0.75, 0.2, 0.3)
	capsule.material = material
	_multimesh.transform_format = MultiMesh.TRANSFORM_3D
	_multimesh.mesh = capsule
	_multimesh.instance_count = _positions.size()
	_multimesh.buffer = _buffer
	var horde := MultiMeshInstance3D.new()
	horde.multimesh = _multimesh
	add_child(horde)

	var ground := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2.ONE * ARENA_RADIUS * 2.4
	ground.mesh = plane
	add_child(ground)

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-55.0, 30.0, 0.0)
	add_child(sun)

	var camera := Camera3D.new()
	camera.position = Vector3(0.0, 38.0, 30.0)
	camera.rotation_degrees = Vector3(-52.0, 0.0, 0.0)
	add_child(camera)
	camera.make_current()

	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color(0.08, 0.07, 0.12)
	var world_environment := WorldEnvironment.new()
	world_environment.environment = environment
	add_child(world_environment)
