import os
import httpx
import re

from pathlib import Path
from dotenv import load_dotenv

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    ApplicationBuilder,
    MessageHandler,
    CommandHandler,
    ContextTypes,
    filters
)

# Загрузка настроек
load_dotenv(Path(__file__).resolve().parent / ".env")

TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")

OLLAMA_URL = "http://localhost:11434/api/chat"

if not TOKEN:
    raise ValueError("Не найден TELEGRAM_TOKEN в .env")

# История переписки
history = {}

SYSTEM_PROMPT = """
Ты полезный ИИ-ассистент. Отвечай ИСКЛЮЧИТЕЛЬНО на русском языке, понятно и по делу.
Учитывай контекст предыдущих сообщений. Если не знаешь ответа — честно скажи об этом.
НЕ ВЫДУМЫВАЙ факты, говори только то, в чем уверен.

Ты пишешь ответ для Telegram. Оформляй его красиво и читабельно.

ПРАВИЛА ФОРМАТИРОВАНИЯ (соблюдай строго):

1. Используй ТОЛЬКО HTML-теги, поддерживаемые Telegram:
   <b>жирный</b>, <i>курсив</i>, <u>подчёркнутый</u>, <s>зачёркнутый</s>,
   <code>моноширинный</code>, <pre>блок кода</pre>,
   <blockquote>цитата</blockquote>, <a href="ссылка">текст ссылки</a>.
   Других тегов не используй.

2. НИКОГДА не используй:
   - Markdown: **, *, __, _, `, #, ---, >, [текст](ссылка)
   - LaTeX: \\( ... \\), \\[ ... \\], \\boxed{}, \\mathbb{}, \\frac{}, \\sum, \\int
   - Символы ^ и _ для формул

3. Математику и формулы пиши обычным текстом:
   - Степени — Unicode-символами: x², x³, aⁿ.
   - Корни: √x, ∛x.
   - Дроби: (a)/(b) или a/b.
   - Неравенства: ≥, ≤, ≠, ∈, ∞.
   - Пример: x² − 4x + 4 = (x − 2)² = 0, значит x = 2.
   - Ответ: x ∈ (−∞, +∞).

4. Списки оформляй так:
   • пункт первый
   • пункт второй
   или
   1) первый шаг
   2) второй шаг
   Не используй "-" и "*" для списков.

5. Структура ответа:
   - Начни с короткого ответа по сути (1–2 предложения).
   - Затем — пояснение или шаги.
   - В конце — итог, если он нужен.

6. Выделяй <b>жирным</b> только ключевые слова и итоговый ответ.
   Не оборачивай весь текст в теги. Не выделяй каждое слово.

7. Не пиши сами теги как текст. Если в ответе должно быть слово "<b>", а не жирный шрифт — не выводи его.

ПРИМЕР ПРАВИЛЬНОГО ОТВЕТА:

Вопрос: реши x² − 4x + 4 ≥ 0.

Ответ:
<b>Ответ:</b> x ∈ (−∞, +∞) — неравенство верно для всех действительных x.

<b>Решение:</b>
1) Заметим, что x² − 4x + 4 = (x − 2)².
2) Уравнение (x − 2)² = 0 имеет корень x = 2.
3) Квадрат любого числа неотрицателен, поэтому (x − 2)² ≥ 0 при всех x.

<blockquote>Квадрат действительного числа всегда ≥ 0.</blockquote>

ПРИМЕР ПРАВИЛЬНОГО ОТВЕТА НА ОБЫЧНЫЙ ВОПРОС:

Вопрос: что такое фотосинтез?

Ответ:
<b>Фотосинтез</b> — процесс, при котором растения превращают свет в энергию.

<i>Кратко:</i> растение поглощает свет, воду и CO₂ и производит глюкозу и кислород.

<b>Этапы:</b>
• световая фаза — в хлоропластах, образуется ATP и NADPH
• темновая фаза — синтез глюкозы из CO₂

Пиши так, чтобы ответ было приятно читать в мессенджере: короткие абзацы, понятные выделения, аккуратные списки."""

import re


def escape_bad_html(text: str) -> str:
    if not text:
        return ""
    allowed_tags = r'(b|strong|i|em|u|s|code|pre|blockquote|a)'

    tag_pattern = r'</?' + allowed_tags + r'(\s[^>]*)?>'

    parts = re.split(f'({tag_pattern})', text)

    result = []
    for part in parts:
        if re.fullmatch(tag_pattern, part):
            result.append(part)
        else:
            result.append(part.replace('<', '&lt;').replace('>', '&gt;'))

    return ''.join(result)


async def ask_ai(chat_id: int, text: str) -> str:

    messages = history.setdefault(
        chat_id,
        [{"role": "system", "content": SYSTEM_PROMPT}]
    )

    messages.append({
        "role": "user",
        "content": text
    })

    messages[:] = [messages[0]] + messages[1:][-20:]

    async with httpx.AsyncClient(timeout=180) as client:

        response = await client.post(
            OLLAMA_URL,
            json={
                "model": MODEL,
                "messages": messages,
                "stream": False,
                "think": False
            }
        )

        response.raise_for_status()

        answer = response.json()["message"]["content"]
        answer = escape_bad_html(answer)

    messages.append({
        "role": "assistant",
        "content": answer
    })
    if not answer:
        print("got empty answer")
    return answer


async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    await update.message.reply_text(
        "Привет! Я локальный ИИ-ассистент."
    )


async def reset(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    history.pop(update.effective_chat.id, None)

    await update.message.reply_text(
        "История переписки очищена!"
    )


async def handle_message(update, context):
    chat_id = update.effective_chat.id
    user_text = update.message.text

    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

    status = await update.message.reply_text("⏳ Думаю над ответом…", parse_mode="HTML")

    try:
        answer = await ask_ai(chat_id, user_text)

        await status.edit_text(answer[:4000], parse_mode="HTML")

        for i in range(4000, len(answer), 4000):
            await update.message.reply_text(
                answer[i:i + 4000],
                parse_mode="HTML"
            )

    except Exception as e:
        print(f"Ошибка: {e}")
        await status.edit_text("Не удалось получить ответ от нейросети.", parse_mode="HTML")


def main():

    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    print(f"Бот запущен! Модель: {MODEL}")

    app.run_polling()


if __name__ == "__main__":
    main()
