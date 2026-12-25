# Модели

Все файлы лежат в `workspace/models` (в git не попадают) и копируются в образ
при сборке. Во время работы контейнер ничего не качает.

| Папка | Что | Откуда |
| --- | --- | --- |
| `gguf/backbone-ptq.gguf` | ZONOS3-Mini, языковая модель (Q4_0/Q8_0), 663 МБ | huggingface.co/Zyphra/ZONOS3-Mini, `gguf/` |
| `gguf/zac-keep2.gguf` | декодер звука 44,1 кГц, 452 МБ | там же |
| `gguf/spk-encoder.gguf` | эмбеддинг голоса по образцу (режим `embedding`), 45 МБ | там же |
| `gguf/zac-encoder.gguf`, `gguf/ssl-teacher.gguf` | клонирование «по сырому образцу» (режим `reference`), 4,03 ГБ + 1,55 ГБ, грузятся на GPU только при первом таком запросе | там же |
| `gguf/steer.gguf` | управление эмоциями, стилем, темпом, 0,2 МБ | там же |
| `ruaccent/`, `ruaccent-koziev/` | RUAccent 1.5.8.3 (ударения) | скопировано из chatterbox-skyrim/workspace/models |

Скачать заново: `docker build -f Dockerfile.models -o workspace/models/gguf .`
Контрольные суммы (скачано 25.12.2026):

```
66fceb6d73a8c30bde80249e4112bb308380ab7f3384fa11c8e4048115e4ceec  backbone-ptq.gguf
834e5b70b88294afc3c702a478487e0664dcc6b574c16fc6167d72444aabeafd  zac-keep2.gguf
9539f340b70be246005403b9c254732e180e85e0b3c57fb1973f0d6bc6c59bdc  spk-encoder.gguf
4c4335196486fd24cc56b24a40ac4548f8cc58a6400bce8e4af4e72160b18053  zac-encoder.gguf
59e4f150e1ccdf54e6349b06605c2274f2262139678688025b6614f1393e415a  ssl-teacher.gguf
6e8e3f86e89a09801ce083b9286f43263ec696acfaff72e25aca537aa9efa90c  steer.gguf
```

Код сервера: github.com/Zyphra/ZONOS3-Mini, коммит `9d9dfaae33f8b8303f22966e7b047fb976f261b2`
(Apache-2.0), собирается внутри Dockerfile (C++/ggml, CUDA).
