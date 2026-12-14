# ai-orchestra

[English](README.md) · **Русский**

> **Статус: pre-alpha (фаза 7 из 8: бенчмарк и документация).** Ещё не опубликован.

ai-orchestra — локальный оркестратор для **официальных** CLI-агентов: Claude Code
(`claude`), OpenAI Codex (`codex`) и Google Antigravity (`agy`). В первую очередь он
рассчитан на Windows и работает **только на ваших подписках**. Каждая задача уходит тому
агенту, у которого в окне подписки есть запас. Результат проверяют ваши тесты и слепое
ревью агента другого вендора. Бенчмарк показывает, сколько лимита уходит на одну решённую
задачу.

```powershell
orchestra init                       # конфиг с комментариями: роли, стратегии, профили
orchestra doctor --deep              # бинарники, вход по подписке, лимиты, read-only canary
orchestra status                     # живые лимиты и состояние пулов (burn/normal/save/blocked)
orchestra ask --tier quick "Объясни этот репозиторий одним абзацем"   # роутинг автоматически
orchestra council "Бросать исключение или вернуть None?"   # независимые ответы + синтез
orchestra review --base main --author claude    # слепой критик другого вендора
orchestra run --mode fix "average() падает на [1, 2, 3]"   # падающий тест → фикс → ревью → ветка
orchestra bench --smoke              # оркестр против одиночных агентов, скрытые тесты
```

## Как проходит запуск

```mermaid
flowchart LR
    T[задача] --> R{роутер<br/>лимиты + стратегия}
    R --> P[планировщик]
    P --> W[исполнитель<br/>в git worktree]
    W --> V{ваши тесты}
    V -- провал --> W
    V -- успех --> C[слепой критик<br/>другой вендор]
    C -- блокирующие замечания --> W
    C -- одобрено --> B[коммит в новую ветку<br/>мержите вы]
```

- **Роутер.** Читает лимиты каждого пула, ничего не тратя, и выбирает для роли самого
  дешёвого подходящего агента. У Claude остаётся резерв под вашу собственную работу.
  Исчерпанный пул ждёт сброса окна, платный перерасход не используется.
- **Исполнитель.** Один агент правит файлы в изолированном worktree. Ваша рабочая копия не
  трогается.
- **Решают тесты.** Слова агента ничего не значат. При исправлении бага до фикса должен
  появиться падающий тест.
- **Критик.** Агент другого вендора видит только постановку, diff и лог тестов. Блокирующие
  замечания возвращаются исполнителю, не больше `max_fixes` раз.

## Бенчмарк

`orchestra bench` прогоняет оркестр и одиночных агентов на одних и тех же задачах и
проверяет каждый результат **скрытыми тестами**, которые агенты не видят. Наборы задач: 10
своих многофайловых (5 исправлений багов, 5 новых функций) и 34 Python-упражнения Aider
Polyglot (скачиваются при первом запуске). Методика: [ADR 0009](docs/adr/0009-benchmark-method.md).

<!-- bench-results:start -->
Результаты появятся здесь после первого smoke-прогона.
<!-- bench-results:end -->

```powershell
orchestra bench --dry-run            # что будет запущено
orchestra bench --self-check         # каждая задача падает как есть и проходит с решением
orchestra bench --smoke              # 10 задач x 4 участника; продолжается после паузы на лимите
orchestra bench --full               # все 44 задачи, по окнам лимитов
orchestra bench --exhausted claude-code   # сценарий дефицита: будто лимит Claude исчерпан
orchestra bench --report             # сводка сохранённых результатов
```

## Использование из Claude Code, Codex и Antigravity

Папка [`plugin/`](plugin) добавляет во все три CLI skills `ask`, `council`, `review`, `run`,
`status` и `doctor`. Они вызывают локальную команду `orchestra`. Установка из этой копии
репозитория (удаление описано в [`plugin/README.md`](plugin/README.md)):

```powershell
claude plugin marketplace add E:\path\to\ai-orchestra; claude plugin install orchestra@ai-orchestra
codex plugin marketplace add E:\path\to\ai-orchestra; codex plugin add orchestra@ai-orchestra
agy plugin install E:\path\to\ai-orchestra\plugin
```

Агент, запущенный самим ai-orchestra, не может вызвать его снова, поэтому плагин можно
спокойно ставить везде. Веб-чаты подключаются через ручной relay, который нужно включить
(`[providers.manual] enabled = true`, затем например `--members codex,manual`): вы
вставляете промпт в чат и сохраняете ответ в файл.

## Принципы

- **Только подписки.** Дочерние процессы не видят API-ключей. Платный перерасход (usage
  credits, workspace credits, AI credits) никогда не используется.
- **Никаких чужих учётных данных.** ai-orchestra не читает OAuth-токены и хранилища ключей.
  Вход выполняют сами официальные немодифицированные бинарники.
- **Целые задачи, а не прокси.** Каждый CLI сам ведёт свой агентский цикл над
  самостоятельной задачей.
- **Сначала проверка.** Решают тесты, а не голосование моделей.
- **Родной Windows.** Без tmux, WSL и Electron. Деревья процессов привязаны к Job Objects.

Решения: [`docs/adr`](docs/adr). Условия вендоров: [COMPLIANCE.md](COMPLIANCE.md). Границы
доверия: [SECURITY.md](SECURITY.md). Проверенные факты о CLI: [docs/providers.md](docs/providers.md).

## Разработка

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest              # unit-тесты: без сети и без настоящих CLI
.venv\Scripts\python -m pytest -m live      # ставит плагин в настоящие CLI (лимиты не тратит)
```

## Лицензия

MIT
