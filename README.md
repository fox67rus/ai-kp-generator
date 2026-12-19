# ai-kp-generator

AI generator of personalized commercial proposals: reads clients from CSV/XLSX, generates the proposal text via the OpenAI API and saves a PDF per company.

## Setup

```bash
uv sync
cp .env.example .env   # then fill in OPENAI_API_KEY
```

## Tests

```bash
uv run pytest
uv run ruff check .
```
