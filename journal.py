import hashlib
from threading import Lock
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

FIRST = '0' * 64
FIELDS = {'case_id', 'activity', 'timestamp', 'category', 'action', 'prev_hash', 'hash'}


def digest(row):
    data = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


class Journal:
    def __init__(self, path='runtime/events.jsonl'):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.last = self.verify()

    def records(self):
        if not self.path.exists():
            return []
        rows = []
        previous = FIRST
        with self.lock, self.path.open('rb') as file:
            for number, line in enumerate(file, 1):
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict) or set(row) != FIELDS:
                        raise ValueError
                    if not all(isinstance(value, str) for value in row.values()):
                        raise ValueError
                    datetime.fromisoformat(row['timestamp'])
                    actual = row.pop('hash')
                    if row['prev_hash'] != previous or digest(row) != actual:
                        raise ValueError
                except ValueError:
                    raise ValueError(f'Журнал повреждён в строке {number}') from None
                row['hash'] = actual
                previous = actual
                rows.append(row)
        return rows

    def verify(self):
        rows = self.records()
        return rows[-1]['hash'] if rows else FIRST

    def add(self, case_id, activity, category='pending', action='pending'):
        with self.lock:
            row = dict(case_id=case_id, activity=activity, category=category, action=action,
                       timestamp=datetime.now(timezone.utc).isoformat(), prev_hash=self.last)
            row['hash'] = digest(row)
            with self.path.open('ab+') as file:
                if file.tell():
                    file.seek(-1, 2)
                    if file.read(1) != b'\n':
                        file.write(b'\n')
                file.write((json.dumps(row, ensure_ascii=False) + '\n').encode())
            self.last = row['hash']

    def report(self):
        cases = [row for row in self.records() if row['activity'] == 'finished']
        summary = {
            'обращений': len(cases),
            'категории': Counter(row['category'] for row in cases),
            'действия': Counter(row['action'] for row in cases)
        }
        return json.dumps(summary, ensure_ascii=False, indent=2)
