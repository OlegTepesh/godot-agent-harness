class_name HarnessPerf
extends Node
## Records raw per-frame timings into labelled steps; tools/perf.py computes percentiles.
## Frames recorded while the current label is empty are dropped (warm-up, settling).

var _viewport_rid: RID
var _steps: Array[Dictionary] = []
var _current: Dictionary = {}
var _last_usec := 0


func start(viewport_rid: RID) -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_viewport_rid = viewport_rid
	RenderingServer.viewport_set_measure_render_time(_viewport_rid, true)
	_last_usec = Time.get_ticks_usec()


func begin_step(label: String, info: Dictionary) -> void:
	_current = {}
	if label.is_empty():
		return
	_current = {
		"label": label,
		"info": info,
		"frame_ms": PackedFloat32Array(),
		"process_ms": PackedFloat32Array(),
		"physics_ms": PackedFloat32Array(),
		"render_cpu_ms": PackedFloat32Array(),
		"gpu_ms": PackedFloat32Array(),
		"draw_calls": PackedFloat32Array(),
		"objects": PackedFloat32Array(),
		"systems": {},
	}
	_steps.append(_current)


func record_system(system: String, ms: float) -> void:
	if _current.is_empty():
		return
	var systems: Dictionary = _current["systems"]
	if not systems.has(system):
		systems[system] = PackedFloat32Array()
	var samples: PackedFloat32Array = systems[system]
	samples.append(ms)
	systems[system] = samples


func _process(_delta: float) -> void:
	var now := Time.get_ticks_usec()
	var frame_ms := (now - _last_usec) / 1000.0
	_last_usec = now
	if _current.is_empty():
		return
	_append("frame_ms", frame_ms)
	_append("process_ms", Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0)
	_append("physics_ms", Performance.get_monitor(Performance.TIME_PHYSICS_PROCESS) * 1000.0)
	_append("render_cpu_ms", RenderingServer.viewport_get_measured_render_time_cpu(_viewport_rid)
			+ RenderingServer.get_frame_setup_time_cpu())
	_append("gpu_ms", RenderingServer.viewport_get_measured_render_time_gpu(_viewport_rid))
	_append("draw_calls", Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME))
	_append("objects", Performance.get_monitor(Performance.RENDER_TOTAL_OBJECTS_IN_FRAME))


func write(path: String, meta: Dictionary) -> Error:
	var data := meta.duplicate()
	data["steps"] = _steps
	return HarnessIO.write_json(path, data)


func _append(key: String, value: float) -> void:
	var samples: PackedFloat32Array = _current[key]
	samples.append(value)
	_current[key] = samples
