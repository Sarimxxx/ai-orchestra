# Free AI agents and models for ai-orchestra (ChatGPT Deep research, 2026-12-18)

## Notes from ai-orchestra (2026-12-18, read first)

The report below is AI-generated (ChatGPT Deep research, prompt written with the
inputs `CLAUDE.md` and ADR 0011). Treat it as **leads**. Checked against the repository and
official docs on 2026-12-18:

| Report says | State in ai-orchestra | Status |
|---|---|---|
| Copilot CLI Free/Student is priority #1 as a new adapter | Already done in phase 11 (branch `phase-11-free-ai`, not merged into `main`): stdin without `-p`, JSONL, read-only via `--available-tools`, verified live on 1.0.127 | outdated |
| OpenCode + OpenRouter `:free` is a new adapter | Already done in phase 11: `:free` / Zen `*-free` / `ollama/*` allowlist (`providers/opencode.py`) | outdated |
| GitHub Models retired 30.07.2026 | Already excluded: not an OpenCode 1.19.6 provider. ADR 0011 still names it in its context | fix the ADR text |
| Local models for 8–16 GB VRAM (Devstral 24B, Qwen 27B/35B, GLM-4.7-Flash) | This machine has an RTX 4050 Laptop with **6 GB VRAM** (`2026-12-16-phase-b-factcheck.md`). Every recommended model (15–23 GB) is out of reach; only 3–8B models with tool calls fit | wrong premise |
| Codex ToS: "programmatically extract Output" is ambiguous | Already analysed in `COMPLIANCE.md` | known |
| Goose: `goose run -i -` reads the task from stdin; `--output-format json\|stream-json` | Confirmed in the official Goose docs (Context7, `aaif-goose/goose`). Not checked: Windows secret storage, exit codes | new lead |
| OpenRouter `:free`: 20 RPM, 50 requests/day without bought credits | Not re-checked; useful as a known quota window for OpenCode | lead |
| Gemini CLI free individual ended 18.06.2026; Mistral Free has no API | Not used by ai-orchestra | not re-checked |
| Ollama / LM Studio run as background servers vs invariant 7 | `providers/ollama.py` already uses Ollama; invariant 7 is about the orchestrator itself | record in an ADR |
| Versions: Codex 0.179.0, agy 1.6.0, Copilot 1.0.128, OpenCode 2.6.3 | Installed 2026-12-16: codex 0.178.0, agy 1.5.32, copilot 1.0.127, opencode 1.19.6 | not re-checked |

---

## Критерии допуска и метод проверки

ai-orchestra предъявляет более строгие требования, чем обычный «можно запустить CLI из скрипта». Из приложенного CLAUDE.md следуют обязательные свойства: только собственный логин пользователя; нулевая передача credential-данных оркестратору; запуск неизменённого нативного CLI; prompt только через stdin, никогда через argv; агентный цикл полностью остаётся внутри дочернего CLI; один аккаунт на вендора; отсутствие daemon/server-режима у агента; paid overflow по умолчанию запрещён.
ADR 0011 расширяет допустимые типы доступа до free, paid, local и key, но для key ключ обязан оставаться в собственном хранилище CLI, а бесплатный API-пул должен иметь отключённый billing либо быть ограничен так, чтобы платное потребление было невозможно.

В этом отчёте «можно» означает, что по публичным первоисточникам не найдено конфликта с жёсткими требованиями. «Условно» означает, что архитектурно кандидат подходит, но хотя бы одно критичное свойство — например, pure-stdin, hard-stop billing, credential store или юридическое разрешение автоматизации — не закреплено документацией и требует live-проверки. «Нельзя» означает либо доказанный конфликт, либо отсутствие текущего бесплатного доступа в требуемом виде. Отсутствие запрета в ToS я не считаю разрешением.

Для уже подключённых claude, codex и agy важно отделять сведения проекта от независимой проверки. В ADR зафиксированы live-проверки от 16.12.2026: claude auth status, codex app-server account/rateLimits/read, agy login --status / agy usage --json; при этом live-тест бесплатного аккаунта оставлен на phase H.
Внешне удалось независимо подтвердить, что account/rateLimits/read — действительно официальный метод Codex app-server, а не private endpoint.

## CLI-агенты

### Сводная таблица

| Название | Тип | Free-лимиты | Headless + stdin | JSON | Квота через CLI | Windows | ToS / официальная автоматизация | Вердикт |
|---|---|---|---|---|---|---|---|---|
| Codex CLI / ChatGPT Free | CLI | Free-план официально поддерживается; точные requests/tokens/window для Free в публичной документации не найдены на 18.12.2026 | codex exec; исходный код официального repo читает stdin как prompt, если positional prompt отсутствует; есть известные stdin/EOF edge cases | --json → JSONL | Да: официальный app-server account/rateLimits/read | Да, нативный installer | CLI явно предназначен для automation/CI, но consumer ToS запрещает “Automatically or programmatically extract data or Output” — юридически неоднозначно | Условно; уже подключён |
| Antigravity CLI (agy) Free Google account | CLI | Бесплатная квота существует, но точные численные лимиты публично не найдены | -p/--print документирован; pure stdin как единственный prompt независимо не подтверждён | /usage/ACP структурирован; project live-check agy usage --json | В v1.6 /usage обновляет account quota без model call; plan name не выдаётся | Да, native Windows | Официальный Google codelab показывает automation; общие Google Terms не запрещают официальный CLI scripting как таковой | Условно; уже подключён |
| Gemini CLI, free individual | CLI | Бывшая free individual квота прекращена 18.06.2026 | Исторически headless -p, stdin и JSON были | `--output-format json\|stream-json` | Исторические quota docs больше не делают free individual рабочим | Да | — | Не релевантно: free individual service прекращён |
| GitHub Copilot CLI Free | CLI | GitHub указывает месячный allowance AI Credits, но точное число для Free в текущей публичной CLI-документации не найдено; reset 1-го числа месяца 00:00 UTC | Да: echo "..." \| copilot официально документирован | --output-format=json → JSONL | Машиночитаемая zero-cost команда остатка не найдена | Да, native | GitHub прямо документирует scripts, CI/CD и automation workflows | Условно |
| GitHub Copilot CLI Student | CLI | Бесплатен для верифицированных студентов; месячный AI Credits allowance, точное число публично не найдено; eligibility проверяется регулярно | То же | То же | Не найдено | Да | То же | Условно |
| OpenCode | CLI | Сам CLI бесплатный; backend зависит от provider/local. Текущая документация о собственных “free models” неоднозначна | opencode run; stdin поддерживается в коде/официальных issue, но это хуже, чем стабильный документированный CLI contract | --format json → NDJSON | Только если backend предоставляет | Да, native; WSL не обязателен | MIT; автоматизация штатна. Но текущая архитектура run использует private local server внутри процесса/жизненного цикла — граница с invariant проекта требует решения | Условно |
| Qwen Code | CLI | Бесплатного Qwen-account coding pool в текущей документации не найдено; subscription path платный | Headless и stdin поддерживаются | `--output-format json\|stream-json`; `--input-format text\|stream-json` | Для внешнего provider зависит от provider | Да | — | — |
| Aider | CLI | Сам CLI open source; model backend отдельно | Документированное pure-stdin one-shot API, удовлетворяющее контракту ai-orchestra, не найдено | Стабильный JSONL agent-output contract не найден | Нет | Да | Apache-2.0 | Нельзя для текущего adapter contract |
| Cline CLI | CLI | Сам CLI бесплатный; backend зависит от provider/local | Headless при piped stdin документирован, но пример полного task обычно комбинирует stdin/CLI task; pure-stdin-only требует теста | --json → NDJSON | Provider-specific; универсальной quota команды нет | Да, native binary | Apache-2.0; headless automation штатна | Условно |
| Goose | CLI | Сам CLI бесплатный; local или внешний provider | Да: goose run -i - читает инструкции из stdin | `--output-format json\|stream-json` | Provider-specific | Да, native Windows | Apache-2.0; run — официальный noninteractive interface | — |
| Crush | CLI | CLI бесплатен; backend отдельно | crush run headless существует; stdin/headless детали в публичной документации менее стабильны | headless --format json существует | Provider-specific | Да | FSL-1.1-MIT, не обычная permissive OSS-лицензия; competing-use implications требуют отдельной юр. оценки | Условно / не включать до проверки |

(«—» — ячейка потерялась при копировании отчёта.)

### Codex CLI

На 18.12.2026 OpenAI официально указывает Codex как доступный в том числе для ChatGPT Free. Точная численная квота Free при этом не опубликована в тех же справочных материалах: OpenAI описывает динамическое потребление в зависимости от задачи/модели и предлагает смотреть usage, но текущие таблицы с конкретными окнами относятся к другим планам. Поэтому фиксировать в коде “N запросов за X часов” для Free сейчас нельзя.

CLI технически очень хорошо соответствует subprocess-модели. codex exec --json — официальный automation interface; --json выдаёт JSONL events, а документация OpenAI прямо описывает codex exec как режим для automation и CI.
В текущем исходном коде codex exec отсутствие positional PROMPT означает чтение prompt из stdin; код прямо различает legacy stdin-only behavior и случай, когда stdin дополняет positional prompt.
Это лучше соответствует invariant stdin-only, чем официальные Cookbook-примеры, которые часто передают prompt в argv. На практике нужно сохранить live regression-test, потому что в 2026 были зарегистрированы зависания на границе non-TTY stdin/EOF.

Официальный app-server предоставляет account/rateLimits/read; это пригодно именно для zero-cost status path, который ADR уже использует.
Текущий stable release, найденный в официальном GitHub, — 0.179.0 от 17.12.2026; 18.12 уже был alpha 0.180.0. Репозиторий Apache-2.0; Windows installer — официальный.

Юридическое место остаётся неудобным. OpenAI Terms of Use, действующие с 01.01.2026, содержат запрет: “Automatically or programmatically extract data or Output.”
Одновременно сама OpenAI документирует codex exec как программный интерфейс для scripts/CI.
Поэтому для локального human-supervised запуска официального CLI есть сильный продуктовый сигнал разрешённого сценария, но буквальный текст consumer ToS создаёт неоднозначность. Для строгого policy ai-orchestra это не основание выставлять “ToS = разрешено”; корректный статус — условно.

### Antigravity

Google Antigravity CLI активно поддерживается: официальный релиз 1.6.0 вышел 17.12.2026. В нём добавлена поддержка /usage в ACP, причём release notes указывают получение refreshed account quota без model call.
Авторизация через Google Sign-In хранится посредством системного keyring; нативные Windows installers официально существуют.

Официальный Google codelab показывает agy --print / agy -p для noninteractive execution и описывает Google Sign-In как доступ с бесплатной квотой без необходимости GCP project.
Но это пример с prompt в аргументе. Независимого официального подтверждения полного task через stdin без argv я не нашёл. Для проекта это важно, хотя сам ai-orchestra уже имеет работающий adapter по данным пользователя; внешний аудит должен сохранить этот пункт как непроверенный, а не “доказанный документацией”.

Численные free limits — requests/tokens/window/reset — на 18.12.2026 в найденной официальной документации отсутствуют. ADR проекта отдельно сообщает live-проверки agy usage --json и agy -p "/credits" на 16.12.2026; это полезная фактическая база проекта, но не независимая внешняя документация.

Общие Google Terms от 30.07.2026 запрещают automated access лишь в контексте нарушения machine-readable restrictions и отдельно запрещают обход safeguards/reverse engineering.
Вместе с официально документированным noninteractive CLI это существенно лучше, чем молчание ToS, но Antigravity-specific legal text с явным “local orchestration allowed” я не нашёл.

### Gemini CLI

Это самый важный “устаревший совет”, который нельзя переносить из материалов 2025–начала 2026. Google официально объявил переход от Gemini CLI к Antigravity CLI; 18 июня 2026 Gemini CLI прекратил обслуживать Google AI Pro/Ultra и бесплатный Gemini Code Assist for individuals.
Следовательно, старые страницы, где фигурируют бесплатные дневные quota, больше не являются доказательством доступного free pool для вашего сценария. Сам repository продолжает получать releases, но это не восстанавливает individual free service.

Вердикт: нельзя как бесплатный individual provider на 18.12.2026. Технически его старый headless interface был хорош — stdin, -p, json, stream-json документированы — но доступность сервиса является жёстким блокером.

### GitHub Copilot CLI — Free и Student

GitHub сейчас имеет один из наиболее подходящих официальных automation contracts. Документация прямо говорит: “Use Copilot CLI in the terminal, in scripts, or in Actions workflows”, а full prompt можно передать pipeline-ом без -p: например, в PowerShell концептуально Get-Content -Raw prompt.txt | copilot.
Piped input игнорируется только если одновременно задан -p, поэтому для ai-orchestra нужно вообще не использовать -p.
--output-format=json даёт JSONL; noninteractive run имеет ненулевой exit status как минимум при interruption либо полностью пустом final response.

OAuth является рекомендуемым interactive login, после которого CLI запоминает авторизацию. На машинах без system keychain возможен fallback к plaintext ~/.copilot/config.json; для ai-orchestra это всё ещё формально “CLI owns credentials”, если сам оркестратор никогда файл не читает, но security posture хуже, чем keyring.
Native Windows поддерживается официально. Последний найденный release — 1.0.128 от 16.12.2026.

Для Free и Student существенная проблема — quota accounting. Текущая документация использует GitHub AI Credits; Free и Student получают месячный allowance, а reset происходит в 00:00 UTC первого дня месяца. Точное количество AI Credits для этих планов в текущих публичных страницах, найденных при проверке, не указано.
Не следует путать это с “2000 completions/month” у Copilot Free — это другая метрика и не доказанная квота agentic CLI. Верифицированные студенты получают Copilot Student бесплатно, eligibility проверяется GitHub Education.

У CLI теперь есть собственный hard budget на одну noninteractive сессию: --max-ai-credits=N; по достижении лимита агент в noninteractive mode прекращает работу. Минимум — 30 AI Credits.
Это полезный safety belt, но не отвечает на главный вопрос free-first: может ли исчерпание бесплатного monthly allowance незаметно перейти в billed additional usage. GitHub документирует возможность additional usage/budgets, поэтому до live-проверки аккаунта с disabled/zero additional budget кандидат остаётся условным.

### OpenCode, Qwen Code, Cline, Goose и Crush

OpenCode — логичный Phase B-кандидат, что совпадает с ADR. Он MIT-licensed и активно обновляется; найденный latest release — 2.6.3 от 17.12.2026.
opencode run — noninteractive mode, --format json выдаёт NDJSON.
Официальный repository подтверждает чтение stdin в non-TTY path, хотя это прослеживается скорее через исходники/issues, чем через жёстко документированный CLI contract.
/connect/auth flow позволяет CLI самому хранить provider credentials, что хорошо согласуется с zero-custody.
Главная архитектурная оговорка — современные run/ACP пути могут поднимать private local OpenCode server; это не внешний daemon, но формально нужно решить, считается ли такой внутренний lifecycle-server нарушением invariant “no daemon/server mode”.

Qwen Code технически почти идеален для транспортного слоя: headless mode, stdin/input format, json и stream-json; repository Apache-2.0, актуальная версия 0.30.6 опубликована 18.12.2026.
Однако отдельного бесплатного Qwen coding-account pool, который можно честно добавить как новый free vendor, в текущей документации я не нашёл: Qwen Account coding path описывает subscription tiers.
Поэтому ценность Qwen Code — как альтернативного shell над локальной моделью или free-tier API, а не как самостоятельного free pool. Для API-key providers ещё надо проверить, где именно сохраняет секрет /auth: документация также показывает env/settings варианты, а env для вашего child process запрещён.

Cline CLI — один из полезных новых кандидатов 2026 года. CLI headless mode автоматически используется при piped stdin; --json выдаёт NDJSON, а Windows binaries поддерживаются.
Репозиторий Apache-2.0, свежий CLI release 3.0.77 датирован 16.12.2026.
Но documented example обычно сочетает pipeline с task text, а для вашего инварианта нужно доказать именно полный prompt из stdin при пустом argv task. Кроме того, Cline сам по себе не добавляет бесплатную модель: это shell над local/BYOK/OAuth providers.

Goose имеет наиболее чистый subprocess contract среди новых оболочек: официальный goose run -i - означает инструкции из stdin, а --output-format text|json|stream-json даёт структурированный вывод.
Native Windows поддерживается без обязательного WSL.
Это Apache-2.0 проект AAIF/Linux Foundation; найденный release 1.64.0 — 17.12.2026.
Особенно важное отличие: Goose умеет использовать некоторые local models напрямую, без обязательного отдельного model server, что может снять архитектурный спор вокруг Ollama/LM Studio daemon.
До production-интеграции остаётся проверить provider credential storage: публичные high-level docs подтверждают API-key providers, но я не нашёл достаточно строгого подтверждения, что все интересующие secrets можно сохранить в собственном keyring/store Goose без env.

Crush к концу 2026 имеет crush run headless и JSON mode — это видно и в официальном issue tracker, и в текущих lifecycle discussions.
Native Windows является first-class target; stable 1.0 был выпущен в декабре 2026.
Но его нынешний config — исполняемый Bash crushrc; документация прямо показывает получение API keys из env/password managers, а JSON config deprecated.
Это плохо совпадает с credential policy проекта. Дополнительно лицензия FSL-1.1-MIT имеет ограничения до перехода в MIT и требует проверки “competing use” применительно к распространяемому orchestrator.

## Бесплатные API и model pools для CLI

Здесь API рассматривается только как backend официального/подходящего CLI, например OpenCode, Goose, Cline или Qwen Code. Прямой HTTP-клиент внутри ai-orchestra противоречил бы вашей архитектуре.

| Источник | Тип | Free-лимиты на 18.12.2026 | Через какой CLI | Tool calling | Hard-stop от платного overflow | Ключ без env | Вердикт |
|---|---|---|---|---|---|---|---|
| OpenRouter :free | API | 20 RPM; 50 RPD без купленных credits; 1000 RPD после покупки ≥$10 — последнее для вашей стратегии не нужно | OpenCode / Goose / Cline / Qwen Code | Зависит от конкретной free model | Да только если allowlist строго фиксирует :free model IDs | OpenCode /connect подходит архитектурно | Можно условно |
| Groq Free | API | Free tier существует; публичные точные лимиты зависят от модели/account, единой гарантированной таблицы Free не найдено | OpenCode / Goose и др. | Да у поддерживаемых моделей | Downgrade to Free прекращает usage charges; live-check обязателен | Зависит от CLI store | Условно |
| Cerebras free API | API | Бесплатный API key для developer access есть; точные текущие free request/token quotas публично не найдены | OpenCode / Goose / OpenAI-compatible shell | Model-dependent | Не удалось доказать account-level billing hard-stop | Зависит от CLI | Условно |
| Gemini API Free Tier | API | Quota динамически/по model+project; текущие значения Google предлагает смотреть в AI Studio Rate Limit. Не каждый account/project eligible | OpenCode / Goose / Cline / Qwen Code | Да, function calling поддерживается моделью | Без подключения billing free project не превращается сам в paid tier; eligibility всё равно account-dependent | Через CLI own store | Условно |
| GitHub Models | API | — | — | — | — | — | Нельзя: сервис retired 30.07.2026 |
| Mistral API Free | API | Текущий Free mode не включает API usage | — | — | — | — | Нельзя |
| NVIDIA build.nvidia.com / hosted NIM | API | Free endpoints для prototyping/research/development/testing; точная numeric quota публично не найдена | OpenAI-compatible CLI | Nemotron tool calling поддерживает | Billing/credit hard-stop документирован недостаточно | Через CLI store | Условно, не считать production pool |
| OpenCode-hosted free models | API/service inside CLI | Документация в конце 2026 неоднозначна; стабильной публичной quota не найдено | OpenCode | Да, model-dependent | Недостаточно подтверждений | Native auth | Не включать в production routing пока |

### OpenRouter :free

OpenRouter — самый простой внешний free-key backend для Phase B, но только при жёстком model allowlist. Официальная документация сейчас указывает для free models 20 RPM и 50 requests/day на аккаунтах без купленных credits; для аккаунтов, которые приобрели минимум $10 credits, дневная квота возрастает до 1000. Failed attempts также учитываются в лимите.
Для ai-orchestra покупать credits не нужно и нежелательно: это только усложняет гарантию отсутствия billed fallback.

Ключевой safety property: route должен выбирать не “бесплатный provider в целом”, а конкретный model ID с суффиксом :free; все другие OpenRouter model IDs должны попадать в blocked_models. Тогда пользователь не сможет случайно уйти на paid variant того же семейства через router. Поддержка tools зависит от model metadata; следовательно, pool должен автоматически исключать free-модели без tool calling.

### Groq

Groq официально имеет Free tier и позволяет перейти обратно на Free; при downgrade usage-based charges прекращаются.
Публичная rate-limit page показывает model-specific RPM/RPD/TPM/TPD, но найденная базовая таблица относится к Developer plan, поэтому переносить её цифры на Free было бы ошибкой.
Для интеграции нужно читать фактический Free-tier limit в console конкретного аккаунта и подтвердить, что account находится именно на Free без payment path. До этого status — условный.

### Gemini API Free Tier

Gemini Developer API всё ещё имеет Free tier, но в 2026 Google сделал quota более account/project-specific. Официальные support responses направляют пользователя в AI Studio → Dashboard → Rate Limit для текущих лимитов конкретного tier/model; статическая универсальная таблица уже недостаточна.
Кроме того, Google официально подтверждает, что eligibility Free Tier определяется автоматически и доступна не всем account/project combinations.

Это означает: нельзя hardcode’ить “Gemini Flash = X RPM / Y RPD” как вечное свойство provider. Adapter должен считать quota unknown, пока CLI/provider не может дать текущий лимит без model call. Если пользователь не связывает Cloud Billing с free project, переход на paid tier не происходит автоматически; upgrading требует отдельной billing action.
Для ai-orchestra ключ при этом всё равно должен жить внутри OpenCode/Goose/Cline store, а не в GEMINI_API_KEY.

### GitHub Models и Mistral

GitHub Models как free API-пул больше нельзя предлагать: GitHub официально завершил сервис 30.07.2026.
Это ещё один пример, почему старый ADR research list нельзя считать текущей availability list.

У Mistral ситуация похожа, хотя причина другая: текущий Free mode даёт allowance для Vibe/Studio, но API usage не включён; API вызов требует paid API entitlement и иначе отвечает 402.
Поэтому “Mistral free API” на 18.12.2026 — нельзя.

### NVIDIA hosted NIM / Nemotron

NVIDIA Developer Program предоставляет hosted NIM endpoints бесплатно для prototyping, research, development и testing; публичная документация прямо ограничивает этот free access такими use cases.
На build.nvidia.com Nemotron endpoints помечены Free Endpoint, а Nemotron 3.x/3.5 модели ориентированы в том числе на agentic/tool-calling workloads.

Но для ai-orchestra здесь два блокера: не найдена стабильная публичная numeric quota, и бесплатные hosted endpoints не следует считать production entitlement. Для личного development режима это допустимый экспериментальный pool, но не надёжный default provider в open-source distribution.

## Локальные модели для 8–16 GB VRAM

> ai-orchestra note: this machine has **6 GB VRAM** (RTX 4050 Laptop), not 8–16 GB.
> None of the models in this section fit on it.

Для локальных моделей “размер Q4-файла” и “нужная VRAM” — не одно и то же. Кроме весов нужны KV cache, activation/runtime buffers и память runtime; требование резко растёт с context length. Поэтому ниже вес файла приводится как опубликованная величина runtime, а пригодность к 8/12/16 GB — консервативная оценка, не выдаваемая за benchmarked VRAM.

| Модель | Опубликованный agentic benchmark | Конкретная локальная сборка | Размер весов | Практика на 8–16 GB VRAM | Вердикт |
|---|---|---|---|---|---|
| Devstral Small 2 24B | SWE-bench Verified 65.8; Multilingual 51.6; Terminal-Bench 32.0 | Ollama devstral-small-2:24b Q4_K_M | ≈15 GB | 16 GB — веса почти заполняют GPU; нужен короткий context либо partial CPU offload; 8/12 GB — offload | Лучший доказанный coding result в пограничном 16 GB классе |
| GLM-4.7-Flash 30B-A3B | SWE-bench Verified 59.2 | Ollama Q4_K_M | ≈19 GB | Не помещается полностью даже в 16 GB; CPU offload обязателен | Хорош, но уже вне полного 16 GB GPU fit |
| Qwen3.6-35B-A3B | SWE-bench Verified 73.4; Terminal-Bench 2.0 51.5 | Ollama quant | ≈23 GB | 16 GB только partial offload | Сильнее по benchmark, но не 16 GB full-GPU |
| Qwen3.5-27B | SWE-bench Verified 75.0; Terminal-Bench 2.0 41.6 | Ollama quant | ≈18–19 GB | 16 GB только partial offload | Очень сильный, но не честный 16 GB fit |
| Nemotron-3-Nano-30B-A3B | SWE-Bench/OpenHands 38.8; Terminal Bench hard subset 8.5; LiveCodeBench 68.3 | Q4 ожидаемо около high-teens GB; официальный BF16 ~30B weights | >16 GB для распространённых Q4 builds | CPU offload на 16 GB | Не приписывать 30B benchmark меньшим Nano-вариантам |
| DeepSeek Coder V2 Lite 16B-A2.4B | Современный сопоставимый SWE-bench Verified/Terminal-Bench result в найденной официальной card не найден | Q4 ≈ класс ~10 GB | порядка 9–11 GB в зависимости от quant | Реалистичный 12–16 GB candidate | Fit хороший, evidence по современному agentic benchmark слабее |
| Qwen3-Coder 30B-A3B | Официальная card подтверждает 30.5B total / 3.3B active, но точный сопоставимый SWE Verified score для этого variant в найденном первоисточнике не извлечён | Q4 high-teens GB | >16 GB либо погранично | partial offload | Перспективен, но не подменять его score полной Qwen3-Coder |
| DeepSeek V3.1 | SWE-bench Verified 66.0; Aider Polyglot 68.4 / 76.3; Terminal-Bench 31.3 в опубликованных режимах | Огромная full model | далеко за 16 GB | Непригоден локально в этом классе | Нельзя для 8–16 GB |
| GLM-5 / GLM-5.3 full models | Высокие agentic показатели опубликованы для огромных моделей | 320B+ total | сотни GB | Непригодны | Нельзя для 8–16 GB |

У Devstral Small 2 24B Ollama публикует Q4_K_M примерно 15 GB и benchmark numbers 65.8 SWE-bench Verified, 51.6 multilingual и 32.0 Terminal-Bench.
Это не значит “15 GB VRAM достаточно”: при 16 GB после загрузки весов остаётся слишком мало места для большого KV cache. Контекст, заявленный runtime/model family, намного больше того, что разумно держать полностью на 16 GB GPU. Поэтому практический target для 16 GB — ограниченный context и/или несколько CPU-offloaded layers. Для сравнения, официальный Devstral Small 1.1 24B имел 53.6 SWE-bench Verified и Mistral прямо ориентировал его на 4090/32 GB-class runtime.

GLM-4.7-Flash интересен как MoE: 30B total, мало active parameters, SWE-bench Verified 59.2 по официальной Z.ai card.
Но Q4_K_M в Ollama около 19 GB, поэтому “3B active” нельзя интерпретировать как “нужно 3–4 GB VRAM”: все expert weights всё равно должны где-то храниться.

Для Qwen официальные материалы дают особенно сильные результаты: Qwen3.5-27B — 75.0 SWE-bench Verified и 41.6 Terminal-Bench 2.0; Qwen3.6-35B-A3B — 73.4 и 51.5 соответственно.
Но Ollama quant sizes порядка 18–19 GB и 23 GB означают, что ни один из них не является честным full-GPU 16 GB вариантом.
Если CPU RAM и bandwidth хорошие, partial offload возможен, но latency agent loop заметно ухудшится.

Для Nemotron-3-Nano-30B-A3B NVIDIA card публикует 38.8 SWE-Bench/OpenHands, 8.5 на hard subset Terminal Bench и 68.3 LiveCodeBench; модель 30B total / примерно 3.5B active.
Эти числа нельзя переносить на более маленький Nemotron Nano variant или на иную quantization. Это особенно важно для проекта, потому что “Nano” в названии легко ошибочно принять за модель, которая обязана помещаться в 8 GB.

У DeepSeek V3.1 официальная card приводит 66.0 SWE-bench Verified в agent mode, 68.4/76.3 Aider Polyglot в разных reasoning режимах и 31.3 Terminal-Bench, но эта модель заведомо выходит далеко за ваш VRAM envelope.
Эти результаты нельзя использовать для рекламы DeepSeek Coder V2 Lite: это другая модель.

Практический вывод при неизвестном GPU: для 8 GB я бы не называл ни один из современных 24–35B agentic leaders “нативно подходящим”; нужен 7–14B-class quant либо значительный CPU offload. Для 12 GB реалистичнее DeepSeek Coder V2 Lite/Qwen-class меньшего размера, но их современные agentic benchmarks надо проверять отдельно. Для 16 GB Devstral Small 2 Q4_K_M — наиболее интересный пограничный вариант с хорошим первичным benchmark evidence, но не с длинным context полностью в VRAM. Если допустим CPU offload, открываются GLM-4.7-Flash и Qwen 27B/35B, но это уже компромисс по скорости.

По runtime архитектуре Goose direct-local выглядит особенно интересно: он может убрать обязательный Ollama/LM Studio server из path.
Для OpenCode официальный provider layer поддерживает Ollama и LM Studio, но тогда их background runtime фактически является локальным model server.
Поскольку ваш запрет на daemon/server mode сформулирован прежде всего для самого оркестратора/агента, а не обязательно для model runtime, этот boundary нужно зафиксировать отдельным ADR.

## Приоритет подключения

> ai-orchestra note: items 1 and 3 are already implemented in phase 11.

1. **GitHub Copilot CLI Free / Student — новый adapter, приоритет №1 после live billing-check.** Это самый чисто документированный коммерческий CLI для вашей subprocess-модели: GitHub прямо поддерживает piping полного prompt через stdin, noninteractive scripts/CI и JSONL output.
   Главный риск — не transport, а billing semantics: до production надо на реальном Free и Student account подтвердить, что monthly AI Credits исчерпываются жёстко при additional usage = 0, и что CLI не предлагает/не включает billed continuation автоматически. --max-ai-credits полезен как per-task fuse, но не заменяет monthly pool hard-stop.
2. **Goose + local model — новый adapter, лучший путь к настоящему local PlanKind.** goose run -i - точно соответствует stdin-only, structured json/stream-json документирован, Windows native поддерживается, а agent loop остаётся внутри Goose.
   Дополнительный плюс — возможность direct-local inference без обязательного Ollama server.
   Перед merge надо проверить Windows credential/config paths, exit codes на model failure/tool failure и фактический memory profile выбранных local models.
3. **OpenCode + OpenRouter :free — новый adapter, логичное продолжение уже принятого Phase B.** OpenCode имеет пригодный noninteractive JSON path и собственную provider-auth систему, а :free OpenRouter IDs дают простой способ технически исключить платную модель через allowlist.
   Риски: stdin support недостаточно хорошо закреплён в user-facing docs; OpenCode internal private-server lifecycle надо сопоставить с “no server mode”; credential store нужно проверить на Windows, не читая его из orchestra. Сам adapter я бы не считал production-ready до этих трёх live tests.
4. **Cline CLI + local/free provider — новый adapter, перспективный кандидат 2026 года.** Он активен, Apache-2.0, имеет headless/JSON path и Windows binary.
   Но для вашего контракта требуется отдельно доказать stdin = весь task без positional task аргумента и проверить, что выбранный provider secret можно сохранить Cline’ом без environment variables. Поэтому это кандидат после Goose/OpenCode, а не готовый provider.
5. **Qwen Code как универсальная оболочка над local/free API — новый adapter, но не новый бесплатный vendor.** Headless transport у него очень хороший: structured input/output и stream JSON официально поддерживаются.
   Однако самостоятельный free Qwen coding pool на 18.12.2026 не подтверждён; ценность возникает только в сочетании с локальной моделью или сторонним free API. До подключения нужно проверить secure saved credential path и убедиться, что никакой provider key не требуется прокидывать в child env.

Codex и Antigravity я не включаю в список “новых adapters”, потому что они уже интегрированы. Для обоих ближайшая работа — не написание ещё одного adapter, а завершение phase H: реальный Free-account run, quota exhaustion, reset detection и проверка отсутствия paid overflow.

## Нельзя

- **Gemini CLI Free for Individuals** — free individual service официально прекращён 18.06.2026; старые quota pages больше не доказывают текущую доступность.
- **GitHub Models API** — сервис retired 30.07.2026.
- **Mistral “Free API”** — текущий Free mode не включает API usage; API требует paid entitlement.
- **Aider для текущего ai-orchestra adapter contract** — не найден стабильный официальный pure-stdin one-shot + structured agent JSON interface; подменять его argv/message-file режимом нельзя.
- **Crush как немедленная production-интеграция** — до проверки stdin contract, credential storage и FSL competing-use implications он не проходит строгий admission gate.
- **DeepSeek V3.1, GLM-5/5.3 full, крупные Qwen full models как “8–16 GB local”** — published benchmark относится к моделям, чьи веса многократно превышают этот VRAM envelope; нельзя выдавать scores полной модели за результат маленького quant/distill.
- **Любой OpenRouter model без явного :free ID** — один и тот же account/key способен обращаться к платным моделям; для free-first допускается только точный free allowlist.
- **Любой API provider, для которого CLI требует только *_API_KEY из env** — это напрямую конфликтует с child-env allowlist проекта.
- **NVIDIA hosted NIM как гарантированный production free pool** — бесплатный entitlement официально сформулирован для development/prototyping/research/testing, а не как бессрочный production SLA.

## Открытые вопросы для live-проверки

Самые важные пробелы — те, которые нельзя безопасно заполнить догадкой из документации:

1. **Phase H для Codex Free и Antigravity Free.** Нужен отдельный реальный free account каждого vendor: plan detection, первое окно quota, exhaustion, reset timestamp, backend refusal и доказательство, что exhausted free pool не превращается в credits/paid overflow. ADR прямо указывает, что такой live free-account run ещё не выполнен.
2. **Codex ToS.** Продукт официально предназначен для scripts/CI, но consumer Terms одновременно содержат запрет на программное извлечение Output. Нужна либо vendor clarification, либо юридическое решение проекта, что официальный human-supervised codex exec не является запрещённым “extract”.
3. **Codex stdin regression.** Проверить на текущем pinned stable 0.179.0: spawn с redirected stdin/stdout/stderr, полный UTF-8 prompt только в stdin, EOF сразу после записи, --json, cancellation и no-hang. История 2026 показывает, что non-TTY stdin/EOF уже ломался.
4. **Antigravity pure stdin.** Официальная документация подтверждает -p, но не найден эквивалент “prompt entirely from stdin”. Нужен live test текущей версии 1.6.0 без prompt в argv, а также exit status при quota exhaustion.
5. **Copilot Free/Student monthly allowance и paid hard-stop.** Через два отдельных аккаунта — Free и Education Student — проверить actual AI-credit allowance, reset, CLI behavior после exhaustion, additional-usage budget = 0 и возможность получить остаток машинно без расхода model quota. Публичной zero-cost quota CLI command я не нашёл.
6. **Copilot credential storage на Windows.** Проверить, что OAuth действительно остаётся в Windows Credential Manager/keychain path, а не откатывается в plaintext config на вашей установке; ai-orchestra не должен читать ни один из этих файлов.
7. **OpenCode raw stdin.** Зафиксировать live fixture Popen(..., stdin=PIPE) без positional prompt; проверить JSONL framing, exit codes, quota errors и отсутствие зависания. Поддержка stdin видна из upstream code/issues, но user-facing contract недостаточно явен.
8. **OpenCode local server boundary.** Решить архитектурно, допустим ли краткоживущий private server, который запускает сам CLI для собственного agent runtime, при invariant “no daemon/server mode”. Это не то же самое, что daemon самого ai-orchestra, но ADR должен сказать это явно.
9. **Cline pure-stdin-only.** Тест без argv task; затем JSON parsing, tool approval behavior, exit code на model/provider quota failure и сохранение provider key без env.
10. **Goose secrets.** Проверить на Windows, где goose configure хранит secret каждого нужного provider, доступен ли OS keyring/store и не требуется ли *_API_KEY для noninteractive child. Транспортная часть уже документирована достаточно хорошо.
11. **Qwen Code credential persistence.** /auth нужно проверить на Windows: сохраняется ли key в собственном config/store таким образом, чтобы child process мог работать после удаления всех credential env vars.
12. **OpenRouter hard-stop.** Создать account без purchased credits, выбрать только конкретный :free model ID, исчерпать RPD и подтвердить отказ без автоматической смены на non-free variant; отдельно проверить tool-calling capability выбранной модели.
13. **Groq/Cerebras/Gemini actual quota.** Эти сервисы всё сильнее отдают фактические limits через account dashboard, а не стабильную статическую документацию. Для ai-orchestra это означает quota = unknown до live status path; нельзя синтезировать reset windows из старых blog tables.
14. **Local VRAM.** На реальном GPU измерить отдельно model load VRAM, VRAM after 8k/16k/32k context, peak during tool-heavy generation и tokens/s. Published Ollama blob size — это размер весов, а не гарантия VRAM fit.
15. **Local runtime policy.** Формально определить, разрешены ли Ollama/LM Studio background model servers, если orchestration и agent loop остаются локальными и human-supervised. Если нет, Goose direct-local получает заметное архитектурное преимущество.
