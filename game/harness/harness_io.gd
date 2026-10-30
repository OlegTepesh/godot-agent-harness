class_name HarnessIO
## File helpers for the harness: JSON out to absolute or res:// paths.


static func write_json(path: String, data: Variant) -> Error:
	var absolute := ProjectSettings.globalize_path(path)
	var dir_error := DirAccess.make_dir_recursive_absolute(absolute.get_base_dir())
	if dir_error != OK:
		push_error("HarnessIO: cannot create %s (%s)" % [absolute.get_base_dir(), error_string(dir_error)])
		return dir_error
	var file := FileAccess.open(absolute, FileAccess.WRITE)
	if file == null:
		var open_error := FileAccess.get_open_error()
		push_error("HarnessIO: cannot write %s (%s)" % [absolute, error_string(open_error)])
		return open_error
	file.store_string(JSON.stringify(data, "  ", true))
	file.close()
	return OK
