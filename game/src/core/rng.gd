class_name Rng
## The only source of randomness in gameplay code: one seeded generator, so a seed replays a run.
## Global randf()/randi()/randomize() are banned by tools/lint_resources.py outside this file.
##
## SplitMix64 on 64-bit ints, written here rather than taken from the engine: RandomNumberGenerator is
## PCG32, an implementation detail Godot may change, and its API is float. The integer API below is built to
## give the same numbers for the same seed whatever the Godot version and platform (verified on Godot 4.7.1,
## macOS arm64 only) — rules, damage, economy, bots:
##   next_u64() · below(n) · range_int(lo, hi) · chance_bp(bp) · pick_index(size)
## The float helpers randf() · randf_range() · randi_range() · chance() sit on top of it (randf takes the
## top 53 bits). Float arithmetic beyond + - * / (sin, pow, sqrt…) is not promised to match across
## platforms: keep it out of the rules.
##
## Streams: fork(id) gives an independent Rng.Stream derived from the run seed and the id, not from
## how many numbers were drawn. A bot policy on its own stream never shifts the numbers of the rules:
##   var bots := Rng.fork(STREAM_BOTS)   # keep it; every fork() call starts the stream over
##   var move := bots.pick_index(moves.size())
##
## Constants are signed decimals: Godot 4.7 cannot parse a hex literal above 0x7FFFFFFFFFFFFFFF (an ERROR
## and a clamped value). int arithmetic wraps at 64 bits and >> keeps the sign, hence the masks.

const BP := 10000  ## basis points: 10000 = 100%, 1 bp = 0.01%
const GAMMA := -7046029254386353131  # 0x9E3779B97F4A7C15
const MIX_1 := -4658895280553007687  # 0xBF58476D1CE4E5B9
const MIX_2 := -7723592293110705685  # 0x94D049BB133111EB
const SPAN_32 := 4294967296  # 2^32: below() draws from the top 32 bits
const MASK_32 := 0xFFFFFFFF
const MASK_53 := 0x1FFFFFFFFFFFFF
const TWO_POW_53 := 9007199254740992.0

static var _main: Stream


static func _static_init() -> void:
	var entropy := RandomNumberGenerator.new()
	entropy.randomize()  # a run without --seed is random; the harness reseeds every scenario
	reseed((entropy.randi() << 32) | entropy.randi())


static func reseed(seed_value: int) -> void:
	_main = Stream.new(seed_value)


## An independent stream of the current seed: the same (seed, id) always gives the same numbers.
static func fork(stream_id: int) -> Stream:
	return _main.fork(stream_id)


## 64 random bits as a signed int.
static func next_u64() -> int:
	return _main.next_u64()


## 0 <= result < n, without modulo bias; 0 < n <= 2^32.
static func below(n: int) -> int:
	return _main.below(n)


## lo <= result <= hi; the span hi - lo + 1 is at most 2^32 (below() draws 32 bits).
static func range_int(lo: int, hi: int) -> int:
	return _main.range_int(lo, hi)


## True with a chance of bp basis points (2500 = 25%). Always one bounded draw below(BP), whatever bp is; that
## draw may take more than one raw 64-bit output when below() throws a value away.
static func chance_bp(bp: int) -> bool:
	return _main.chance_bp(bp)


## Random index into a collection of the given size; size must be > 0.
static func pick_index(size: int) -> int:
	return _main.pick_index(size)


## 0.0 <= result < 1.0, from the top 53 bits.
static func randf() -> float:
	return _main.randf()


static func randf_range(from: float, to: float) -> float:
	return _main.randf_range(from, to)


## from..to inclusive, in either order (as RandomNumberGenerator.randi_range).
static func randi_range(from: int, to: int) -> int:
	return _main.randi_range(from, to)


## True with probability p (0..1).
static func chance(p: float) -> bool:
	return _main.chance(p)


## One SplitMix64 generator. Rng's static functions use the main one; fork() makes more.
class Stream:
	var _seed: int
	var _state: int

	func _init(seed_value: int) -> void:
		_seed = seed_value
		_state = seed_value

	func next_u64() -> int:
		_state += GAMMA
		var z := _state
		z = (z ^ ((z >> 30) & 0x3FFFFFFFF)) * MIX_1
		z = (z ^ ((z >> 27) & 0x1FFFFFFFFF)) * MIX_2
		return z ^ ((z >> 31) & 0x1FFFFFFFF)

	func below(n: int) -> int:
		if n <= 0 or n > SPAN_32:
			push_error("Rng.below(%d): n must be in 1..%d" % [n, SPAN_32])
			return 0
		var limit := SPAN_32 - SPAN_32 % n
		var x := (next_u64() >> 32) & MASK_32
		while x >= limit:
			x = (next_u64() >> 32) & MASK_32
		return x % n

	func range_int(lo: int, hi: int) -> int:
		if hi < lo:
			push_error("Rng.range_int(%d, %d): hi is below lo" % [lo, hi])
			return lo
		return lo + below(hi - lo + 1)

	func chance_bp(bp: int) -> bool:
		return below(BP) < bp

	func pick_index(size: int) -> int:
		return below(size)

	func randf() -> float:
		return float((next_u64() >> 11) & MASK_53) / TWO_POW_53

	# self.: a bare randf() here is the engine's global randf(), not this method (verified on 4.7.1)
	func randf_range(from: float, to: float) -> float:
		return from + (to - from) * self.randf()

	func randi_range(from: int, to: int) -> int:
		return range_int(mini(from, to), maxi(from, to))

	func chance(p: float) -> bool:
		return self.randf() < p

	## The child's seed is output number stream_id + 1 of a generator on this stream's seed: it depends
	## on the seed and the id only, never on how far this stream has been drawn.
	func fork(stream_id: int) -> Stream:
		var probe := Stream.new(_seed + stream_id * GAMMA)
		return Stream.new(probe.next_u64())
