extends GdUnitTestSuite
## Rng is the only randomness in gameplay: the same seed must replay the same integers on every Godot
## version and platform. The pinned numbers come from a Python SplitMix64 (0xE220A8397B1DCDAF,
## 0x6E789E6AA1B965F4, 0x06C45D188009454F for seed 0 — the published reference outputs).


func test_pinned_outputs_match_the_reference() -> void:
	Rng.reseed(0)
	assert_array([Rng.next_u64(), Rng.next_u64(), Rng.next_u64()]).is_equal(
			[-2152535657050944081, 7960286522194355700, 487617019471545679])
	Rng.reseed(42)
	var rolls: Array[int] = []
	for i in 5:
		rolls.append(Rng.range_int(9000, 11000))
	assert_array(rolls).is_equal([10200, 9674, 9751, 10097, 9702])
	# randf is pinned by its 53 bits: × 2^53 is exact, while a float literal in GDScript may parse one ulp off
	Rng.reseed(7)
	var bits: Array[int] = []
	for i in 3:
		bits.append(int(Rng.randf() * Rng.TWO_POW_53))
	assert_array(bits).is_equal([3511274219185729, 151215513962380, 8113330931062309])
	# the float helpers ride on the same draws (a bare randf() inside Rng would be the engine's global one)
	Rng.reseed(7)
	assert_float(Rng.randf_range(-1.0, 1.0)).is_equal_approx(-0.22034050321745702, 1e-15)
	assert_array([Rng.chance(0.5), Rng.chance(0.5)]).is_equal([true, false])


func test_below_throws_away_a_draw_above_the_last_full_range() -> void:
	# seed 1, n = 2^31 + 1: the first 32-bit draw, 2433363436, is past the limit 2147483649 and must be thrown away
	# (without the rejection loop below() would return 285879787, and every later number would shift)
	Rng.reseed(1)
	assert_array([Rng.below(2147483649), Rng.below(2147483649), Rng.below(2147483649)]).is_equal(
			[1908508304, 1908102360, 1226250462])
	assert_int(Rng.next_u64()).is_equal(-3800091893662914666)


func test_pinned_forks() -> void:
	Rng.reseed(1)
	var first := Rng.fork(1)
	var second := Rng.fork(2)
	assert_array([first.next_u64(), first.next_u64(), first.next_u64()]).is_equal(
			[8614008028692990056, 633295910745529047, 847994190102014074])
	assert_array([second.next_u64(), second.next_u64(), second.next_u64()]).is_equal(
			[-6429142944794472162, 7876820519921869660, -6161341789485361938])


func test_same_seed_replays_sequence() -> void:
	Rng.reseed(42)
	var first := [Rng.next_u64(), Rng.below(100), Rng.range_int(-5, 5), Rng.chance_bp(5000), Rng.randf(),
			Rng.randi_range(0, 1000), Rng.randf_range(-1.0, 1.0), Rng.pick_index(7)]
	Rng.reseed(42)
	var second := [Rng.next_u64(), Rng.below(100), Rng.range_int(-5, 5), Rng.chance_bp(5000), Rng.randf(),
			Rng.randi_range(0, 1000), Rng.randf_range(-1.0, 1.0), Rng.pick_index(7)]
	assert_array(second).is_equal(first)


func test_different_seeds_diverge() -> void:
	Rng.reseed(1)
	var a := Rng.next_u64()
	Rng.reseed(2)
	var b := Rng.next_u64()
	assert_int(a).is_not_equal(b)


func test_bounds() -> void:
	Rng.reseed(7)
	var low_seen := false
	var high_seen := false
	for i in 2000:
		assert_int(Rng.below(1)).is_equal(0)
		assert_int(Rng.below(4294967296)).is_between(0, 4294967295)
		var value := Rng.range_int(-3, 3)
		assert_int(value).is_between(-3, 3)
		low_seen = low_seen or value == -3
		high_seen = high_seen or value == 3
		assert_int(Rng.range_int(5, 5)).is_equal(5)
		assert_int(Rng.randi_range(3, -3)).is_between(-3, 3)
		assert_int(Rng.pick_index(5)).is_between(0, 4)
		var unit := Rng.randf()
		assert_bool(unit >= 0.0 and unit < 1.0).is_true()
	assert_bool(low_seen and high_seen).is_true()


func test_chance_bp_edges_draw_one_number() -> void:
	Rng.reseed(3)
	for i in 500:
		assert_bool(Rng.chance_bp(0)).is_false()
		assert_bool(Rng.chance_bp(Rng.BP)).is_true()
	# Each chance_bp draws exactly one below(BP), whatever the chance: a 0% roll never shifts later rolls.
	Rng.reseed(3)
	var with_rolls: Array[int] = []
	for i in 10:
		Rng.chance_bp(0)
		with_rolls.append(Rng.below(1000))
	Rng.reseed(3)
	var plain: Array[int] = []
	for i in 10:
		Rng.below(Rng.BP)
		plain.append(Rng.below(1000))
	assert_array(with_rolls).is_equal(plain)


func test_forks_are_independent() -> void:
	Rng.reseed(11)
	var bots := Rng.fork(1)
	var expected := [bots.next_u64(), bots.next_u64(), bots.next_u64()]
	Rng.reseed(11)
	for i in 100:
		Rng.next_u64()  # the rules drew more numbers this time…
	var again := Rng.fork(1)
	assert_array([again.next_u64(), again.next_u64(), again.next_u64()]).is_equal(expected)  # …the bots did not move
	Rng.reseed(11)
	var rules := [Rng.next_u64(), Rng.next_u64()]
	Rng.reseed(11)
	var busy := Rng.fork(1)
	for i in 100:
		busy.next_u64()  # the bots drew a lot…
	assert_array([Rng.next_u64(), Rng.next_u64()]).is_equal(rules)  # …the rules did not move
	assert_int(Rng.fork(1).next_u64()).is_not_equal(Rng.fork(2).next_u64())
	assert_int(Rng.fork(1).fork(1).next_u64()).is_not_equal(Rng.fork(1).next_u64())


func test_no_gross_bias() -> void:
	Rng.reseed(5)
	var counts: Array[int] = [0, 0, 0, 0, 0, 0]
	for i in 60000:
		counts[Rng.below(6)] += 1
	for count in counts:
		assert_int(count).is_between(9500, 10500)  # 10000 expected, sd ≈ 91
	var hits := 0
	var total := 0.0
	for i in 20000:
		hits += 1 if Rng.chance_bp(2500) else 0
		total += Rng.randf()
	assert_int(hits).is_between(4700, 5300)  # 5000 expected, sd ≈ 61
	assert_float(total / 20000.0).is_between(0.49, 0.51)  # sd ≈ 0.002
