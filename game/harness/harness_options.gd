class_name HarnessOptions
extends RefCounted
## Harness flags from the command line after `--`, e.g. `-- --scenario=perf_probe --seed=7`.
## `--key=value` stores the value, a bare `--flag` stores "true", anything else is ignored.

var values: Dictionary[String, String] = {}


static func parse(args: PackedStringArray) -> HarnessOptions:
	var options := HarnessOptions.new()
	for arg in args:
		if not arg.begins_with("--") or arg.length() <= 2:
			continue
		var body := arg.substr(2)
		var eq := body.find("=")
		if eq == -1:
			options.values[body] = "true"
		else:
			options.values[body.left(eq)] = body.substr(eq + 1)
	return options


func has(key: String) -> bool:
	return values.has(key)


func get_string(key: String, default: String) -> String:
	return values.get(key, default)


func get_int(key: String, default: int) -> int:
	return values[key].to_int() if values.has(key) else default


func get_float(key: String, default: float) -> float:
	return values[key].to_float() if values.has(key) else default


## Comma-separated integers, e.g. --steps=300,600,1000.
func get_int_list(key: String, default: PackedInt32Array) -> PackedInt32Array:
	if not values.has(key):
		return default
	var result := PackedInt32Array()
	for part in values[key].split(",", false):
		result.append(part.strip_edges().to_int())
	return result
