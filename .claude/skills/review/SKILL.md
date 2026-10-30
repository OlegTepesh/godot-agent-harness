---
name: review
description: Pre-merge review of a finished feature's diff by a model from another vendor (Codex CLI, read-only sandbox); falls back to the reviewer subagent.
disable-model-invocation: true
---

# /review — ревью фичи другой моделью

Ревью той же моделью повторяет её же рассуждения, поэтому ревьюит Codex. Ревью делается перед слиянием или в конце фичи, а не после каждой правки.

1. Определи базу диффа: последний тег версии (`git describe --tags --abbrev=0`), коммит до начала фичи или то, что назвал человек. Проверь, что `tools/py tools/gate.py --full` зелёный.
2. Сохрани дифф и бриф:
   ```bash
   mkdir -p artifacts/review && STAMP=$(date +%Y%m%d-%H%M%S)
   git diff <база>..HEAD -- . ':!*/addons/*' > artifacts/review/$STAMP.diff
   ```
   Бриф `artifacts/review/$STAMP-brief.md` содержит:
   - что делает фича;
   - ссылку на спеку `docs/specs/…`, если она есть;
   - на что смотреть особенно (перф горячих путей, инварианты из AGENTS.md).
3. Запусти Codex только на чтение:
   ```bash
   codex exec -s read-only -C "$PWD" -o artifacts/review/$STAMP-codex.md \
     "Ты ревьюер. Прочитай AGENTS.md, artifacts/review/$STAMP-brief.md и дифф artifacts/review/$STAMP.diff. Найди реальные ошибки поведения, нарушения инвариантов AGENTS.md, проблемы перфа горячих путей и тесты, которые ничего не доказывают. Без замечаний по стилю. Формат: путь:строка — проблема — почему важно — что сделать; в конце вердикт одной строкой. Ничего не меняй в файлах."
   ```
   Если Codex недоступен или упал, вызови субагента `reviewer` с тем же брифом и диффом.
4. Разбери замечания: что чинить сейчас, что отложить и почему, что неверно. Покажи человеку короткий список. Серьёзное чини с тестом, который сначала краснеет.
