<!-- godot-harness:start — `harness.py install` updates this section; write the project's pitfalls in the project section below the markers -->
# Godot 4.7 for the agent: reference and pitfalls

Read it before an unfamiliar API. It holds only what the model gets wrong or what was verified in practice (Godot 4.7.1, macOS). A pitfall that had to be worked around twice goes into the project section at the end of the file: `harness.py install` does not touch it. A pitfall of Godot itself, not of the project, goes into the godot-agent-harness template too, so other projects get it.

## Godot 3 → Godot 4

Models write Godot 3 API out of habit. The guard hook and the linter catch it before a run (the list is in `tools/common.py`).

| Godot 3 | Godot 4.7 |
|---|---|
| `yield(obj, "signal")` | `await obj.signal` |
| `export var x = 1` | `@export var x: int = 1` |
| `onready var n = $N` | `@onready var n: Node3D = $N` |
| `tool` | `@tool` |
| `setget` | `var x: int: set(value): …` / `get: …` |
| `scene.instance()` | `scene.instantiate()` |
| `connect("sig", self, "_on")` | `sig.connect(_on)` |
| `Spatial`, `KinematicBody`, `MeshInstance` | `Node3D`, `CharacterBody3D`, `MeshInstance3D` |
| `SpatialMaterial` | `StandardMaterial3D` |
| `Position3D` | `Marker3D` |
| `PoolVector3Array` etc. | `PackedVector3Array` |
| `rand_range`, `randi()` | only `Rng.randf_range()`, `Rng.randi_range()` (the harness's service) |
| `deg2rad`, `stepify`, `str2var` | `deg_to_rad`, `snappedf`, `str_to_var` |
| `OS.get_ticks_msec()` | `Time.get_ticks_msec()` |
| `File.new()`, `Directory.new()` | `FileAccess.open()`, `DirAccess.open()` |
| `Tween.new()` | `create_tween()` |

## Strict typing: pitfalls (verified)

The project's `[debug]` settings turn warnings into parse errors.

- **`:=` from a Variant.** `var s := load(path).instantiate()` is an error: `load()` returns `Resource`, the type cannot be inferred. Right:
  ```gdscript
  var packed := load(path) as PackedScene
  var node := packed.instantiate()
  ```
- **A constructor from a Variant.** `int(d["k"])`, `float(d["k"])`, `bool(d["k"])`, `Vector2(a[0], a[1])` — the "supertype Variant" error. Right: `var k: int = d["k"]` (assigning a Variant to a typed variable is allowed).
- **An untyped loop.** `for x in untyped_array:` — the "iterator has no static type" error. Write `for x: String in …` or make the array typed (`PackedStringArray`, `Array[String]`).
- **Array constants** are declared with a type: `const NAMES: PackedStringArray = ["a", "b"]`.
- **A dictionary constant with Packed values from literals is empty inside.** `const D: Dictionary[String, PackedStringArray] = {"a": ["x"]}` prints as `{"a": ["x"]}`, but `D["a"].size()` is 0, and a loop over the value visits nothing (verified on 4.7.1). Make the values `Array`: `Dictionary[String, Array]`, and when reading — `var fields: Array = D[key]` and `for f: String in fields`.
- **A method call on a Variant** (`dict.some.size()`) is an error: put the value into a typed variable first.
- **`script.new()` returns a Variant.** Do `var obj: Object = script.new()`, then `obj as MyClass`. An `as` cast from a Variant is the `unsafe_cast` error.
- **A new `class_name`** is invisible to other scripts until `--import`. The hook and the gate import by themselves. Without the import you get a cascade of false "not present on Variant" errors.
- **A lambda captures a local variable by value.** After `var hit: bool = false` and `sig.connect(func() -> void: hit = true)` the outer `hit` stays `false`. It hits tests and scenarios on signals most often. With `confusable_capture_reassignment=2` it is the parse error "Reassigning lambda capture does not modify the outer local variable". Keep shared state in a reference type: `var state: Dictionary = {"hit": false}`, and `state["hit"] = true` in the lambda.
- **An override inherits the return type (4.7).** If the parent has `func value() -> int`, an override without `return` gives "Not all code paths return a value", even when no type is written on it.

## Integers and determinism (verified on 4.7.1)

- **`int` is signed 64-bit and wraps silently:** `9223372036854775807 + 1` is `-9223372036854775808`, a product wraps the same way. `>>` keeps the sign (`-8 >> 1` is `-4`); a logical shift needs a mask. On constants a negative `>>` is a parse error.
- **A hex literal above `0x7FFFFFFFFFFFFFFF`** prints `ERROR: Cannot represent … as a 64-bit signed integer` and becomes `9223372036854775807`. Write such constants as signed decimals (`0x9E3779B97F4A7C15` is `-7046029254386353131`).
- **A float literal may parse one ulp off.** `-0.22034050321745702` and `0.38982974839127150` do not give the nearest double, though Python's `repr` round-trips them. Do not pin exact floats in tests: pin the integer behind them or compare with a tolerance.
- **A bare call takes the global function over the class's own method of the same name.** Inside a class with `func randf()`, a plain `randf()` calls `@GlobalScope.randf()`, silently. Write `self.randf()`.
- **Rules that must replay on every machine use the integer API of `Rng`** (`below`, `range_int`, `chance_bp` in basis points, `pick_index`) and integer math. Float functions (`sin`, `pow`, `exp`…) depend on the platform's math library, and the engine's `RandomNumberGenerator` is an implementation detail: neither is promised to give the same bits elsewhere (a rule, not a measurement — only macOS was checked).

## Godot 4.4–4.7: what the model knows poorly

Verified on 4.7.1 (macOS):

- **Writing an element of a Packed array does not call the property's setter.** `arr[i] = v` changes the array silently; the setter runs only when the whole array is assigned. If a change needs a reaction, assign the whole array or call the handler yourself.
- **IK came back in 4.6** as nodes derived from `SkeletonModifier3D`: `TwoBoneIK3D`, `FABRIK3D`, `CCDIK3D`, `JacobianIK3D`, `SplineIK3D`. They go as children of `Skeleton3D`.
- **`LookAtModifier3D.relative` is `false` by default** (it was `true` before 4.7).
- **`AudioStreamPlayer3D.area_mask` is `0` by default.** An `Area3D` with `audio_bus_override` does not affect the sound until the mask gets layer 1 back.
- **Mouse and keyboard are no longer device `0`:** their `InputEvent.device` is `DEVICE_ID_MOUSE` (32) and `DEVICE_ID_KEYBOARD` (16), and `0` can be a gamepad. Tell the source of an event by its type (`event is InputEventKey`).
- **ripgrep has no `gdscript` type.** `rg --type gdscript` fails with "unrecognized file type"; `.gd` belongs to the GAP language. Search by the glob `*.gd`.

From the migration guide and release notes, not verifiable on a Mac:

- **Since 4.6 Windows defaults to D3D12, not Vulkan.** The macOS build shows `rendering/rendering_device/driver.windows` = `vulkan` as the default, so it has to be checked on Windows. Shaders and perf on the target machine go through D3D12 unless the project sets otherwise.
- **Since 4.6 glow is computed before tonemapping.** A scene with glow looks different from examples for 4.5 and earlier.
- **Windows, 4.7.1 and 4.7.2:** the first `--import` of a fresh clone crashed with code 139 in 3 of 17 runs, a repeat passed (an observation of Claude Code Game Studios, 2026-10-17).

## Running the engine (verified)

- `--check-only` exits 0 even on parse errors. `load()` of a broken script does not return `null` either. The verdict comes only from the log; `tools/godot.py` does that.
- Errors go to stderr as `SCRIPT ERROR: Parse Error: …` followed by `at: GDScript::reload (res://path.gd:12)`.
- `--headless` renders nothing, shaders are not really compiled. The picture and shader errors exist only in a windowed run. macOS has no xvfb, the window appears on screen.
- `--write-movie <path.png> --fixed-fps 30` writes a PNG sequence that is the same on every run. The first frame renders before `_process`: set the camera in the scenario's `setup()`.
- **The size of Movie Maker's file comes from the project settings, not from the window.**
  - The size is taken from `display/window/size/viewport_width/height`. If the stretch mode is not `viewport`, `window_width/height_override` takes priority.
  - `--resolution` changes only the window. A window frame of another size is cropped in the centre and stretched: a 960×960 square is written as 16:9.
  - `tools/capture.py` writes that size into a temporary `override.cfg` for the run. It changes `window_*_override`, not the viewport size: otherwise, with `canvas_items` stretching, the UI scale would change. Only in the `viewport` mode is there no other way.
- **macOS does not draw a window covered by other windows, and Movie Maker keeps writing the last frame.** The frames freeze, the simulation goes on.
  - So `capture.py` starts the window on top of the others (`--always-on-top`) and warns about a series of identical frames.
  - On-top does not help if the window is on another desktop or the screen fell asleep.
- `--fixed-fps 60` without a window runs the simulation faster than real time.
- GPU time (`RenderingServer.viewport_get_measured_render_time_gpu`) on Metal in 4.7.1 comes as zero. Perf is judged by frame time.
- On a fatal error on macOS Godot can hang in a system dialog. So every call in `tools/godot.py` has a timeout.
- Godot processes run strictly one at a time (the lock in `tools/godot.py`). Parallel runs break the measurements.

## GdUnit4 6.2.2 (verified)

- The runner: `-s -d --remote-debug tcp://127.0.0.1:0 res://addons/gdUnit4/bin/GdUnitCmdTool.gd -a <dir> -c --ignoreHeadlessMode -rd <path> -rc 1`. The gate builds this command itself.
- The `--remote-debug …:0` trick keeps a parse error from taking the process into the interactive `debug>`. Its two ERROR lines are in the allowlist.
- GdUnit glues an absolute `-rd` path to the project root. Pass a path relative to the Godot project folder (the gate does).
- "No test cases found" exits 0. The gate counts zero tests as red and watches that their number does not drop.
- A test that passes but leaves a node outside the tree exits 101 ("possible orphan nodes"), and the JUnit report does not show it. The gate reads the warning from the log and turns red.
- GdUnit honestly marks a failure after `await` and a method call on `null` as FAILED/ERROR (verified by the self-test fixtures).

## Harness: writing a scenario

```gdscript
extends HarnessScenario
## What the scenario checks, in one line.

func setup() -> void:            # build the world, place the camera
	pass

func planned_ticks() -> int:     # the duration, unless a flag sets it
	return 600

func on_tick(tick: int) -> void: # a simulation step (fixed 60 Hz tick)
	pass

func collect_state() -> Dictionary:
	return {"killed": _killed}

func digest_source() -> Dictionary:  # what must match for the same seed
	return {"killed": _killed}

func evaluate(state: Dictionary) -> void:
	var killed: int = state["killed"]
	expect(killed > 0, "nobody was killed — no combat happened")
```

- A scenario without a single `expect()` fails.
- `perf_step("n=1000", {"count": 1000})` opens a measurement step; an empty label is the warm-up. `perf_system("move", ms)` adds a system's time to the breakdown.
- `mark("boss")` marks a frame for the `/capture` contact sheet.
- A scenario reads its flags through `options.get_int("steps", 300)` and the like.
- A new scenario goes into `tools/scenarios.json`, or into `not_in_gate` with the reason: otherwise the linter is red.

## Scenes and resources as text

- Write `ext_resource` with `path="res://…"` and without `uid` — Godot sets the UID. The linter checks someone else's UID against `.uid`/`.import`.
- The `id`s of `ext_resource` and `sub_resource` are unique within a file. A node's parent (`parent="A/B"`) is declared above it.
- Build complex structures in code and keep `.tscn` files short: so they are easier to lint and review.
<!-- godot-harness:end -->

## Project pitfalls

Pitfalls found in this project. The section belongs to the project: `harness.py install` updates only the text between the markers above.
