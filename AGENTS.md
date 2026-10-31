# <Название игры> — правила для агентов

<Одно-три предложения: жанр, стиль, масштаб (сколько объектов в кадре), целевые платформы, на чём идёт разработка. Почти весь код пишет агент.>

Документы проекта: <концепция — PROJECT.md, графика — …>.

<!-- godot-harness:start — секцию обновляет `harness.py install`; проектное пиши выше или ниже маркеров -->
**Порядок работы — `docs/flow.md`. Он обязателен для Claude Code и Codex.** Устройство обвязки описано в `docs/harness.md`.

## Стек

- Godot 4.7.1 без .NET, строгий GDScript. Godot запускается только через `tools/`: там таймаут, очередь и разбор лога.
- Пути проекта (папка Godot, код игры, тяжёлые папки, бинарник) заданы в `harness.json`.
- Справочник по 4.7 и ловушкам — `docs/godot47.md`. Не пиши API по памяти о Godot 3.
- Python-обвязка запускается так: `tools/py tools/<скрипт>.py` (venv в `tools/.venv`: Python 3.10+ и Pillow).

## Команды

| Что | Команда |
|---|---|
| Быстрый гейт (тот же, что в Stop-хуке и pre-commit) | `tools/py tools/gate.py --fast` |
| Полный гейт (конец фичи, перед версией) | `tools/py tools/gate.py --full` |
| Проверка одного файла | `tools/py tools/check_file.py <путь>` |
| Сценарий харнесса без окна | `tools/py tools/godot.py run --marker "HARNESS RESULT:" -- --fixed-fps 60 -- --scenario=<имя> --seed=1` |
| Перф под нагрузкой (окно, около 30 с; сценарий по умолчанию — `load_scenario` из `harness.json`) | `tools/py tools/perf.py` |
| Кадры и контактный лист | `tools/py tools/capture.py --scenario <имя>` |
| Произвольный запуск Godot | `tools/py tools/godot.py run [--window] -- <аргументы>` |
| Версия тяжёлых файлов | `tools/py tools/snapshot.py create vX.Y_slug --note "…"` |

## Инварианты кода

Их проверяют гейт, линтер и тесты.

- **Строгая типизация везде.** Предупреждения повышены до Error. Пиши `var hp: int = data["hp"]`, а не `int(data["hp"])`: второе — ошибка.
- **Случайность в коде игры — только через `Rng`.** Файл задаётся параметром `rng_owner` в `harness.json`. Глобальные `randf()`, `randi()` и `randomize()` в `game_code_dir` запрещены линтером. Только так сид воспроизводит прогон.
- **Детерминированная логика при фиксированном тике.** Сценарии гоняются с `--fixed-fps`, поэтому логика не должна зависеть от реального времени и FPS.
- **У каждой системы есть `debug_state() -> Dictionary`** для JSON-дампа харнесса.
- **Сцены.**
  - `.tscn` держи маленькими, сложное собирай кодом.
  - UID не выдумывай: в `ext_resource` пиши путь без `uid`.
  - `.godot/` и `.import` не трогай.
  - Свой код не клади в `res://addons`: туда строгие проверки не доходят.

## Где что лежит

| Путь | Что там |
|---|---|
| `<godot_dir>/src/` | код игры |
| `<godot_dir>/harness/` | обвязка внутри игры; сценарии — в `harness/scenarios/` |
| `<godot_dir>/tests/unit/` и `<godot_dir>/tests/integration/` | тесты GdUnit4 |
| `tools/` | Python-обвязка |
| `artifacts/` | логи, кадры, замеры (не в git) |
| `versions/` | снимки тяжёлых файлов (не в git) |
| `docs/` | порядок работы, решения, спецификации |

## Защищённые файлы

Это гейт, хуки, эталоны и пороги:

- `harness.json`;
- скрипты `tools/{common,godot,gate,check_file,guard,lint_resources,perf}.py`;
- `tools/scenarios.json`, `tools/perf_thresholds.json`, `tools/log_allowlist.txt`;
- папки `tools/gate_fixtures/`, `tools/baselines/`, `tools/githooks/`;
- `.claude/settings.json`;
- ядро харнесса (`harness.gd`, `harness_scenario.gd`, `harness_perf.gd`, `check_all.gd`);
- секция `[debug]` в `project.godot`.

Их не ослабляют ради зелёного цвета. Пока гейт красный, правку запрещает хук; пока зелёный, её подтверждает человек.

Исключение — правка, которая только ужесточает гейт: новый сценарий или сид в `tools/scenarios.json`, более строгий порог в `tools/perf_thresholds.json`. Она проходит без вопроса.

## Запреты

- Godot-MCP, пакеты на десятки навыков и gdformat не ставить. Причины — в `docs/why-not-mcp.md`.
- Платную генерацию (3D, картинки, звук через внешние API) запускать только после оценки цены и «да» человека.
- Не обходить git-хуки (`--no-verify`) и не запускать Godot мимо `tools/`.
<!-- godot-harness:end -->

## Инварианты проекта

<Правила этой игры: архитектура массовых объектов, бюджет на кадр, стиль графики, запреты по стилю и т. п.>
