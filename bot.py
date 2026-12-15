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

OPERATOR = None
NETWORK_ERRORS = (OSError, HTTPException, ValueError)


def api(method, **params):
    url = f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/{method}"
    request = Request(url, json.dumps(params).encode(), {'Content-Type': 'application/json'})
    with urlopen(request, timeout=25 if method == "getUpdates" else 8) as response:
        body = json.load(response)
        if not isinstance(body, dict) or not body.get('ok') or 'result' not in body:
            raise ValueError('Некорректный ответ Telegram')
        return body['result']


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
        if len(ticket) <= 3900:
            send(OPERATOR, ticket)
        else:
            header = ticket.split('\n\n', 1)[0]
            send(OPERATOR, header + '\n\n' + text[:3500])
            send(OPERATOR, header + '\n\nПродолжение\n' + text[3500:])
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
    text = message.get('text') or ''
    if text.strip() in ('/start', '/reset', '/report'):
        text = text.strip()
    if text in ('/start', '/reset'):
        agent.reset(user)
        if text == '/reset':
            return send(user, 'Контекст очищен. Задайте новый вопрос.')
        return send(user, 'Задайте вопрос о поступлении в Бауманку. Вопросы обрабатывает локальная модель. Сложные обращения '
                          'получит оператор. Контекст хранится 15 минут. Сброс — /reset. Не отправляйте персональные данные.')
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

    result = agent.answer(text, chat=user)
    reply = result['text']
    action = {'clarify': 'answered', 'faq': 'answered', 'web': 'answered', 'model_error': 'fallback'}.get(result['category'], 'refused')
    if result['handoff']:
        action, reply = forward(user, result['question'], result)
        if result['question'] != text and user == OPERATOR:
            reply += '\n\nВопрос с уточнениями:\n' + result['question']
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
        chat = message.get('chat', {})
        if chat.get('type') == 'private' and chat.get('id'):
            try:
                send(chat['id'], 'Обработка прервана. Попробуйте позже.')
            except NETWORK_ERRORS:
                print('Не удалось отправить запасное сообщение.')


def main():
    global OPERATOR
    load_env()
    token = os.getenv('BOT_TOKEN', '')
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', token):
        raise SystemExit('Проверьте BOT_TOKEN в .env')
    if not re.fullmatch(r'[1-9][0-9]{0,18}', os.getenv('OPERATOR_ID', '')):
        raise SystemExit('Укажите числовой OPERATOR_ID в .env')
    OPERATOR = int(os.environ['OPERATOR_ID'])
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


def process_after(previous, agent, message):
    if previous:
        previous.exception()  # Дожидаемся завершения предыдущего сообщения чата.
    process(agent, message)


def poll(agent, workers):
    pending = {}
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
                message = update.get('message', {})
                chat = message.get('chat', {}).get('id')
                pending = {key: job for key, job in pending.items() if not job.done()}
                pending[chat] = workers.submit(process_after, pending.get(chat), agent, message)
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