# Модели

Все файлы лежат в `workspace/models` (в git не попадают) и копируются в образ
при сборке. Во время работы контейнер ничего не качает.

| Папка | Что | Откуда |
| --- | --- | --- |
| `gguf/backbone-ptq.gguf` | ZONOS3-Mini, языковая модель (Q4_0/Q8_0, ~0,7 ГБ) | huggingface.co/Zyphra/ZONOS3-Mini, `gguf/` |
| `gguf/zac-keep2.gguf` | декодер звука 44,1 кГц | там же |
| `gguf/spk-encoder.gguf` | эмбеддинг голоса по образцу | там же |
| `gguf/zac-encoder.gguf`, `gguf/ssl-teacher.gguf` | клонирование «по сырому образцу» (режим сервера по умолчанию) | там же |
| `gguf/steer.gguf` | управление эмоциями, стилем, темпом | там же |
| `ruaccent/`, `ruaccent-koziev/` | RUAccent 1.5.8.3 (ударения) | скопировано из chatterbox-skyrim/workspace/models |

Скачать заново: `docker build -f Dockerfile.models -o workspace/models/gguf .`
Контрольные суммы пишутся в `workspace/models/gguf/SHA256SUMS`.

Код сервера: github.com/Zyphra/ZONOS3-Mini, коммит `9d9dfaae33f8b8303f22966e7b047fb976f261b2`
(Apache-2.0), собирается внутри Dockerfile (C++/ggml, CUDA).
