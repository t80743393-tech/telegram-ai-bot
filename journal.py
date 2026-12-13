import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock


class Journal:
    def __init__(self, path='runtime/events.jsonl'):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()

    def records(self):
        with self.lock:
            if not self.path.exists():
                return []
            with self.path.open(encoding='utf-8') as file:
                return [json.loads(line) for line in file]

    def add(self, case_id, activity, category='pending', action='pending'):
        with self.lock:
            row = dict(case_id=case_id, activity=activity, category=category, action=action,
                       timestamp=datetime.now(timezone.utc).isoformat())
            with self.path.open('a', encoding='utf-8') as file:
                print(json.dumps(row, ensure_ascii=False), file=file)

    def report(self):
        cases = [row for row in self.records() if row['activity'] == 'finished']
        summary = {
            'обращений': len(cases),
            'категории': Counter(row['category'] for row in cases),
            'действия': Counter(row['action'] for row in cases)
        }
        return json.dumps(summary, ensure_ascii=False, indent=2)
