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
- [ ] **Список источников** для описания — кодом, не руками, и последним: сначала соберите описание без списка
      (шаг 1, на месте списка — пусто) в файл и узнайте его размер: `wc -c < /tmp/description.txt`. Бюджет списка —
      5 000 байт YouTube минус этот размер минус запас 100:
      `/opt/homebrew/bin/python3.12 newsroom/tools/sources_block.py /tmp/research_dossier.json --script /tmp/script.json --check --budget <бюджет>`.
      - В списке — источники фактов, групп и кластеров, на которые ссылается сценарий, а не всё досье
        (`policy.md`, «Исторические серии»).
      - Пометки «(de pago)» и «(medio estatal)» инструмент ставит сам. Умершую страницу (404, «не найдено», сайт
        недоступен) он даёт архивной копией, страницу, закрытую только для ботов, — живой ссылкой, как hub.
      - Не помещается полный список — инструмент сам печатает короткую форму без заголовков (издание, дата,
        ссылка) и пишет это в stderr. Код 3 — не помещается и она: сократите суть или главы, список не режьте.
        Код 1 — битая ссылка (её меняет Research), 2 и 4 — не тот файл.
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

По шаблону YouTube из `channels/8bitnews-es/metadata.md` с тремя отличиями: главы, источники сценария списком
вместо страницы источников (шаг 0), ссылка на плейлист. Всё описание — до 5 000 байт. Заголовок, суть и хэштеги — из `metadata.youtube` одобренного сценария.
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

## 4. После обработки на YouTube

hub после загрузки сверяет видео с тем, что просил (`internal/publisher/publisher.go`, `notAsAsked`). Вручную — то же,
когда Studio закончит обработку (Content → видео → Details):
- [ ] Visibility — **Private** с расписанием (Scheduled), а не Public и не Unlisted.
- [ ] Дата и время расписания — ровно те, что выбрал владелец (по Мадриду).
- [ ] Altered content — **Yes**: метка AI на месте.
- [ ] Обложка — наша, а не кадр YouTube (hub ставит её только после обработки: до неё Short мог оставить свой кадр).
Что-то не так — исправить в Studio и проверить ещё раз; не получается — владельцу, ролик с расписания снять.

## 5. В момент выхода эпизода

- [ ] Эпизод стал Public: проверить главы на шкале, субтитры, обложку, конечную заставку, плейлист.
- [ ] **Связанное видео** у каждого Short этого эпизода: Content → Shorts → Short → Details → Related video → эпизод →
      Save. Раньше нельзя: YouTube связывает только с видео Public или Unlisted.
- [ ] В описании Short — ссылка на эпизод вместо даты.
- [ ] В `series/gaza/episodes.yaml` у эпизода — `published: {date: "ГГГГ-ММ-ДД", youtube_id: "…"}`: следующий эпизод
      берёт это в `prior_coverage`, а Shorts — в описание.

## 6. Архив серии (не меньше 4 лет)

`policy.md` («Претензии и хранение»): досье, сценарий, отчёты Legal и исходники ролика храним не меньше 4 лет — это
главное доказательство добросовестности канала. Новостные ролики хранит hub; эпизоды серии в hub не попадают, поэтому
архив серии — отдельный. Предложение (ничего пока не загружено, нужно ✅ владельца):
- **Где** — бакет R2 `8bitnews-media`, тот же, где hub хранит ролики, под префиксом `series/gaza/ep<N>/` (Short —
  `series/gaza/ep<N>/short<K>/`). hub из этого бакета ничего не удаляет и читает только `releases/`
  (`internal/costs/sync.go`), так что `series/` ему не мешает.
- **Что** — `research_dossier.json`, `story_brief.json`, `script.json`, все `legal_review` (по сценарию и по ролику),
  отчёт QA, если был, `description.txt` (как ушло на YouTube), `package.json`, `video.mp4`, `cover.png`,
  `subtitles.srt`, `timeline.json`, ключевые кадры; файл `README.txt` с id задач и артефактов PolyMaths, датой выхода
  и id видео на YouTube.
- **Как** — ключом из `~/.config/8bitnews/deploy.env` (`R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
  `R2_MEDIA_BUCKET`), `rclone` без файла конфигурации:
  ```
  set -a; . ~/.config/8bitnews/deploy.env; set +a
  RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare RCLONE_CONFIG_R2_ENDPOINT="$R2_ENDPOINT" \
  RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" \
    rclone copy archive/ep<N>/ "r2:$R2_MEDIA_BUCKET/series/gaza/ep<N>/" --immutable
  ```
  `--immutable` не перезаписывает уже сохранённое: новая версия файла — под новым именем (`script.v2.json`).
- **Когда** — в день выхода эпизода, вместе с шагом 5.
