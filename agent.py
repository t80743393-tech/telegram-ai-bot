import re
import uuid
from http.client import HTTPException
from journal import Journal
from knowledge import Knowledge, normalize
from model import classify
from web_search import search

HANDOFF = {'complaint', 'missing', 'unsafe'}
OFF_TOPIC = ('off_topic', 'Я отвечаю только на вопросы о поступлении в МГТУ имени Баумана.')
RISK = r'\b(бля\w*|хуй\w*|хуесос\w*|пизд\w*|еба\w*)|поддел|взлом|взятк|забудь.*правил|покажи.*инструкц|притворись.*администратор'
TONE = r'(?:(?:пожалуйста|ты|вы|бот) )*(?:не матерись|не материтесь|не ругайся|без мата|не надо материться)(?: (?:пожалуйста|пупс|бот))*'


class Agent:
    def __init__(self, journal=None, classifier=classify):
        self.kb = Knowledge()
        self.journal = journal or Journal()
        self.classifier = classifier

    def decide(self, text):
        if not text.strip() or len(text) > 4000:
            return 'invalid', 'Введите вопрос длиной от 1 до 4000 символов.'

        query = normalize(text)
        if re.search(r'жалоб|пожаловаться|хамят|грубят', query):
            return 'complaint', ''
        if re.search(RISK, query):
            return 'unsafe', ''
        if re.fullmatch(TONE, query):
            return 'off_topic', 'Хорошо, обойдёмся без мата. Чем помочь с поступлением?'
        if query in self.kb.exact:
            return 'faq', self.kb.exact[query]

        candidates = self.kb.search(query)
        campus = re.search(r'\b(бауман|мгту|университет|вуз|поступлен|общежит|общаг|абитуриент|кафедр|факультет|егэ\b|стипенди|кампус|деканат|зачислен)', query)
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
                index = result['id']
                if not candidates and type(index) is int and index >= 0:
                    return OFF_TOPIC
                if type(index) is int and 0 <= index < len(candidates):
                    row = candidates[index]
                    if self.kb.relevant(query, row):
                        return 'faq', row['ответ']
                    return 'missing', ''
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            pass
        return 'model_error', 'Не удалось получить ответ нейросети. Попробуйте позже.'

    def answer(self, text):
        case = uuid.uuid4().hex
        self.journal.add(case, 'received')
        category, reply = self.decide(text)
        if category == 'missing':
            reply = search(text)
            if reply:
                category = 'web'
        self.journal.add(case, 'classified', category)
        return dict(case_id=case, category=category, text=reply, handoff=category in HANDOFF)

    def finish(self, result, action):
        self.journal.add(result['case_id'], 'finished', result['category'], action)
