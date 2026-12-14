# Miro Full Exporter

[English](README.md) | **Русский**

Самостоятельная локальная программа для экспорта максимума данных, доступных
через публичные API Miro. Сохраняйте переносимый JSON, комментарии, вложения и
происхождение данных в любую папку, а при необходимости преобразуйте экспорт
в Obsidian Canvas.

Поддерживаемый production-путь объединяет строгий REST-экспорт, REST-комментарии,
обязательные ассеты и свежий экспорт всей открытой доски через Web SDK. В
canonical JSON сохраняются исходные объекты обоих источников и provenance на
уровне полей. Этот экспорт можно использовать самостоятельно; преобразование
в Canvas — дополнительный шаг.

Название репозитория, пакета, команд (`miro2obsidian`, `miro2obsidian-gui`) и
скачиваемых исполняемых файлов сохраняется для совместимости.

> Охват зависит от реализованных источников API; это не побайтовая копия
> Miro. Известные ограничения источника явно записываются в результат.

## Возможности

- Полная пагинация доступных REST items.
- REST-комментарии и их метаданные.
- Захват всей открытой доски через профиль Web SDK `maximum_board_v1`.
- Объединение REST и Web SDK без удаления исходных объектов.
- Скачивание обязательных изображений, документов и `doc_format`.
- Преобразование текста, фигур, sticky notes, файлов, ссылок, frames, groups,
  connectors, комментариев, mind maps, code blocks и поддерживаемых slides.
- Проверка полноты, ID, файловых ссылок, рёбер, маппинга, геометрии и визуальных
  regression fixtures.
- Воспроизводимый CLI и единый desktop GUI.

Приложение проводит через четыре шага: сценарий, источник, назначение и ход
экспорта. По умолчанию выбран **Экспорт данных** — JSON и вложения можно
сохранить в любую папку. **Для Obsidian** предлагает Miro Canvas (рекомендуется),
обычный Canvas и Advanced Canvas. Готовый JSON автоматически выбирает сценарий
преобразования для Obsidian. Метод экспорта и состав данных показаны на шаге
источника; параметры подключения и настройки преобразования свёрнуты.

## Статус

Pipeline работает и покрыт автоматическими тестами. Сейчас это pre-release,
ориентированный на Windows и проверенный на Python 3.13.

Исторический ключ Miro отозван и отсутствует в release tree.

Обратной синхронизации с Miro нет. Плагин Obsidian
[miro-canvas](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas), который рисует вид Miro по доскам в формате
`miro-canvas`, живёт в своём репозитории.

[План](ROADMAP.md) разделяет код в `main`, автоматизацию импорта в отдельной
ветке и непроверенные живые сценарии. Обновление токенов, прямая передача Web SDK,
новый JSON CLI/MCP и мастер настройки ещё ожидают включения в `main`.
Наличие кода в другой ветке не означает готовность выпуска.

## Схема данных

```text
Miro board
  -> строгая REST-пагинация + REST comments
  +  свежий экспорт всей доски через Web SDK
  -> canonical union REST/Web SDK с provenance
  -> обязательные локальные assets
  -> переносимый JSON + папка вложений
  -> необязательный Json_2_Canvas/Converter.py
  -> проверенный Obsidian .canvas
```

REST остаётся главным источником для совпадающих item ID. Web SDK заполняет
пустые поля и добавляет доступные только ему элементы. Все исходные записи
сохраняются в `source_provenance.original_items`.

## Установка

### Готовые сборки

Workflow Build собирает две программы для Windows, macOS и Linux: окно
(`miro2obsidian-gui`, на macOS `Miro 2 Obsidian.app`) и командную строку
(`miro2obsidian`). Проверьте файлы выбранного
[выпуска](https://github.com/NixWrk/Miro_2_Obsidian/releases): сборка вашей
платформы должна быть опубликована отдельно. Готовая сборка не требует установки
Python; распакуйте архив и запустите программу. Проверки других платформ и
полного пути на чистом компьютере остаются в [плане](ROADMAP.md).

Сборки пока без цифровой подписи. В Windows SmartScreen может предупредить при
первом запуске: выберите **Подробнее → Выполнить в любом случае**. В macOS в
первый раз откройте приложение правым щелчком → **Открыть**. Ключ `--self-test`
проверяет, что сборка нашла всё, что поставляется вместе с ней.

### Из исходников

Рабочая среда:

```powershell
python -m pip install .
```

Разработка, тесты и визуальная регрессия:

```powershell
python -m pip install -e .
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
```

Собрать программы самому: `python -m PyInstaller release/miro2obsidian.spec`
(результат в `dist/`); workflow Build делает то же под Windows, macOS и Linux и
публикует сборки, когда в репозиторий приходит тег `v<версия>`.

### LLM-агенты

Агенты, работающие с репозиторием, должны начинать с [`AGENTS.md`](AGENTS.md).
Пользователи Codex могут дополнительно установить повторяемый skill проекта:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1
```

Он вызывается как `$maintain-miro-2-obsidian` и содержит рецепты установки,
изменения архитектуры, тестирования, упаковки и публикации. Для локальной работы
с репозиторием MCP-сервер не требуется.

Агентам, которые читают, проверяют или правят сами доски, а не репозиторий,
нужен второй skill: он описывает формат доски и проверяет доски по
версионированной схеме (`python -m miro2obsidian.validate`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1 -Name miro-canvas-format
```

Третий skill, `miro2obsidian-import`, позволяет агенту провести человека через
весь импорт - получить программу, создать своё приложение Miro, выгрузить доску,
сконвертировать её в нужный формат и проверить результат, - ни разу не касаясь
его ключей:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_agent_skill.ps1 -Name miro2obsidian-import
```

С ключом `-Agent claude` любой из skills ставится для Claude Code вместо Codex.
Готовые сборки проверяют доски командой `miro2obsidian validate <файл>`.

## Быстрый старт

Если вы никогда не создавали Miro Developer App, начните с инструкции
[Подключение собственных досок Miro](docs/MIRO_APP_SETUP.ru.md). Текущая
одноразовая настройка обычно занимает 10-20 минут и не требует программирования,
но пока содержит несколько ручных действий в Miro и с локальным сервером. Там
же записан план мастера, который уберёт terminal setup.

### Конвертация готового JSON

Этот режим не требует Miro credentials или доступа к сети:

```powershell
miro2obsidian `
  --existing-json `
  --source-json path\to\board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder
```

### Экспорт данных без Obsidian

В GUI выберите **Экспорт данных**, в CLI — `--format raw-json`.
Хранилище Obsidian и плагины не нужны:

```powershell
miro2obsidian `
  --stored-token `
  --board-id <board_id> `
  --websdk-json path\to\websdk-board.json `
  --source-json path\to\Exports\board.json `
  --format raw-json
```

В примере используется токен, ранее сохранённый через GUI в режиме
автоматизации. При первом подключении следуйте инструкции настройки и
используйте `--oauth`. Для максимума доступных API-данных нужен свежий Web SDK
JSON всей доски. Без него нужно явно выбрать `--rest-only`, что ограничивает
источник REST. Храните `board.json` и
`board_files/` вместе. `--target-dir` и `--vault-root` нужны только для Canvas.

Экран результата предлагает открыть папку и **Подготовить для Miro Canvas**.
Эта кнопка выбирает сохранённый JSON для локального преобразования и просит
указать назначение в Obsidian; она не обращается к Miro и не запускает
преобразование автоматически. **Подробнее о Miro Canvas** открывает репозиторий
самостоятельного плагина.

### GUI

Главное окно, диалоги, локальная страница настройки и панель Web SDK используют
название и общий стиль Miro Full Exporter. В боковой панели доступны **Язык → EN / RU** и
**Интерфейс → Светлая / Тёмная**; эти же настройки есть в открытых диалогах.
В браузерных страницах — **EN / RU** и **Тёмная тема Obsidian**. Переключение
сохраняет введённые поля; тема интерфейса задаётся отдельно от темы Canvas.
Настройки GUI хранятся в `miro2obsidian/ui_preferences.json` в системной папке
данных приложений, браузерные — в текущем браузере для текущего хоста.
Подробнее: [общий дизайн](docs/DESIGN_SYSTEM.ru.md).

```powershell
miro2obsidian-gui
```

GUI разделяет четыре источника и три режима выполнения:

- **Manual**: пользователь управляет Miro; скачанный JSON всей доски можно
  выбрать в поле **JSON всей доски из Web SDK (обязательно)** для строгого объединения с REST.
  В блоке **Метод экспорта и состав данных** есть инструкция по скачиванию
  и кнопки копирования.
- **Code automation**: REST, comments, assets и Canvas выполняются кодом с
  пояснениями в журнале. Токен хранится в системном хранилище при его наличии;
  CLI повторяет экспорт с `--stored-token` без браузера.
- **Agent**: локальный агент через общий JSON-протокол пытается выполнить
  браузерные действия и Web SDK. GUI открывает отдельный профиль Chromium и
  передаёт адаптеру временный локальный CDP-адрес. Установленный локально Codex доступен как
  необязательный адаптер по умолчанию. Вход, MFA и одобрение администратора
  при необходимости остаются за владельцем аккаунта.

Подробности: [три режима работы](docs/WORKFLOW_MODES.ru.md).

Живой экспорт в GUI и CLI по умолчанию использует **REST + Web SDK**. Без JSON
Web SDK экспорт остановится, а не молча сократит охват. Для экспорта без него
явно выберите **Только REST (меньше данных)** в GUI либо `--rest-only` в CLI.
CLI не принимает `--rest-only` вместе с `--websdk-json` или `--existing-json`.
Экспорт списка ссылок в GUI сейчас требует явного выбора только REST;
объединённый захват выполняется для одной доски за раз.
Преобразование готового JSON работает без нового захвата.

| Метод | Что сохраняет текущий экспортёр | Основные ограничения |
|---|---|---|
| Только REST | Доступные тексты, стикеры, фигуры, фреймы, карточки, связи, изображения, документы и встроенные материалы; детали связей и групп, состав групп, назначения тегов, сведения о доске; экспериментальные mind map, если режим включён; доступные комментарии и вложения | Охват всех закрытых веток не подтверждён; вложения могут быть превью или сформированными PDF/HTML |
| Захват Web SDK | Поддерживаемые объекты доски, группы/теги, экспериментальные фигуры и mind map, индексы слоёв и метаданные экспортирующего приложения; может заполнить пустые поля REST | Недоступные методы отмечаются; метаданные других приложений недоступны; комментарии/файлы получает REST-путь |
| REST + Web SDK (по умолчанию) | Объединение обоих источников с исходными объектами и происхождением полей; общие данные REST имеют приоритет | Ограничения API сохраняются; некоторые виджеты отдают геометрию без содержимого |

[Независимая сверка и последующие исправления](docs/MIRO_EXPORT_AUDIT_2026-10-06.md) описывают исправленную ошибку пагинации тегов, добавленное чтение и оставшиеся живые проверки. JSON хранит полученные исходные данные. Canvas показывает только то, что
поддерживают его формат и конвертер. Поэтому охват JSON и видимые объекты
Canvas различаются. Ни один метод не гарантирует все детали Miro. Сравнение
показано и на странице источника, рядом с инструкцией Web SDK.

GUI разделяет четыре сценария:

- **Miro account**: **Set up Miro app** принимает credentials на время
  сеанса, затем OAuth, список видимых досок и выбор одной доски. В режиме
  **Code automation** сохраняет только токен в системном хранилище.
- **Miro URL**: экспорт одной ссылки.
- **Miro URL list**: экспорт ссылок из Markdown или JSON.
- **Existing JSON**: локальная конвертация без обращения к Miro.

### Выбор формата вывода

CLI сохраняет прежний формат по умолчанию — `advanced-canvas`. GUI начинает
с **Экспорта данных** (`raw-json`); **Для Obsidian** предлагает `miro-canvas`
и три формата Canvas. Установка Advanced Canvas включается отдельно.
Локальный черновик общей схемы также проверяет редактируемые контуры плагина,
оформление изображений, точный состав групп, нативное дерево mind map и политику
углов карточек. Добавления сохраняют schemaVersion 1 и не меняют miroSource.
Публикация схемы и обновление pin плагина ещё ожидаются; команды конвертера не
изменены. [Контракт черновика](docs/NATIVE_EDITING_SCHEMA.md).

Все четыре формата доступны через `--format`:

- `advanced-canvas` (по умолчанию): сегодняшний Canvas для плагина
  [Advanced Canvas](https://github.com/Developer-Mike/obsidian-advanced-canvas), с самым богатым оформлением.
- `native-canvas`: обычный [JSON Canvas 1.0](https://jsoncanvas.org/spec/1.0/),
  без плагинов. Текст становится Markdown; HTML в файле не остаётся.
- `miro-canvas`: для плагина [`miro-canvas`](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas), который
  рисует внешний вид Miro (шрифты, цвета, формы, фреймы) по сохранённым
  исходным данным.
- `raw-json`: Canvas не создаётся вовсе, сохраняется только канонический
  JSON-экспорт Miro. Имеет смысл только при экспорте из Miro; у
  `--existing-json` входные данные уже являются этим JSON, поэтому такой
  формат отклоняется с понятной ошибкой.

```powershell
miro2obsidian `
  --existing-json `
  --source-json path\to\board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder `
  --format native-canvas
```

### Общие вложения

По умолчанию после записи Canvas одинаковые вложения (один и тот же файл
или картинка, побайтово) объединяются в одну общую копию вместо того,
чтобы оставаться в служебной папке `<board>_files` своей доски. Две доски
с одной и той же картинкой, или одна доска, импортированная дважды,
оказываются ссылающимися на один и тот же файл, а не хранят по своей копии.

Общие файлы лежат в `Miro attachments/` рядом с настроенной в хранилище
папкой для вложений (или в корне хранилища, если такая папка не задана),
с именем `<исходное имя>-<хеш содержимого><расширение>`. Манифест
`.miro2obsidian/attachments.json` хранит соответствие хеша содержимого
файлу; он перестраивается сам, если общий файл был вручную изменён или
удалён. Экспортированный `.html`-документ остаётся в своей служебной
папке, так как может ссылаться на файлы рядом с собой по имени.

Флаг `--keep-board-attachments` (CLI) или снятая галочка «Хранить
одинаковые вложения один раз» (GUI) сохраняют прежнюю раскладку — по одной
копии вложений на каждую доску.

### Максимально полный экспорт

[Инструкция для начинающих](docs/MIRO_APP_SETUP.ru.md) объясняет каждый экран
Miro, сложность и выигрыш, установку в team, частые ошибки и будущую
автоматизацию первого запуска.

1. Создайте собственное Miro Developer App в team целевой доски.
2. Добавьте OAuth redirect URI `http://localhost:8765/callback`.
3. Включите `boards:read` и `team:read`. `boards:write` нужен только probe-
   скриптам, которые намеренно создают тестовые элементы.
4. Задайте credentials локально:

```powershell
$env:MIRO_CLIENT_ID = "<your app client id>"
$env:MIRO_CLIENT_SECRET = "<your app client secret>"
$env:MIRO_REDIRECT_URI = "http://localhost:8765/callback"
```

5. Запустите Web SDK exporter на отдельном порту:

```powershell
miro2obsidian websdk-serve --port 8766
```

6. Укажите `http://localhost:8766/index.html` как App URL, установите
   приложение в team доски, откройте его на доске и нажмите **Export board**.
7. Передайте скачанный JSON в production pipeline:

```powershell
miro2obsidian `
  --oauth `
  --board-id <board_id> `
  --websdk-json path\to\websdk-board.json `
  --source-json path\to\canonical-board.json `
  --vault-root path\to\ObsidianVault `
  --target-dir path\to\ObsidianVault\CanvasFolder
```

По умолчанию REST и Web SDK должны описывать одну доску, быть не старше 24
часов и отличаться по времени не более чем на 60 минут. Pipeline не публикует
результат при неполной пагинации, комментариях, обязательных ассетах,
несовпадении досок или повреждённом Canvas.

Для локального OAuth можно скопировать `.miro_oauth.local.example.json` в
игнорируемый `.miro_oauth.local.json`. Для автоматизации предпочтительнее
переменные окружения.

## Критерий полноты

Успешный maximum export требует:

- полную REST-пагинацию;
- все страницы доступных REST-коллекций комментариев с проверкой счётчиков ответов и полученных ссылок продолжения;
- свежий Web SDK capture `maximum_board_v1`;
- совпадающую идентичность доски;
- отсутствие пропавших обязательных assets;
- `completeness.complete: true` и `capture_complete: true`;
- уникальные Canvas node ID и валидные ссылки на файлы и edges.

`board_complete` намеренно остаётся `false`: публичные API Miro не обещают
доступ к скрытым внутренним данным неподдерживаемых widgets. Web SDK не заменяет
REST comments; часть данных таблиц, документов, slides и unsupported items может
не отдаваться ни одним публичным источником.

У комментариев `complete` означает сбор страниц доступной коллекции.
`completeness.comments.thread_coverage` показывает проверку ответов и явно
отмечает неподтверждённый охват всех закрытых веток. Успешный экспорт сам по
себе не доказывает, что API вернул все ветки доски.

Смотрите [фактические отличия Miro и Canvas](docs/MIRO_VS_CANVAS_DISPLAY_GAPS.ru.md)
и [матрицу возможностей Miro](docs/MIRO_CAPABILITIES.md).

## Проверка

Полный regression loop:

```powershell
python -m scripts.run_regression
```

Быстрый структурный прогон без browser screenshots:

```powershell
python -m scripts.run_regression --skip-render
```

Отдельные проверки:

По умолчанию pytest собирает только `tests/` этого репозитория. Вложенные
рабочие копии, архивы и экспорты в игнорируемой папке `work/` в набор не входят.

```powershell
python -m compileall -q Json_2_Canvas Miro_2_Json miro2obsidian scripts tools tests Miro_2_Obsidian_GUI.py
python -m ruff check Json_2_Canvas Miro_2_Json miro2obsidian scripts tools tests Miro_2_Obsidian_GUI.py
python -m pytest -q
node tests\websdk_serialization_smoke.js tools\miro_websdk_exporter\exporter.js
node tests\websdk_capture_completeness_smoke.js tools\miro_websdk_exporter\exporter.js
```

Web-renderer служит быстрой диагностикой. Источником истины для визуального
результата остаётся настоящий Obsidian: откройте сконвертированную доску в хранилище.

## Документация

- [English documentation index](docs/README.md)
- [Подключение собственного Miro app](docs/MIRO_APP_SETUP.ru.md)
- [Web SDK exporter](tools/miro_websdk_exporter/README.md)
- [Отличия Miro и Canvas](docs/MIRO_VS_CANVAS_DISPLAY_GAPS.ru.md)
- [Матрица возможностей Miro](docs/MIRO_CAPABILITIES.md)
- [Source-expansion runbook](docs/SOURCE_EXPANSION.md)
- [Плагин Obsidian `miro-canvas`](https://github.com/NixWrk/Obsidian-Plugin---Miro-Canvas)
- [Roadmap](ROADMAP.md)
- [Формат fixtures](tests/fixtures/README.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## Безопасность

Нельзя коммитить OAuth client secrets, access tokens, callback URL с
`code=...`, приватные board exports и локальные `.env`. Перед публикацией fork
прочитайте [`SECURITY.md`](SECURITY.md).

## Лицензия

Проект опубликован по [лицензии MIT](LICENSE). Miro, Obsidian, JSON Canvas,
необязательные плагины и Python-зависимости сохраняют собственные условия и
лицензии; подробности приведены в
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Это независимый проект совместимости. Он не связан с Miro или Obsidian и не
одобрен ими.
