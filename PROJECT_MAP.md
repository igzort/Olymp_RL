# PROJECT_MAP — Полная архитектура проекта olymp_rl

Симулятор боёв 1x1 Великой Олимпиады Lineage 2 Interlude (PTS / Mobius) с RL-средой Gymnasium, модульным ядром `env/`, модульным скриптовым ИИ `ai/` и визуализатором.

---

## 1. Папки проекта

| Папка | Назначение |
| :--- | :--- |
| `env/` | **Модульный пакет RL-среды и боевого движка Interlude** (`constants.py`, `unit.py`, `geometry.py`, `formulas.py`, `effects.py`, `draft.py`, `observation.py`, `arena.py`). |
| `ai/` | **Модульный пакет скриптового ИИ** (`common.py`, `prep.py`, `archetypes/*.py`). |
| `olymp_tb/` | **Логи TensorBoard** для отслеживания кривых обучения RL-модели (`train.py`). |
| `.git/` / `__pycache__/` | Служебные директории Git и байт-кода Python. |

---

## 2. Основные исполняемые и рабочие файлы

| Файл | Назначение |
| :--- | :--- |
| `arena_env.py` | **Тонкий фасад обратной совместимости (17 строк).** Реэкспортирует `OlympArenaEnv`, `Unit`, `move_vec`, `_resolve_power` и все константы из `env/` для `watch.py`, `train.py`, `scripted_ai.py` и `ai/`. |
| `scripted_ai.py` | **Тонкий роутер-фасад скриптового ИИ (`choose_action`, ~65 строк).** Сохраняет 100% совместимость со средой и тестами, перенаправляя выбор действия в `ai/prep.py` и `ai/archetypes/*.py`. |
| `train.py` | **Скрипт обучения RL-агента** (PPO / MaskablePPO с использованием `action_masks`). |
| `watch.py` | **Визуализатор боёв** (отрисовка прямоугольной арены, столбов, HP/MP/CP, баффов/дебаффов/кубиков и логов). |
| `watch.bat` | **Батник быстрого запуска `watch.py`** из проводника Windows. |
| `presets_61.py` | **Пресеты экипировки, тату и баффов** для классов Олимпиады. |
| `winrate.py` / `winrateBOT.py` | **Скрипты массового прогона боёв** для замера винрейта между классами, версиями скриптового ИИ и RL-моделью. |

---

## 3. Структура пакета RL-среды (`env/`)

```text
env/
├── __init__.py               # Инициализация пакета среды
├── constants.py              # (53 строки) Загрузка olymp_full.json и константы (прямоугольная арена 620x480, тайминги, спавн, тогглы)
├── unit.py                   # (153 строки) Класс Unit: статы 80 лвл, пул скиллов по оружию, баффы/дебаффы/кубики, LoS, best_atk_range
├── geometry.py               # (54 строки) Движение move_vec со скольжением вдоль стен и колонн, 16-лучевой raycast
├── formulas.py               # (363 строки) ПТС-формулы Interlude: криты, уворот, блок щитом, кансел/стил, шансы дебаффов, реген
├── effects.py                # (539 строк) Применение эффектов всех скиллов (_apply) и драфтовых баффов (_apply_buffs)
├── draft.py                  # (48 строк) Автовыбор баффов на фазе драфта для скриптового ИИ (_draft_pick)
├── observation.py            # (137 строк) Сбор вектора наблюдений для нейросети (_get_obs, 955 фич)
└── arena.py                  # (1091 строка) Ядро OlympArenaEnv: reset, action_masks, _hit, коллизии бойцов, фоновая автоатака, тик step


## 4. Структура пакета скриптового ИИ (ai/)

ai/
├── __init__.py
├── common.py                 # Константы классов, хелперы скиллов, обход столбов (compute_move_dir) и базовый бой
├── prep.py                   # Фаза подготовки (0..PREP_MS): саммоны, баффы, тогглы, СА-палки
└── archetypes/
    ├── __init__.py
    ├── daggers.py            # [ГОТОВ] Adventurer, Wind Rider, Ghost Hunter
    ├── tanks.py              # [ГОТОВ] Phoenix Knight, Hell Knight, Eva's Templar, Shillien Templar (Aggression по касту SELF/PET)
    ├── bards.py              # [ГОТОВ базово] Sword Muse, Spectral Dancer (Aggression по касту SELF/PET)
    ├── healers.py            # [ГОТОВ базово] Cardinal, Eva's Saint, Shillien Saint, Hierophant
    ├── archers.py            # [В РАБОТЕ] Sagittarius, Moonlight Sentinel, Ghost Sentinel
    ├── fighters.py           # [В РАБОТЕ] Duelist, Dreadnought, Titan, Grand Khavatari, Fortune Seeker, Maestro
    ├── orc_mystics.py        # [В РАБОТЕ] Dominator, Doomcryer
    ├── mages.py              # [В РАБОТЕ] Archmage, Mystic Muse, Storm Screamer, Soultaker
    └── summoners.py          # [В РАБОТЕ] Arcana Lord, Elemental Master, Spectral Master

## 5. Данные, базы, референсы и веса моделей

| Файл | Назначение |
| :--- | :--- |
| `olymp_full.json` | **Рабочая база классов и скиллов Interlude** (31 класс `classId` 88–118, статы 80 лвл по ПТС `1.03**(CON-35)`, очищенные пулы скиллов, 3 олимпиадные СА-палки). |
| `interlude_db.json` | **Полный дамп базы данных Interlude** (исходник для генерации). |
| `olymp_classes.json` | **Промежуточный конфиг/справочник классов** для сборки пулов. |
| `build_db.py` / `olymp_builder.py` | **Генераторы и сборщики** `olymp_full.json` из `interlude_db.json` и `olymp_classes.json`. |
| `Formulas.java` | **Исходный референс формул L2J / Mobius / PTS** (урон, криты, станы, блоу, резисты, рефлект), по которому сверяется `env/formulas.py`. |
| `opp_weights.pt` | **Сохранённые веса нейросети противника** для self-play и оценки RL-агента. |
| `olymp_bot.zip` / `olymp_bot_backup_800.zip` | **Чекпоинты обученной RL-модели** (текущий и резервный). |

---

## 6. Документация, логи и отладочные скрипты

| Файл | Назначение |
| :--- | :--- |
| `PROJECT_MAP.md` | Актуальная карта архитектуры проекта (этот файл). |
| `PROJECT_MAP2.md` / `README.md` | Предыдущая карта этапов разработки и общее описание проекта. |
| `training_log.csv` | **CSV-лог метрик обучения** RL-модели по шагам/эпизодам. |
| `run_out.txt` / `_inspect_out.txt` | **Текстовые дампы вывода** тестовых запусков и инспекции данных. |
| `_inspect.py` / `_test_env.py` / `_tmp_duels.py` | **Вспомогательные отладочные скрипты** (проверка полей JSON, быстрый тест среды, тестовые дуэли). |
| `.gitignore` | Список исключений Git. |

