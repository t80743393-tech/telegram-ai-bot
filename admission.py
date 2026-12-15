"""Подбор по сохранённой таблице Москвы. Данные и правила относятся к 2026 году."""
import json
import re
from pathlib import Path

TABLE = json.loads((Path(__file__).parent / 'data/admission.json').read_text(encoding='utf8'))
SOURCES = ('\n\nПроходные баллы — https://bmstu.ru/bachelor/previous_points'
           '\nЭкзамены — https://api.www.bmstu.ru/file/123748/download')
SUBJECTS = {
    'русский': 'русск', 'математика': 'математ|профил|матан',
    'физика': 'физик', 'информатика': 'информат|инфа',
    'биология': 'биолог', 'химия': 'хими', 'обществознание': 'обществ',
    'история': 'истори', 'английский': 'англий', 'литература': 'литератур',
    'география': 'географ',
}


def subjects(text):
    return {name for name, stem in SUBJECTS.items() if re.search(r'\b(' + stem + ')', text)}


def admission_score(text):
    q = text.lower()
    if not re.search(r'поступ|прой(?:ти|ду)|направлен|специальност', q):
        return None
    each = re.search(r'\bпо\s+(\d{1,3})\s*балл', q)
    # Исключаем оценки за отдельные предметы из поиска общей суммы.
    summary = re.sub(r'\bпо\s+\d+\s*балл', '', q)
    summary = re.sub(r'\b(?:' + '|'.join(SUBJECTS.values()) + r')\w*[\s:—=-]+\d{1,3}\s*балл', '', summary)
    totals = re.findall(r'\b(\d{2,3})\s*балл', summary)
    if totals:
        return int(totals[0])
    if each:
        return int(each[1]) * 3
    return None


def clarify_score(text):
    q = text.lower()
    total = admission_score(q)
    if total is not None and total > 310:
        return 'Проверьте сумму за три экзамена и дополнительные баллы. Для нового расчёта отправьте /reset.'
    missing = []
    if len(subjects(q)) < 3:
        missing.append('предметы ЕГЭ (все три, включая русский)')
    if not re.search(r'\b(?:бюджет|платн|контракт)', q):
        missing.append('форму оплаты (бюджет или платное)')
    if not re.search(r'\b(?:москв|мытищ|калуг|любой кампус)', q):
        missing.append('кампус (Москва, Мытищи или Калуга)')
    if missing:
        return f'Сумма баллов — {total}. Уточните, пожалуйста, ' + ', '.join(missing) + '.'
    return ''


def recommend(text):
    q = text.lower()
    total = admission_score(q)
    if total is None:
        return ''
    prompt = clarify_score(text)
    if prompt:
        return prompt
    city = re.findall(r'\b(?:москв|мытищ|калуг|любой кампус)', q)[-1]
    if city != 'москв' or re.search(r'\b(?:202[0-5]|целев|квот|бви)', q):
        return ''  # Другой кампус, год или конкурс — вопрос оператору.
    exams = subjects(q)
    if len(exams) > 3 or re.search(r'базов\w* математ|математ\w* базов', q):
        return 'Укажите три ЕГЭ для сравнения. Для математики нужен профильный уровень. Начните заново с /reset.'
    each = re.findall(r'\bпо\s+(\d{1,3})\s*балл', q)
    marks = {}
    for subject in exams:
        match = re.search(r'\b(?:' + SUBJECTS[subject] + r')\w*[\s:—=-]+(\d{1,3})\b', q)
        if match:
            marks[subject] = int(match[1])
    if marks and max(marks.values()) > 100:
        return 'Проверьте баллы. За один ЕГЭ можно указать до 100 баллов. Для нового расчёта отправьте /reset.'
    if marks and min(marks.values()) < 46:
        return 'Один из результатов ниже минимума 46 для Москвы в 2026 году.' + SOURCES
    if len(marks) == 3 and not 0 <= total - sum(marks.values()) <= 10:
        return 'Сумма не совпадает с результатами. Проверьте баллы и достижения, затем отправьте /reset.'
    if each:
        score = int(each[-1])
        bonus = total - score * 3
        if score > 100 or not 0 <= bonus <= 10 or (bonus and not re.search(r'достижени|медал|гто', q)):
            return f'Проверьте результаты. Три экзамена по {score} дают {score * 3}. Уточните сумму и баллы за достижения через /reset.'
        if score < 46:
            return 'Результат ниже минимума 46 по каждому из указанных ЕГЭ для Москвы в 2026 году.' + SOURCES
    budget = re.findall(r'\b(?:бюджет|платн|контракт)', q)[-1] == 'бюджет'
    mode = 'бюджет, основной конкурс' if budget else 'платное обучение'
    header = f'Москва, {mode}. Сумма — {total}'
    if each:
        header += f' (3 × {score}' + (f' + {bonus}' if bonus else '') + ')'
    header += '.\nЕГЭ — ' + ', '.join(sorted(exams)) + '.'
    if 'математика' in exams:
        header += ' Считаю математику профильной.'
    matches, unknown = [], []
    for code, row in TABLE.items():
        if not all(exams.intersection(group.split('/')) for group in row['subjects']):
            continue
        for dept, free, paid in row['scores']:
            limit = free if budget else paid
            label = f"{code} {row['name']} ({dept})"
            if limit.isdecimal():
                matches.append((int(limit), label))
            else:
                unknown.append(label + ' — ' + {'*': 'не было мест в основном конкурсе',
                               '-': 'проходной не сформировался', 'нет': 'нет мест'}[limit])
    eligible = sorted((m for m in matches if m[0] <= total), reverse=True)
    lines = [header]
    if eligible:
        lines.append('В 2026 году сумма достигала проходного балла. Варианты по кафедрам:')
        lines.extend(f'• {name} — {limit}' for limit, name in eligible[:6])
        if len(eligible) > 6:
            lines.append(f'Показано 6 из {len(eligible)}.')
    elif matches:
        limit, name = min(matches)
        lines.append(f'По предметам подходит {name}. В 2026 году проходной балл был {limit}. '
                     f'Ваша сумма ниже на {limit - total}.')
    elif not unknown:
        lines.append('В московской таблице 2026 года не нашёл направления с таким набором ЕГЭ.')
    if unknown and not eligible:
        lines.extend(unknown[:3])
    lines.append('Это ориентир за 2026 год. В следующем конкурсе баллы могут измениться.')
    if not each and len(marks) < 3:
        lines.append('Проверьте минимум по каждому ЕГЭ отдельно.')
    return '\n\n'.join(lines) + SOURCES
