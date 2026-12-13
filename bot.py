import json
import re
from html import escape
import os
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agent import Agent
from config import load_env

OPERATOR = int(os.getenv("OPERATOR_ID") or 0)
NETWORK_ERRORS = (OSError, HTTPException, ValueError)


def api(method, **params):
    url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/{method}"
    request = Request(url, json.dumps(params).encode(), {'Content-Type': 'application/json'})
    with urlopen(request, timeout=35) as response:
        return json.load(response)['result']


def send(chat, text):
    for start in range(0, len(text), 3900):
        api('sendMessage', chat_id=chat, text=text[start:start + 3900])


def send_faq(chat, text):
    # Только ответы из CSV содержат доверенную разметку ссылок.
    formatted = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', r'<a href="\2">\1</a>', escape(text))
    api('sendMessage', chat_id=chat, text=formatted, parse_mode='HTML')


def forward(user, text, result):
    if user == OPERATOR:
        reason = {'unsafe': 'рискованная просьба или мат', 'complaint': 'жалоба',
                  'missing': 'нет ответа в базе'}[result['category']]
        return 'operator_test', f'Проверка передачи оператору. Причина — {reason}. Вы уже в чате оператора.'
    ticket = (f"Обращение {result['case_id']}\nКатегория {result['category']}\n"
              f"Для ответа используйте /reply {user} текст\n"
              f"Или нажмите «Ответить» на этом сообщении.\n\n{text}")
    try:
        send(OPERATOR, ticket)
        return 'handed_off', 'Обращение передано оператору. Ожидайте ответа.'
    except NETWORK_ERRORS:
        return 'handoff_failed', 'Не удалось связаться с оператором. Попробуйте позже.'


def operator_reply(target, text):
    if not text.strip():
        return send(OPERATOR, 'Отправьте ответ текстом.')
    if target == OPERATOR:
        return send(OPERATOR, 'Тестовый ответ оператора принят. Другим пользователям он не отправлен.')
    try:
        send(target, 'Оператор: ' + text)
    except NETWORK_ERRORS:
        return send(OPERATOR, 'Ответ не доставлен. Проверьте CHAT_ID и соединение.')
    return send(OPERATOR, 'Ответ отправлен.')


def handle(agent, message):
    chat = message.get('chat', {})
    if chat.get('type') != 'private':
        return
    user = chat['id']
    text = message.get('text', '')
    if text == '/start':
        return send(user, 'Задайте вопрос о поступлении в Бауманку. Для подбора ответа вопрос может быть отправлен внешнему сервису ИИ. Сложные обращения '
                          'получит оператор. Не отправляйте персональные данные.')
    if text == '/report':
        return send(user, agent.journal.report() if user == OPERATOR else 'Только для оператора.')
    if text.split(maxsplit=1)[:1] == ['/reply']:
        if user != OPERATOR:
            return send(user, 'Только для оператора.')
        parts = text.split(maxsplit=2)
        if len(parts) != 3 or not parts[1].isdecimal() or len(parts[1]) > 20:
            return send(user, 'Используйте /reply CHAT_ID текст')
        return operator_reply(int(parts[1]), parts[2])

    original = message.get('reply_to_message')
    if user == OPERATOR and original:
        author = original.get('from', {}).get('id')
        body = original.get('text', '')
        if author == OPERATOR:
            return operator_reply(OPERATOR, text)
        # Адресат берётся только из заголовка карточки, отправленной нашим ботом.
        if str(author) == os.getenv('BOT_TOKEN', '').split(':')[0]:
            if body.startswith('Проверка передачи оператору.'):
                return operator_reply(OPERATOR, text)
            ticket = re.match(r'Обращение [0-9a-f]{32}\nКатегория (?:missing|unsafe|complaint)\n'
                              r'Для ответа используйте /reply ([0-9]{1,20}) текст\n', body)
            if ticket:
                return operator_reply(int(ticket[1]), text)
        return send(user, 'Нажмите «Ответить» на карточке обращения или используйте /reply CHAT_ID текст.')

    result = agent.answer(text)
    reply = result['text']
    action = {'faq': 'answered', 'web': 'answered', 'model_error': 'fallback'}.get(result['category'], 'refused')
    if result['handoff']:
        action, reply = forward(user, text, result)
    try:
        if result['category'] == 'faq':
            send_faq(user, reply)
        else:
            send(user, reply)
    except NETWORK_ERRORS:
        if not result['handoff']:
            action = 'reply_failed'
        print('Не удалось уведомить пользователя.')
    agent.finish(result, action)


def process(agent, message):
    try:
        handle(agent, message)
    except Exception as error:
        print('Ошибка обработки сообщения', type(error).__name__)


def main():
    global OPERATOR
    load_env()
    OPERATOR = int(os.getenv("OPERATOR_ID") or 0)
    if OPERATOR <= 0:
        raise SystemExit("Укажите числовой OPERATOR_ID в .env")
    if os.getenv('BOT_TOKEN') in (None, '', 'PASTE_YOUR_TELEGRAM_BOT_TOKEN_HERE'):
        raise SystemExit('Укажите токен от @BotFather в файле .env')
    if not (os.getenv('NEURALGATE_API_KEY') or os.getenv('HACKCLUB_API_KEY')):
        print('Ключ API отсутствует. Доступны точные ответы из базы.')
    with ThreadPoolExecutor(max_workers=2) as workers:
        poll(Agent(), workers)


def connection_error(error):
    reason = getattr(error, 'reason', error)
    if isinstance(reason, socket.gaierror):
        return 'DNS не нашёл api.telegram.org. Проверьте сеть и настройки DNS.'
    if isinstance(reason, ssl.SSLError):
        return 'Ошибка защищённого соединения. Проверьте дату и сертификаты Windows.'
    if isinstance(reason, TimeoutError):
        return 'Telegram не ответил вовремя. Проверьте стабильность сети.'
    if isinstance(reason, ConnectionError):
        return 'Соединение прервано или отклонено. Проверьте сеть и прокси.'
    if isinstance(error, ValueError):
        return 'Не удалось прочитать ответ Telegram. Проверьте прокси и доступ к сети.'
    return 'Ошибка подключения к Telegram.'


def poll(agent, workers):
    offset = 0
    connected = False
    print('Подключение к Telegram. Для остановки нажмите Ctrl+C.')
    while True:
        try:
            updates = api('getUpdates', offset=offset, timeout=15 if connected else 0,
                          allowed_updates=['message'])
            if not connected:
                print('Telegram подключён. Бот принимает сообщения.')
                connected = True
            for update in updates:
                offset = update['update_id'] + 1
                workers.submit(process, agent, update.get('message', {}))
        except HTTPError as error:
            connected = False
            if error.code in (401, 404):
                raise SystemExit('Telegram отклонил токен. Проверьте BOT_TOKEN в .env.')
            if error.code == 409:
                raise SystemExit('Конфликт Telegram. Остановите второй экземпляр бота или отключите webhook.')
            print('Ошибка Telegram', error.code)
            time.sleep(3)
        except NETWORK_ERRORS as error:
            connected = False
            reason = getattr(error, 'reason', error)
            print(connection_error(error), type(reason).__name__, 'Повтор через 3 секунды.')
            time.sleep(3)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
