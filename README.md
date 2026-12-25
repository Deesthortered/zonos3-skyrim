# zonos3-skyrim

Тестовый стенд TTS **ZONOS3-Mini** (Zyphra) для SkyrimNet, по образцу
chatterbox-skyrim и gigaam-skyrim.

Внутри контейнера:

* `zonos3-server` — родной C++/ggml сервер ZONOS3 на CUDA, порт 1919
  (там же веб-студия: http://localhost:1919);
* `proxy.py` — прослойка для движка SkyrimNet **OpenAICompatibleTTS**
  (`POST /v1/audio/speech`), порт 7860 → снаружи **7870**. Принимает запрос в
  любом виде, находит текст и образец голоса, ставит ударения (RUAccent) и
  зовёт `/v2/generate`. Режим «шпион» сохраняет **форму** каждого запроса
  (имена полей, размеры, без текста) в `workspace/requests/`.

Ничего не пишет в лог текст реплик (включается только `LOG_TEXT=true`),
исходящие соединения закрыты.

## 1. Модели (один раз)

```powershell
cd D:\Programming\voice\zonos3-skyrim
docker build -f Dockerfile.models -o workspace/models/gguf .
```

RUAccent уже скопирован из chatterbox-skyrim в `workspace/models`.

## 2. Образ

```powershell
docker build -t deesthortered/zonos3-skyrim:0.1 .
```

По умолчанию CUDA собирается только под RTX 30xx (`CUDA_ARCHS=86`). Для RunPod:
`--build-arg CUDA_ARCHS="86;89;90;120"` (дольше).

## 3. Голоса

`python extract-voices.py "<Skyrim>\Data\Skyrim - Voices_ru0.bsa" workspace\voices voices.txt`
вытаскивает образцы из русской озвучки игры (список в `voices.txt`, те же,
что выбраны в SkyrimNet `VoiceSamples.yaml`). Уже сделано: 10 голосов в
`workspace\voices`.

## 4. Прослушивание

```powershell
docker compose up -d
docker logs -f zonos3-skyrim          # ждать "server ready"
docker exec zonos3-skyrim check.sh
docker exec zonos3-skyrim lab.sh      # все голоса x 6 фраз x ударения off/acute
```

Файлы появятся в `workspace\out\<голос>\NN-off.wav` / `NN-acute.wav`.
Один голос: `docker exec zonos3-skyrim lab.sh lydia_eventoned`.
Ручной запрос:

```powershell
curl.exe -s -o test.wav -H "Content-Type: application/json" `
  -d '{\"input\":\"Привет, путник\",\"voice\":\"serana\"}' http://localhost:7870/v1/audio/speech
```

## 5. Проба в игре (позже)

SkyrimNet → TTS → **OpenAICompatibleTTS**, endpoint `http://localhost:7870`.
После первой реплики в `workspace\requests\` будет видно, какие поля шлёт
SkyrimNet, и прокси подстроим под них.

## Переменные

| Переменная | По умолчанию | Что |
| --- | --- | --- |
| `RU_STRESS` | `off` (acute на слух хуже) | `off` / `acute` (знак ударения U+0301) / `plus` (`+` перед гласной) |
| `ZONOS3_DEVICE` | `gpu` | `cpu` — без видеокарты |
| `ZONOS3_SPEAKER_MODE` | `embedding` (compose) | `embedding` — «слепок» голоса, мало памяти; `reference` — по сырому образцу, +5,6 ГБ видеопамяти |
| `INTERJ_NORMALIZE` | `true` | переписывать междометия в формы, которые модель произносит хорошо («Ахх»→«Аах», «Хаах»→«Хах», «Даааа»→«Да-а-а», «О-ох»→«Ох,»); в запросе можно выключить `x_interj: off` |
| `SPY`, `SPY_MAX` | `true`, `20` | сохранять форму запросов |
| `SPY_TEXT`, `LOG_TEXT` | `false` | писать текст реплик (только для отладки) |
| `ZONOS3_ARGS` | пусто | доп. флаги `zonos3-server` |
