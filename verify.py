import sys
from pathlib import Path
from journal import Journal

if __name__ == '__main__':
    path = Path(sys.argv[1] if len(sys.argv) > 1 else 'runtime/events.jsonl')
    if not path.is_file() or not path.stat().st_size:
        sys.exit('Журнал отсутствует или пуст.')
    try:
        print('Цепочка корректна. Записей', len(Journal(path).records()))
    except ValueError as error:
        sys.exit(str(error))
