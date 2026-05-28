# Ответы на негативные отзывы OZON — ВМПАВТО

Система генерации ответов на негативные отзывы покупателей с использованием **DeepSeek API** и базы знаний компании (RAG).

## Формат базы знаний (JSON)

Основной файл: `data/knowledge_base.json`

```json
[
  {
    "Название товара": "ВМПАВТО Motive SN 5W-30 Масло моторное, Синтетическое, 4 л",
    "оценка": 2,
    "отзыв": "Пришло 4 литра вместо 5, отказ.",
    "ответ": "Здравствуйте! ..."
  },
  {
    "Название товара": "ВМПАВТО Modern SP 5W-30 Масло моторное, 4 л",
    "SKU": "123456789",
    "отзыв": "Коробка порвана.",
    "ответ": "Здравствуйте! ..."
  }
]
```

Поля:
- **Название товара** — название позиции
- **SKU** — необязательно, может отсутствовать
- **оценка** — необязательно, число от 1 до 5
- **отзыв** — текст негативного отзыва
- **ответ** — эталонный ответ ВМПАВТО

## Быстрый старт

```bash
pip install -r requirements.txt

copy .env.example .env
# Укажите DEEPSEEK_API_KEY в .env

# Конвертация .docx → JSON + индекс RAG
python -m src.build_index --docx "База_знаний_ВМПАВТО_негативные_отзывы.docx"

# Добавление данных из reviews-and-answers.json
python -m src.merge_knowledge --extra reviews-and-answers.json

# Или пересборка из готового JSON
python -m src.build_index --json data/knowledge_base.json

# Генерация ответа
python -m src.predict --review "Пришло 4 литра вместо 5" --product "ВМПАВТО Motive SN 5W-30" --rating 2

# Веб-интерфейс
python -m src.web
```

## Структура проекта

```
data/
  knowledge_base.json   # база знаний в JSON
  train.jsonl / val.jsonl
  knowledge_index.pkl   # индекс RAG
src/
  schema.py             # схема полей JSON
  parse_docx.py         # парсинг .docx → JSON
  merge_knowledge.py    # слияние JSON-источников
  build_index.py        # подготовка индекса
  knowledge_base.py     # поиск похожих примеров
  deepseek_client.py    # клиент DeepSeek API
  prompts.py            # системный промпт
  predict.py            # генерация ответа
  web.py                # веб-интерфейс
web/
  index.html
  styles.css
  app.js
```

## Обновление базы знаний

1. Отредактируйте `data/knowledge_base.json` вручную, **или**
2. Обновите `.docx` и выполните `python -m src.build_index --docx ...`
