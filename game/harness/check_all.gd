extends SceneTree
## Gate step (tools/gate.py): loads every script, scene and resource once, so parse errors,
## strict-typing errors and broken references land in the log. Run with
## `--headless --script res://harness/check_all.gd`. Prints "CHECK_ALL DONE ..." last;
## tools/godot.py treats a missing marker as a crash.

const SKIP_DIRS: PackedStringArray = ["res://addons", "res://.godot"]
const EXTENSIONS: PackedStringArray = ["gd", "tscn", "tres", "gdshader"]


func _initialize() -> void:
	var paths := PackedStringArray()
	_collect("res://", paths)
	var failed := 0
	for path in paths:
		var resource := ResourceLoader.load(path, "", ResourceLoader.CACHE_MODE_REUSE)
		if resource == null:
			failed += 1
			print("CHECK_ALL FAIL %s" % path)
	print("CHECK_ALL DONE files=%d failed=%d" % [paths.size(), failed])
	quit(1 if failed > 0 else 0)


func _collect(dir: String, paths: PackedStringArray) -> void:
	for sub in DirAccess.get_directories_at(dir):
		var sub_path := dir.path_join(sub)
		if sub.begins_with(".") or sub_path in SKIP_DIRS or FileAccess.file_exists(sub_path.path_join(".gdignore")):
			continue
		_collect(sub_path, paths)
	for file in DirAccess.get_files_at(dir):
		if file.get_extension() in EXTENSIONS:
			paths.append(dir.path_join(file))

