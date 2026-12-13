import csv
from collections import defaultdict
from datetime import datetime
from journal import Journal

if __name__ == '__main__':
    rows = Journal().records()
    with open('runtime/events.csv', 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys() if rows else ['case_id','activity','timestamp','category','action'])
        writer.writeheader()
        writer.writerows(rows)
    cases, timings = defaultdict(list), defaultdict(list)
    for row in rows:
        cases[row['case_id']].append(row)
    for events in cases.values():
        for first, second in zip(events, events[1:]):
            timings[first['activity'] + ' -> ' + second['activity']].append((datetime.fromisoformat(second['timestamp']) - datetime.fromisoformat(first['timestamp'])).total_seconds())
    for transition, values in sorted(timings.items(), key=lambda item: sum(item[1])/len(item[1]), reverse=True):
        print(transition, 'среднее, сек:', round(sum(values)/len(values), 4), 'наблюдений:', len(values))
