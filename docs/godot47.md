<!-- godot-harness:start — секцию обновляет `harness.py install`; ловушки проекта пиши в раздел «Ловушки проекта» ниже маркеров -->
# Godot 4.7 для агента: справочник и ловушки

Читай перед незнакомым API. Здесь только то, в чём модель ошибается, или то, что проверено на практике (Godot 4.7.1, macOS). Если ловушку пришлось обходить дважды, допиши её в раздел «Ловушки проекта» в конце файла: `harness.py install` его не трогает. Ловушку самого Godot, а не проекта, перенеси и в шаблон godot-harness, чтобы её получили другие проекты.

## Godot 3 → Godot 4

Модели по привычке пишут API Godot 3. Guard-хук и линтер ловят это до запуска (список в `tools/common.py`).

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
| `PoolVector3Array` и т. п. | `PackedVector3Array` |
| `rand_range`, `randi()` | только `Rng.randf_range()`, `Rng.randi_range()` (сервис обвязки) |
| `deg2rad`, `stepify`, `str2var` | `deg_to_rad`, `snappedf`, `str_to_var` |
| `OS.get_ticks_msec()` | `Time.get_ticks_msec()` |
| `File.new()`, `Directory.new()` | `FileAccess.open()`, `DirAccess.open()` |
| `Tween.new()` | `create_tween()` |

## Строгая типизация: ловушки (проверено)

Настройки в `[debug]` проекта превращают предупреждения в ошибки разбора.

- **`:=` от Variant.** `var s := load(path).instantiate()` — ошибка: `load()` возвращает `Resource`, тип не выводится. Правильно:
  ```gdscript
  var packed := load(path) as PackedScene
  var node := packed.instantiate()
  ```
- **Конструктор от Variant.** `int(d["k"])`, `float(d["k"])`, `bool(d["k"])`, `Vector2(a[0], a[1])` — ошибка «supertype Variant». Правильно: `var k: int = d["k"]` (присваивание Variant типизированной переменной разрешено).
- **Нетипизированный цикл.** `for x in untyped_array:` — ошибка «iterator has no static type». Пиши `for x: String in …` или делай массив типизированным (`PackedStringArray`, `Array[String]`).
- **Константы-массивы** объявляй с типом: `const NAMES: PackedStringArray = ["a", "b"]`.
- **Константа-словарь с Packed-значениями из литералов пуста внутри.** `const D: Dictionary[String, PackedStringArray] = {"a": ["x"]}` печатается как `{"a": ["x"]}`, но `D["a"].size()` — 0, и цикл по значению ничего не обходит (проверено на 4.7.1). Значения делай `Array`: `Dictionary[String, Array]`, при чтении — `var fields: Array = D[key]` и `for f: String in fields`.
- **Вызов метода на Variant** (`dict.some.size()`) — ошибка: сначала положи значение в типизированную переменную.
- **`script.new()` возвращает Variant.** Делай `var obj: Object = script.new()`, затем `obj as MyClass`. Приведение `as` от Variant — ошибка `unsafe_cast`.
- **Новый `class_name`** невидим другим скриптам до `--import`. Хук и гейт делают импорт сами. Без импорта получишь каскад ложных ошибок «not present on Variant».
- **Лямбда захватывает локальную переменную по значению.** После `var hit: bool = false` и `sig.connect(func() -> void: hit = true)` внешний `hit` останется `false`. Чаще всего это бьёт по тестам и сценариям на сигналах. С `confusable_capture_reassignment=2` это ошибка разбора «Reassigning lambda capture does not modify the outer local variable». Общее состояние держи в ссылочном типе: `var state: Dictionary = {"hit": false}`, в лямбде — `state["hit"] = true`.
- **Переопределение наследует тип возврата (4.7).** Если у родителя `func value() -> int`, переопределение без `return` даёт «Not all code paths return a value», даже когда тип у него не написан.

## Godot 4.4–4.7: что модель знает плохо

Проверено на 4.7.1 (macOS):

- **Запись элемента Packed-массива не вызывает сеттер свойства.** `arr[i] = v` меняет массив молча, сеттер срабатывает только на присваивание массива целиком. Если на изменение нужна реакция, присваивай массив целиком или вызывай обработчик сам.
- **IK вернулся в 4.6** нодами-наследниками `SkeletonModifier3D`: `TwoBoneIK3D`, `FABRIK3D`, `CCDIK3D`, `JacobianIK3D`, `SplineIK3D`. Ставятся дочерними к `Skeleton3D`.
- **`LookAtModifier3D.relative` по умолчанию `false`** (до 4.7 было `true`).
- **`AudioStreamPlayer3D.area_mask` по умолчанию `0`.** `Area3D` с `audio_bus_override` на звук не действует, пока маске не вернут слой 1.
- **Мышь и клавиатура больше не устройство `0`:** `InputEvent.device` у них `DEVICE_ID_MOUSE` (32) и `DEVICE_ID_KEYBOARD` (16), а `0` бывает у геймпада. Источник события определяй по типу (`event is InputEventKey`).
- **ripgrep не знает типа `gdscript`.** `rg --type gdscript` падает с «unrecognized file type», `.gd` числится за языком GAP. Ищи по glob `*.gd`.

Из migration guide и release notes, на Mac не проверить:

- **С 4.6 на Windows по умолчанию D3D12, а не Vulkan.** Сборка для macOS показывает умолчание `rendering/rendering_device/driver.windows` = `vulkan`, поэтому проверять надо на Windows. Шейдеры и перф на целевой машине идут через D3D12, если проект не задал другое.
- **С 4.6 glow считается до тонмаппинга.** Сцена с glow выглядит иначе, чем в примерах для 4.5 и раньше.
- **Windows, 4.7.1 и 4.7.2:** первый `--import` свежего клона падал с кодом 139 в 3 из 17 прогонов, повтор проходил (наблюдение Claude Code Game Studios, 2026-10-17).

## Запуск движка (проверено)

- `--check-only` возвращает код 0 даже при ошибках разбора. `load()` сломанного скрипта тоже не возвращает `null`. Вердикт берётся только из лога; это делает `tools/godot.py`.
- Ошибки идут в stderr в формате `SCRIPT ERROR: Parse Error: …` и следующей строкой `at: GDScript::reload (res://path.gd:12)`.
- `--headless` ничего не рендерит, шейдеры не компилируются по-настоящему. Картинка и ошибки шейдеров — только в запуске с окном. На macOS нет xvfb, окно появляется на экране.
- `--write-movie <путь.png> --fixed-fps 30` пишет последовательность PNG, одинаковую при каждом прогоне. Первый кадр рендерится до `_process`: камеру ставь в `setup()` сценария.
- **Размер файла Movie Maker задают настройки проекта, а не окно.**
  - Размер берётся из `display/window/size/viewport_width/height`. Если режим растяжения не `viewport`, приоритет у `window_width/height_override`.
  - `--resolution` меняет только окно. Кадр окна другого размера обрезается по центру и растягивается: квадрат 960×960 записывается в 16:9.
  - `tools/capture.py` на время прогона пишет этот размер во временный `override.cfg`. Меняется `window_*_override`, а не размер вьюпорта: иначе при растяжении `canvas_items` поменялся бы масштаб интерфейса. Только в режиме `viewport` другого способа нет.
- **Окно, закрытое другими окнами, macOS не рисует, а Movie Maker продолжает писать последний кадр.** Кадры застывают, симуляция идёт дальше.
  - Поэтому `capture.py` запускает окно поверх других (`--always-on-top`) и предупреждает о серии одинаковых кадров.
  - Поверх других не спасает, если окно на другом рабочем столе или экран уснул.
- `--fixed-fps 60` без окна гонит симуляцию быстрее реального времени.
- Время GPU (`RenderingServer.viewport_get_measured_render_time_gpu`) на Metal в 4.7.1 приходит нулём. Перф судим по времени кадра.
- При фатальной ошибке на macOS Godot может повиснуть в системном диалоге. Поэтому таймауты стоят на каждом вызове в `tools/godot.py`.
- Процессы Godot идут строго по одному (замок в `tools/godot.py`). Параллельные прогоны ломают замеры.

## GdUnit4 6.2.2 (проверено)

- Раннер: `-s -d --remote-debug tcp://127.0.0.1:0 res://addons/gdUnit4/bin/GdUnitCmdTool.gd -a <dir> -c --ignoreHeadlessMode -rd <путь> -rc 1`. Гейт собирает эту команду сам.
- Трюк с `--remote-debug …:0` не даёт ошибке разбора увести процесс в интерактивный `debug>`. Две строки ERROR от него в белом списке.
- `-rd` с абсолютным путём GdUnit склеивает с корнем проекта. Передавай путь относительно папки Godot-проекта (гейт так и делает).
- «No test cases found» завершается с кодом 0. Гейт считает ноль тестов красным и следит, чтобы их число не падало.
- Падение после `await` и вызов метода на `null` GdUnit честно отмечает как FAILED/ERROR (проверено фикстурами самотеста).

## Харнесс: как писать сценарий

```gdscript
extends HarnessScenario
## Что проверяет сценарий одной строкой.

func setup() -> void:            # построить мир, поставить камеру
	pass

func planned_ticks() -> int:     # длительность, если не задана флагом
	return 600

func on_tick(tick: int) -> void: # шаг симуляции (фиксированный тик 60 Гц)
	pass

func collect_state() -> Dictionary:
	return {"killed": _killed}

func digest_source() -> Dictionary:  # то, что обязано совпадать при одном сиде
	return {"killed": _killed}

func evaluate(state: Dictionary) -> void:
	var killed: int = state["killed"]
	expect(killed > 0, "никто не убит — бой не шёл")
```

- Без единого `expect()` сценарий падает.
- `perf_step("n=1000", {"count": 1000})` открывает ступень замера, пустая метка — прогрев. `perf_system("move", ms)` добавляет время системы в разбивку.
- `mark("boss")` отмечает кадр для контактного листа `/capture`.
- Сценарий читает свои флаги через `options.get_int("steps", 300)` и т. п.

## Сцены и ресурсы как текст

- `ext_resource` пиши с `path="res://…"` и без `uid` — UID проставит Godot. Чужой UID линтер сверяет с `.uid`/`.import`.
- `id` у `ext_resource` и `sub_resource` уникальны внутри файла. Родитель ноды (`parent="A/B"`) объявлен выше.
- Сложные структуры собирай кодом, а `.tscn` держи короткими: так их проще проверять линтером и ревьюить.
<!-- godot-harness:end -->

## Ловушки проекта

Ловушки, найденные в этом проекте. Раздел принадлежит проекту: `harness.py install` обновляет только текст между маркерами выше.
