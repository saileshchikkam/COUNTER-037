"""Generate private synthetic Windows references and verify Android-rendered pages."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import re
from uuid import uuid4

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtPdf import QPdfDocument

from counter.renderer import Document, write_pdf
from counter.fonts import load_fonts
from counter.domain import TEMPLATE, amount_words, final_values, money, new_draft
from counter.web import wire_result
from mobile.phase00.key_link import PROFILE


def product(description, rate=18, price='118', quantity='1'):
    return dict(description=description, hsn='9506', quantity=quantity, unit='Nos',
                list_price='125', price=price, rate=rate)


def prepare(output):
    assets = output / 'fixtures'
    assets.mkdir(parents=True, exist_ok=True)
    descriptions = (
        'Synthetic competition racket with a reinforced handle and extended grip for training sessions',
        'Synthetic portable training net with reinforced corners and adjustable poles for outdoor practice',
    )
    cases = [
        ('one-gst5', '37', [product('Synthetic ball', 5, '105')], ''),
        ('one-gst18', '37', [product('Synthetic racket')], ''),
        ('mixed-cgst-sgst', '37', [product('Synthetic racket'), product('Synthetic cone', 5, '105', '2.375')], ''),
        ('igst-long', '36', [product(descriptions[0]), product(descriptions[1], 5, '105')],
         'Building 10, Example Synthetic Training Estate\nSecond floor, Example Sports Avenue, Telangana'),
        ('large-amount', '37', [product('Synthetic wholesale shipment', 18, '980001.25', '9.875')], ''),
        ('multipage', '37', [product(f'{i+1:02} {descriptions[i % 2]}', (5, 18)[i % 2], '125') for i in range(27)], ''),
    ]
    fixtures = []
    for name, supply, items, address in cases:
        profile = {**PROFILE, 'phone': '0000000000', 'bank': 'Example Bank\nSynthetic account - training only',
                   'terms': 'Synthetic invoice fixture\nKeep this record for comparison'}
        draft = new_draft(supply)
        draft.update(id=str(uuid4()), date='2026-12-13',
                     party={'name': 'Example Buyer', 'address': address or '1 Example Street'}, items=items)
        draft, profile, result = final_values(draft, profile)
        receipt = dict(id=draft['id'], date=draft['date'], number='008', synthetic=True, templateVersion=TEMPLATE, draft=draft,
                       profile=profile, result=wire_result(result), words=amount_words(result['totals']['gross']))
        fixtures.append(dict(name=name, receipt=receipt, gross=money(result['totals']['gross'])))
    (assets / 'phase02b-fixtures.json').write_text(json.dumps(fixtures, ensure_ascii=False), encoding='utf-8')


def references(output, fixtures):
    folder = output / 'windows'
    folder.mkdir(parents=True, exist_ok=True)
    for fixture in fixtures:
        receipt = fixture['receipt']
        draft, profile, result = final_values(receipt['draft'], receipt['profile'])
        document = Document.from_data({**draft, 'profile': profile, 'result': result,
                                       'number': receipt['number'], 'template_version': TEMPLATE}, testing=True)
        write_pdf(folder / (fixture['name'] + '.pdf'), document)


def tokens(text):
    return Counter(re.findall(r"[\w₹.]+", text.casefold()))


def proof(directory, rows):
    comparisons = directory / 'comparisons'
    comparisons.mkdir(exist_ok=True)
    for fixture in rows:
        name = fixture['name']
        windows, android = QPdfDocument(), QPdfDocument()
        for reader, system in ((windows, 'windows'), (android, 'android')):
            assert reader.load(str(directory / system / f'{name}.pdf')) == QPdfDocument.Error.None_, name
        assert android.pageCount() == windows.pageCount() and android.pageCount() > 0, name
        for page in range(windows.pageCount()):
            sizes = [reader.pagePointSize(page) for reader in (windows, android)]
            assert all(abs(s.width() - 595.28) < 1 and abs(s.height() - 841.89) < 1 for s in sizes), (name, sizes)
            images = [reader.render(page, QSize(1190, 1684)) for reader in (windows, android)]
            sheet = QImage(2400, 1684, QImage.Format.Format_RGB32)
            sheet.fill(QColor('#e4e4e4'))
            painter = QPainter(sheet)
            painter.drawImage(0, 0, images[0])
            painter.drawImage(1210, 0, images[1])
            painter.end()
            assert sheet.save(str(comparisons / f'{name}-{page + 1}.png'))
            for image in images:
                for x, y in ((28.4, 315), (567, 315), (450, 28.7), (450, 212.7), (450, 241.7), (450, 793.7)):
                    assert min(image.pixelColor(round(x * 2) + dx, round(y * 2) + dy).lightness()
                               for dx in range(-2, 3) for dy in range(-2, 3)) < 160, (name, page, x, y)
            expected, actual = [reader.getAllText(page).text() for reader in (windows, android)]
            expected_words, actual_words = tokens(expected), tokens(actual)
            assert expected_words and actual_words, (name, 'PDF text extraction failed')
            coverage = sum((expected_words & actual_words).values()) / sum(expected_words.values())
            assert coverage >= 0.97, (name, page, coverage, expected_words - actual_words, actual_words - expected_words)
            if page == windows.pageCount() - 1:
                flat = ' '.join(actual.split())
                assert fixture['gross'] in flat and fixture['receipt']['words'] in flat, (name, fixture['gross'])
                assert 'TEST DOCUMENT' in flat and 'Authorised Signatory' in flat, name
            print(f'PASS {name}, page {page + 1}: A4, grid geometry, text coverage {coverage:.1%}')
        windows.close()
        android.close()


if __name__ == '__main__':
    cli = ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('prepare', 'reference', 'compare'))
    cli.add_argument('directory', type=Path)
    args = cli.parse_args()
    app = QGuiApplication([])
    load_fonts(app)
    if args.stage == 'prepare':
        prepare(args.directory)
    fixtures = json.loads((args.directory / 'fixtures' / 'phase02b-fixtures.json').read_text(encoding='utf-8'))
    if args.stage == 'compare':
        proof(args.directory, fixtures)
    else:
        references(args.directory, fixtures)
