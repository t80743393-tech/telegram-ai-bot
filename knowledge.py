import csv
import re
from collections import Counter
from pathlib import Path


def normalize(text):
    return ' '.join(re.findall(r'\w+', text.lower().replace('ё', 'е')))


COMMON = set('''сколько как какая какие какой какого когда куда где что чем кто чего зачем почему
можно нужно надо есть будет можно мне меня мой мои вам нас это если или для при уже
хочу могу узнать про подскажите скажите пожалуйста здравствуйте привет вопрос чтобы
только одновременно одном все еще такой доступно тебе какие этот сколько'''.split())


def keywords(text):
    words = set()
    for word in normalize(text).split():
        if word in COMMON or word.startswith(('бауман', 'мгту', 'университет')):
            continue
        if word.startswith(('общаг', 'общежит')):
            word = 'общежитие'
        if word.startswith('маткап'):
            words.update(('матер', 'капит'))
            continue
        if word.startswith('учеб'):
            word = 'обучение'
        if word.startswith(('цен', 'стоим', 'стоит')):
            word = 'стоимость'
        if len(word) >= 3 or any(c.isdigit() for c in word):
            words.add(word if any(c.isdigit() for c in word) else word[:5])
    return words


class Knowledge:
    def __init__(self):
        path = Path(__file__).parent / 'data/baumanka_faq.csv'
        with path.open(encoding='utf-8-sig', newline='') as file:
            self.rows = list(csv.DictReader(file))
        self.exact = {normalize(row['вопрос']): row['ответ'] for row in self.rows}
        if len(self.exact) != len(self.rows) or any(
                not q or not a.strip() for q, a in self.exact.items()):
            raise ValueError('Пустой ответ или пустой/повторный вопрос в CSV')
        self.index = [keywords(row['вопрос']) for row in self.rows]
        self.frequency = Counter(word for words in self.index for word in words)

        self.university_limit = None
        for row in self.rows:
            if row['вопрос'].startswith('Сколько вузов и сколько направлений'):
                self.university_limit = row['ответ']
            if row['тема'] == 'Общежитие' and row['вопрос'].startswith('Сколько стоит проживание'):
                for phrase in ('общага', 'общежитие', 'проживание в общежитии',
                               'проживание в общаге', 'жить в общаге', 'жить в общежитии'):
                    self.exact['сколько стоит ' + phrase] = row['ответ']

    def search(self, query):
        words = keywords(query)
        matches = []
        special = re.search(r'\bбви\b|без (?:вступительных )?(?:экзамен|испытан)|олимпиад', query)
        for row, terms in zip(self.rows, self.index):
            if not special and 'без экзаменов' in row['вопрос'].lower():
                continue
            common = words & terms
            if not common:
                continue
            # Редкие слова важнее частых. Совпадения общей темы недостаточно.
            score = sum(1 / self.frequency[w] for w in common)
            matches.append((score, row))
        matches.sort(key=lambda pair: pair[0], reverse=True)
        return [dict(id=i, **row) for i, (_, row) in enumerate(matches[:6])]

    def relevant(self, query, row):
        words = keywords(query)
        answer = re.sub(r'https?://\S+', '', row['ответ'])
        evidence = keywords(row['вопрос'] + ' ' + answer)
        return len(words & evidence) > len(words) / 2
