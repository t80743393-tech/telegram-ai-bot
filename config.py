import os
from pathlib import Path


def load_env(path=Path(__file__).with_name('.env')):
    if not path.exists():
        return
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        value = value.strip().strip('"\'')
        if not separator or key not in ('BOT_TOKEN', 'OPERATOR_ID', 'NEURALGATE_API_KEY', 'NEURALGATE_MODEL', 'HACKCLUB_API_KEY') or (not value and key == 'BOT_TOKEN'):
            raise ValueError(f'Некорректная строка {number} в .env')
        os.environ.setdefault(key, value)
