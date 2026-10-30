extends GdUnitTestSuite
## Rng is the only randomness in gameplay: the same seed must replay the same sequence.


func test_same_seed_replays_sequence() -> void:
	Rng.reseed(42)
	var first := [Rng.randf(), Rng.randi_range(0, 1000), Rng.randf_range(-1.0, 1.0)]
	Rng.reseed(42)
	var second := [Rng.randf(), Rng.randi_range(0, 1000), Rng.randf_range(-1.0, 1.0)]
	assert_array(second).is_equal(first)


func test_different_seeds_diverge() -> void:
	Rng.reseed(1)
	var a := Rng.randf()
	Rng.reseed(2)
	var b := Rng.randf()
	assert_float(a).is_not_equal(b)


func test_pick_index_stays_in_range() -> void:
	Rng.reseed(7)
	for i in 200:
		assert_int(Rng.pick_index(5)).is_between(0, 4)
