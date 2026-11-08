extends HarnessScenario
## Boots the project's main scene (application/run/main_scene) and lets it run;
## fails if it is not set, does not load or leaves the tree.

var _main: Node
var _main_path := ""
var _frames_at_start := 0


func setup() -> void:
	_main_path = ProjectSettings.get_setting("application/run/main_scene", "")
	if _main_path.is_empty():
		fail_now("the project has no main scene (application/run/main_scene)")
		return
	var packed := load(_main_path) as PackedScene
	if packed == null:
		fail_now("the main scene %s did not load" % _main_path)
		return
	_main = packed.instantiate()
	add_child(_main)
	_frames_at_start = Engine.get_process_frames()


func planned_ticks() -> int:
	return 120


func collect_state() -> Dictionary:
	return {
		"main_scene": _main_path,
		"main_alive": is_instance_valid(_main) and _main.is_inside_tree(),
		"process_frames": Engine.get_process_frames() - _frames_at_start,
	}


func evaluate(state: Dictionary) -> void:
	var main_alive: bool = state["main_alive"]
	var process_frames: int = state["process_frames"]
	expect(main_alive, "the main scene is not in the tree")
	expect(process_frames > 0, "no frames were processed")
