class_name Rng
## The only source of randomness in gameplay code: one seeded generator, so a seed replays a run.
## Global randf()/randi()/randomize() are banned by tools/lint_resources.py outside this file.

static var _generator := RandomNumberGenerator.new()


static func _static_init() -> void:
	_generator.randomize()


static func reseed(seed_value: int) -> void:
	_generator.seed = seed_value


static func randf() -> float:
	return _generator.randf()


static func randf_range(from: float, to: float) -> float:
	return _generator.randf_range(from, to)


static func randi_range(from: int, to: int) -> int:
	return _generator.randi_range(from, to)


static func randfn(mean: float, deviation: float) -> float:
	return _generator.randfn(mean, deviation)


## True with probability p (0..1).
static func chance(p: float) -> bool:
	return _generator.randf() < p


## Random index into a collection of the given size; size must be > 0.
static func pick_index(size: int) -> int:
	return _generator.randi_range(0, size - 1)
