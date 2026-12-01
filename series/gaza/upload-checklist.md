# Gaza, historia de un conflicto — ручная загрузка в YouTube Studio

Эпизоды серии и их Shorts на пилоте загружаются вручную: hub их не принимает (`series/gaza/rules.md`, «Как идёт
работа на пилоте»). Чек-лист повторяет то, что hub делает при загрузке новостей через API (`internal/publish`,
`internal/youtube`), и добавляет то, чего у hub нет: главы, субтитры, плейлист, конечную заставку и «связанное видео».
Названия полей — как в YouTube Studio на английском.

## 0. До загрузки

- [ ] Эпизод прошёл Legal по сценарию и по готовому ролику, и есть ✅ владельца на этот ролик (эпизод или Short).
- [ ] Файлы пакета studio (`out/<эпизод>/`): `video.mp4` (16:9, 1920×1080; у Short — 9:16), `cover.png`,
      `subtitles.srt`, `timeline.json`, `script.json`. Досье и одобренный сценарий — JSON-артефакты задач PolyMaths
      (`python3 newsroom/tools/pm_artifact.py <id> > /tmp/<kind>.json`).
- [ ] **Ссылки.** `/opt/homebrew/bin/python3.12 newsroom/tools/source_check.py /tmp/research_dossier.json --script
      /tmp/script.json` — каждая строка `ok` или `archived`. Строка `bad` — блокер: источник меняет Research, не загрузка.
      (На этом Mac python3 из python.org не видит сертификаты: нужен Python из Homebrew.)
- [ ] **Архив.** Отправить источники досье в Wayback через hub, как это делает конвейер после одобрения досье
      (нужны `HUB_URL` и `HUB_API_KEY`):
      `python3 -c 'import json,sys; sys.path.insert(0,"newsroom/tools"); from hublib import Hub; print(Hub().archive_sources(json.load(open(sys.argv[1]))))' /tmp/research_dossier.json`
- [ ] **Список источников** для описания — кодом, не руками:
      `/opt/homebrew/bin/python3.12 newsroom/tools/sources_block.py /tmp/research_dossier.json --script /tmp/script.json --check`.
      Пометки «(de pago)» и «(medio estatal)» и архивные копии умерших страниц инструмент ставит сам. В stderr — размер:
      всё описание YouTube — до 5 000 байт.
- [ ] **Главы** — таймкоды начала каждой главы (сцена, чей `on_screen_text` начинается с «Capítulo»):
      ```
      python3 - out/<эпизод> <<'EOF'
      import json, pathlib, sys
      d = pathlib.Path(sys.argv[1])
      text = {s["id"]: s.get("on_screen_text", "") for s in json.loads((d / "script.json").read_text())["scenes"]}
      print("00:00 Introducción")
      for s in json.loads((d / "timeline.json").read_text())["scenes"]:
          if text.get(s["scene_id"], "").startswith("Capítulo"):
              t = int(s["start_s"])
              print(f"{t // 60:02d}:{t % 60:02d} {text[s['scene_id']]}")
      EOF
      ```
      YouTube требует: первая метка 00:00, не меньше трёх меток, каждая глава не короче 10 с.
- [ ] **Обложка** — не больше 2 МБ (предел YouTube, тот же проверяет hub). Больше — `sips -s format jpeg cover.png
      --out cover.jpg`.

## 1. Описание

По шаблону YouTube из `channels/8bitnews-es/metadata.md` с тремя отличиями: главы, полный список источников вместо
страницы источников, ссылка на плейлист. Заголовок, суть и хэштеги — из `metadata.youtube` одобренного сценария.
Строку «Aviso sobre IA» не меняем ни на букву (`countries/es/legal.md#ai-disclosure`).

```
{summary}

Capítulos:
{главы из шага 0}

Gaza, historia de un conflicto: la historia del conflicto contada con documentos y con la versión de cada parte. Todos los episodios: {ссылка на плейлист серии}

Fuentes:
{вывод sources_block.py}

Aviso sobre IA: guion escrito con IA, narración sintética e imágenes de pixel art generadas con IA; las personas reales aparecen de forma estilizada.
Correcciones: {тот же контакт, что в описаниях новостей канала}

{hashtags}
```

У Short вместо глав — строка «Episodio completo: {ссылка на эпизод}» (пока эпизод не вышел — «Episodio completo en
el canal el {дата}»), источники — те, на которые ссылаются сцены отрывка (сценарий Short в `--script`).

## 2. Загрузка эпизода (Create → Upload videos)

**Details**
- [ ] Title — `metadata.youtube.title` сценария.
- [ ] Description — из шага 1.
- [ ] Thumbnail — `cover.png` (или `cover.jpg`). hub ставит обложку так же, это поле обязательно: иначе YouTube
      выберет кадр сам.
- [ ] Playlists — «Gaza, historia de un conflicto» (создать один раз: Public, порядок — по номеру эпизода).
- [ ] Audience — «No, it's not made for kids» (hub: `selfDeclaredMadeForKids=false`). Age restriction — нет,
      если Legal не сказал иначе.

**Show more**
- [ ] Paid promotion — нет.
- [ ] Altered content — **Yes** (hub: `containsSyntheticMedia=true`; `policy.md`, «Раскрытие»).
- [ ] Automatic chapters — выключить: главы задаёт описание.
- [ ] Tags — `metadata.youtube.tags` сценария.
- [ ] Language and captions certification: Video language — **Spanish (Spain)**; Title and description language —
      **Spanish (Spain)** (hub: `defaultLanguage` и `defaultAudioLanguage` = `es-ES`). Caption certification — не нужна.
- [ ] License — Standard YouTube License; Allow embedding — да (так ставит hub).
- [ ] Category — **News & Politics** (id 25, как у hub).
- [ ] Comments — по полю `comments` эпизода в `series/gaza/episodes.yaml`: `on` — «On» (как у новостей), `off` —
      «Off» (решение владельца 01.12.2026, `policy.md`, «Исторические серии»).

**Video elements**
- [ ] Subtitles → Upload file → With timing → `subtitles.srt`, язык Spanish (Spain).
- [ ] End screen → элементы «Playlist» (плейлист серии) и «Subscribe»; на последние 8–10 с, на сцену финала
      (не короче 5 с — меньше YouTube не покажет). Плейлист должен быть Public.
- [ ] Cards — не ставим.

**Checks** — без претензий Content ID (музыки в эпизоде нет). Претензия — стоп, владельцу.

**Visibility**
- [ ] Schedule — дата и время по Мадриду, которые выбрал владелец, не в слот новостей канала (11, 14, 17, 19, 21 ч).
      hub ставит так же: Private с `publishAt`. Premiere — нет.

## 3. Загрузка Short

Как эпизод (шаг 2), кроме:
- [ ] Title — заголовок Short из сценария Short; Description — из шага 1 в варианте Short.
- [ ] Thumbnail — в Studio для Short не ставится; кадр обложки выбирается в приложении YouTube, если нужно.
- [ ] Playlists — не добавляем (плейлист — только эпизоды).
- [ ] Comments — как у его эпизода (`comments` эпизода в `episodes.yaml`).
- [ ] End screen и chapters — у Short их нет.
- [ ] Schedule — тизер накануне выхода эпизода (эпизод уже загружен и стоит в расписании), отрывок — после выхода.

## 4. В момент выхода эпизода

- [ ] Эпизод стал Public: проверить главы на шкале, субтитры, обложку, конечную заставку, плейлист.
- [ ] **Связанное видео** у каждого Short этого эпизода: Content → Shorts → Short → Details → Related video → эпизод →
      Save. Раньше нельзя: YouTube связывает только с видео Public или Unlisted.
- [ ] В описании Short — ссылка на эпизод вместо даты.
- [ ] В `series/gaza/episodes.yaml` у эпизода — `published: {date: "ГГГГ-ММ-ДД", youtube_id: "…"}`: следующий эпизод
      берёт это в `prior_coverage`, а Shorts — в описание.
