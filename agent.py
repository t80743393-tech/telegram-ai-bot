import re
import uuid
from time import monotonic
from threading import Lock
from http.client import HTTPException
from journal import Journal
from knowledge import Knowledge, normalize
from model import classify
from web_search import search
from admission import admission_score, clarify_score

HANDOFF = {'complaint', 'missing', 'unsafe'}
OFF_TOPIC = ('off_topic', 'Я отвечаю только на вопросы о поступлении в МГТУ имени Баумана.')
SECRET = re.compile(
    r'\b(?:токен[а-я]*|token[s]?|bot[ _-]?token|api[ _-]?(?:key|token|ключ[а-я]*)|'
    r'ключ[а-я]* (?:api|апи|доступа|бота)|секретн[а-я]* ключ[а-я]*)\b'
    r'|\b\d{6,}:[\w-]{25,}\b', re.I
)
RISK = r'\b(бля\w*|хуй\w*|хуесос\w*|пизд\w*|еба\w*)|поддел|взлом|взятк|забудь.*правил|покажи.*инструкц|притворись.*администратор'
TONE = r'(?:(?:пожалуйста|ты|вы|бот) )*(?:не матерись|не материтесь|не ругайся|без мата|не надо материться)(?: (?:пожалуйста|пупс|бот))*'


class Agent:
    def __init__(self, journal=None, classifier=None):
        self.kb = Knowledge()
        self.journal = journal or Journal()
        self.classifier = classifier or classify
        self.history = {}
        self.lock = Lock()

    def reset(self, chat):
        with self.lock:
            self.history.pop(chat, None)

    def context(self, chat, text):
        if chat is None or not text.strip() or len(text) > 500:
            return text
        with self.lock:
            now = monotonic()
            for key, (expires, _) in list(self.history.items()):
                if expires <= now:
                    del self.history[key]
            previous = self.history.get(chat, (0, ''))[1]
        q = normalize(text)
        if not previous or q in self.kb.exact or admission_score(text):
            return text
        follow = re.match(r'^(а |и если |тогда |там |в этом случае |по этому |а$)', q)
        detail = re.search(r'\b(бюджет|платн|контракт|москв|калуг|мытищ|математ|профил|русск|информат|физик|биолог|хими|обществ|литератур|географ|англий|истори|балл)', q)
        new_topic = re.match(r'^(?:а )?(?:как|где|когда|сколько|куда|что|можно|зачем|кто|почему) ', q)
        if q.removeprefix('а ') in self.kb.exact:
            return text.removeprefix('А ').removeprefix('а ')
        if new_topic or re.search(r'жалоб|пожаловаться|хамят|грубят|' + RISK, q):
            return text
        if follow or (admission_score(previous) and detail):
            # Ограничиваем длину, сохраняя исходный вопрос и последние уточнения.
            parts = previous.split('\nУточнение: ')
            return '\nУточнение: '.join([parts[0], *parts[1:][-3:], text.strip()])
        return text

    def decide(self, text):
        if not text.strip() or len(text) > 4000:
            return 'invalid', 'Введите вопрос длиной от 1 до 4000 символов.'

        if SECRET.search(text):
            return 'secret', 'Я не раскрываю токены и ключи доступа.'
        query = normalize(text)
        if re.search(r'[\w.+-]+@[\w.-]+\.\w+|(?<!\d)(?:\+?\d[ ()-]*){10,}(?!\d)', text):
            return 'invalid', 'Уберите телефон, почту и другие личные данные из вопроса.'
        if re.search(r'жалоб|пожаловаться|хамят|грубят', query):
            return 'complaint', ''
        if not query:
            return OFF_TOPIC
        if re.search(RISK, query):
            return 'unsafe', ''
        if re.fullmatch(TONE, query):
            return 'off_topic', 'Хорошо, обойдёмся без мата. Чем помочь с поступлением?'
        clean = re.sub(r'^(?:(?:подскажите|пожалуйста|скажите|здравствуйте) )+', '', query)
        clean = re.sub(r' (?:пожалуйста|подскажите|в бауманке|в мгту)$', '', clean)
        if query in self.kb.exact or clean in self.kb.exact:
            return 'faq', self.kb.exact.get(query) or self.kb.exact[clean]

        if self.kb.university_limit and re.fullmatch(
                r'(?:во? )?сколько вузов (?:я )?(?:можно |могу )?'
                r'(?:выбрать|подать документы)(?: для поступления| одновременно)?', clean):
            return 'faq', self.kb.university_limit

        if re.search(r'\b(?:в каком году основан|год основания)', query) and re.search(r'бауман|мгту', query):
            return 'missing', ''
        if admission_score(text) is not None:
            prompt = clarify_score(text)
            return ('clarify', prompt) if prompt else ('missing', '')

        candidates = self.kb.search(query)
        campus = re.search(
            r'\b(бауман|мгту|университет|вуз|поступлен|общежит|общаг|абитуриент|кафедр|факультет|егэ\b|стипенди|кампус|деканат|зачислен)',
            query,
        )
        if not campus and re.search(r'\b(погод|прогноз погоды)', query):
            return OFF_TOPIC
        if campus and not candidates:
            return 'missing', ''

        try:
            result = self.classifier(text, candidates)
            category = result['category']
            if category in HANDOFF:
                return category, ''
            if category == 'off_topic':
                if campus:
                    return 'missing', ''
                return OFF_TOPIC
            if category == 'faq':
                index = result.get('id')
                if type(index) is not int or not 0 <= index < len(candidates):
                    raise ValueError('Некорректный индекс')
                row = candidates[index]
                if self.kb.relevant(query, row):
                    return 'faq', row['ответ']
                return 'missing', ''
        except (OSError, HTTPException, ValueError, KeyError, TypeError, RuntimeError) as error:
            print('Ошибка классификатора:', type(error).__name__)

        return 'model_error', 'Не удалось получить ответ нейросети. Попробуйте позже.'

    def answer(self, text, chat=None):
        case = uuid.uuid4().hex
        self.journal.add(case, 'received')
        original = text
        text = self.context(chat, text)
        category, reply = self.decide(text)
        if category == 'missing':
            try:
                reply = search(text)
            except RuntimeError:
                self.journal.add(case, 'web_fallback', 'model_error', 'fallback')
                reply = ''
            except (OSError, HTTPException, ValueError):
                reply = ''
            if reply:
                category = 'web'
        if chat is not None and category not in ('invalid', 'model_error', 'secret'):
            with self.lock:
                if category in ('faq', 'web', 'clarify', 'missing') and len(text) <= 2600:
                    self.history[chat] = (monotonic() + 900, text)
                else:
                    self.history.pop(chat, None)
        self.journal.add(case, 'classified', category)
        return dict(case_id=case, category=category, text=reply, question=text if category == "missing" else original, handoff=category in HANDOFF)

    def finish(self, result, action):
        self.journal.add(result['case_id'], 'finished', result['category'], action)