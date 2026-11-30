# -*- coding: utf-8 -*-
"""
Сравнение двух версий данных программы (data.js).

Запуск:
    python tools/diff_data.py старый.js новый.js [--report _research/diff_report.json]

Сопоставление событий: (дата, время, зал, название) с запасными ключами;
далее полевые различия: время, зал, трек, формат, серия, пометка, описание,
домены, спикеры (добавлены/убраны/изменены роли).
"""
import argparse
import json
from collections import Counter


def load(path):
    raw = open(path, encoding='utf-8').read()
    return json.loads(raw[raw.index('=') + 1:].rstrip().rstrip(';'))


def keys(e):
    return [
        (e['date'], e['start'], e['end'], e['title']),
        (e['date'], e['start'], e['title']),
        (e['date'], e.get('room', ''), e['title']),
        (e['date'], e['title']),
        (e['date'], e['start'], e['end'], e.get('room', '')),
        (e['date'], e['start'], e['end']),
    ]


def match(old, new):
    pairs = []
    old_left = list(old)
    new_left = list(new)
    for ki in range(6):
        idx = {}
        for e in new_left:
            idx.setdefault(keys(e)[ki], []).append(e)
        still = []
        for e in old_left:
            k = keys(e)[ki]
            if idx.get(k):
                pairs.append((e, idx[k].pop(0)))
            else:
                still.append(e)
        old_left = still
        new_left = [e for lst in idx.values() for e in lst]
    return pairs, old_left, new_left


def person_key(p):
    return (p['name'], p['section'])


def diff_event(a, b):
    d = {}
    for f in ('title', 'start', 'end', 'room', 'venue', 'track', 'format', 'series', 'note'):
        if (a.get(f) or '') != (b.get(f) or ''):
            d[f] = {'old': a.get(f) or '', 'new': b.get(f) or ''}
    if (a.get('description') or '') != (b.get('description') or ''):
        da, db = a.get('description') or '', b.get('description') or ''
        i = 0
        while i < min(len(da), len(db)) and da[i] == db[i]:
            i += 1
        d['description'] = {
            'old_len': len(da), 'new_len': len(db),
            'old_excerpt': da[max(0, i - 40):i + 80],
            'new_excerpt': db[max(0, i - 40):i + 80],
        }
    if sorted(a.get('domains') or []) != sorted(b.get('domains') or []):
        d['domains'] = {'old': a.get('domains') or [], 'new': b.get('domains') or []}
    pa = {person_key(p): p for p in a.get('persons') or []}
    pb = {person_key(p): p for p in b.get('persons') or []}
    added = [pb[k] for k in pb if k not in pa]
    removed = [pa[k] for k in pa if k not in pb]
    role_changed = [{'name': k[0], 'section': k[1], 'old': pa[k]['role'], 'new': pb[k]['role']}
                    for k in pa if k in pb and pa[k]['role'] != pb[k]['role']]
    if added or removed or role_changed:
        d['persons'] = {'added': added, 'removed': removed, 'role_changed': role_changed}
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('old')
    ap.add_argument('new')
    ap.add_argument('--report', default='_research/diff_report.json')
    ap.add_argument('--migration', default=None, help='куда записать карту oldId->newId (js)')
    args = ap.parse_args()

    A, B = load(args.old), load(args.new)
    old, new = A['events'], B['events']
    pairs, removed, added = match(old, new)

    # переносы: одинаковые (дата, название) среди removed/added -> изменение времени/зала
    moves = []
    for a in list(removed):
        for b in list(added):
            if a['date'] == b['date'] and a['title'] == b['title']:
                removed.remove(a)
                added.remove(b)
                pairs.append((a, b))
                moves.append((a['id'], b['id']))
                break

    # нечёткое сопоставление остатков: (дата, зал) или похожее название в тот же день
    import difflib
    for a in list(removed):
        best = None
        for b in list(added):
            if a['date'] != b['date']:
                continue
            if a.get('room') and a.get('room') == b.get('room'):
                best = b
                break
            ratio = difflib.SequenceMatcher(None, a['title'], b['title']).ratio()
            if ratio > 0.8 and (best is None or ratio > best[0]):
                best = (ratio, b)
        if best is not None:
            b = best[1] if isinstance(best, tuple) else best
            removed.remove(a)
            added.remove(b)
            pairs.append((a, b))

    changed = []
    for a, b in pairs:
        d = diff_event(a, b)
        if d:
            changed.append({'id_old': a['id'], 'id_new': b['id'], 'date': b['date'],
                            'start': b['start'], 'title': b['title'], 'fields': d})

    report = {
        'meta_old': A['meta'].get('source', {}), 'meta_new': B['meta'].get('source', {}),
        'counts_old': dict(Counter(e['date'] for e in old)),
        'counts_new': dict(Counter(e['date'] for e in new)),
        'total_old': len(old), 'total_new': len(new),
        'persons_old': sum(len(e['persons']) for e in old),
        'persons_new': sum(len(e['persons']) for e in new),
        'added': [{'id': e['id'], 'date': e['date'], 'start': e['start'], 'end': e['end'],
                   'title': e['title'], 'venue': e['venue'], 'track': e['track']} for e in added],
        'removed': [{'id': e['id'], 'date': e['date'], 'start': e['start'], 'end': e['end'],
                     'title': e['title'], 'venue': e['venue']} for e in removed],
        'changed': changed,
    }
    with open(args.report, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    if args.migration:
        migration = {a['id']: b['id'] for a, b in pairs}
        with open(args.migration, 'w', encoding='utf-8') as f:
            f.write('// Карта миграции избранного: id версии 26.11 -> id версии 30.11.\n')
            f.write('// Сгенерировано tools/diff_data.py.\n')
            f.write('window.PROGRAM_MIGRATION = ')
            json.dump(migration, f, ensure_ascii=False, separators=(',', ':'))
            f.write(';\n')
        print('migration entries:', len(migration), '->', args.migration)

    print('old:', len(old), dict(report['counts_old']), '| new:', len(new), dict(report['counts_new']))
    print('persons:', report['persons_old'], '->', report['persons_new'])
    print('added:', len(added), '| removed:', len(removed), '| changed:', len(changed))
    for e in added:
        print('  +', e['date'], e['start'], '-', e['end'], '|', e['title'], '|', e['venue'])
    for e in removed:
        print('  -', e['date'], e['start'], '-', e['end'], '|', e['title'])
    for c in changed:
        print('  ~', c['date'], c['start'], '|', c['title'][:60], '|', ', '.join(c['fields'].keys()))


if __name__ == '__main__':
    main()
