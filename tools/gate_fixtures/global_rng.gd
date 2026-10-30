extends Node
## Gameplay code using the global RNG: a seed would no longer replay the run.


func roll() -> float:
	return randf()
