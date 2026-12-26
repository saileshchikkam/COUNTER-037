"""Generate Kotlin parity inputs using the same 505 cases as the earlier pilot."""
import json
from pathlib import Path
import sys

from counter.domain import amount_words, calculate
from counter.web import wire_result
from mobile.phase00.verify import HERE, line


def cases():
    for fixture in json.loads((HERE / 'fixtures.json').read_text(encoding='utf-8')):
        yield fixture['interstate'], [line(*values) for values in fixture['items']]
    for index in range(500):
        yield bool(index % 2), [line(f'{i+1}.{index % 997:03}', f'{index % 127}.{(i * 19) % 9999:04}',
                                     (5, 18)[(i + index) % 2]) for i in range(1 + index % 7)]


if __name__ == '__main__':
    result = []
    for interstate, items in cases():
        calculated = calculate(items, interstate)
        draft = dict(id='b7bc33d5-d651-45d3-aeaf-09faa4357a05', date='2027-04-01',
                     supply='36' if interstate else '37',
                     party={'name': 'Example customer', 'address': '1 Example Street'}, items=items)
        result.append(dict(draft=draft, result=wire_result(calculated),
                           words=amount_words(calculated['totals']['gross']), zero=not calculated['totals']['gross']))
    Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
