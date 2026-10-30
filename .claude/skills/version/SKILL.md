---
name: version
description: Create a milestone version vMAJOR.MINOR_slug - git tag plus a deduplicated local snapshot of the heavy files (tools/snapshot.py).
disable-model-invocation: true
---

# /version — веха проекта

Версия — это git-тег и снимок тяжёлых файлов (`heavy_dirs` из `harness.json`) в `versions/<имя>/`. Хранилище без дублей: место тратится только на изменившиеся файлы. Но снимок на каждую мелочь всё равно раздувает диск, поэтому — только на вехах.

1. Проверь, что это веха:
   - **minor** (`v0.3_added_face`) — законченная видимая фича или набор ассетов;
   - **major** (`v1.0_vertical_slice`) — играбельная веха.

   Если веха спорная, спроси человека.
2. Посмотри существующие версии: `tools/py tools/snapshot.py list`. Номер новой должен быть больше последнего.
3. Закоммить всё; дерево должно быть чистым.
4. Создай версию: `tools/py tools/snapshot.py create vX.Y_slug --note "что вошло"`. Скрипт сам прогонит `gate.py --full` (красный — снимка не будет), поставит тег и скопирует тяжёлые файлы.
5. Сообщи человеку: имя, коммит, сколько добавилось на диске (из вывода скрипта).

Восстановление: `tools/py tools/snapshot.py restore <имя> [--to DIR]` для файлов и `git checkout <имя>` для кода.
