extends GdUnitTestSuite
## Harness flags come only from `--key=value` / `--flag` arguments after `--`.


func test_parses_values_and_flags() -> void:
	var options := HarnessOptions.parse(PackedStringArray(
			["--scenario=perf_probe", "--seed=7", "--verbose", "positional", "--"]))
	assert_str(options.get_string("scenario", "")).is_equal("perf_probe")
	assert_int(options.get_int("seed", 0)).is_equal(7)
	assert_bool(options.has("verbose")).is_true()
	assert_bool(options.has("positional")).is_false()


func test_defaults_when_missing() -> void:
	var options := HarnessOptions.parse(PackedStringArray())
	assert_int(options.get_int("seed", 3)).is_equal(3)
	assert_float(options.get_float("seconds", 1.5)).is_equal(1.5)
	assert_array(Array(options.get_int_list("steps", PackedInt32Array([300])))).is_equal([300])


func test_int_list() -> void:
	var options := HarnessOptions.parse(PackedStringArray(["--steps=300, 600,1000"]))
	assert_array(Array(options.get_int_list("steps", PackedInt32Array()))).is_equal([300, 600, 1000])
