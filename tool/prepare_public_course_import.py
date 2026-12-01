"""Build reviewable SQL for public open-data courses. Does not connect to the database.

python3 tool/prepare_public_course_import.py --data data/public_courses_YYYYMMDD.json \
  --output supabase/import_public_courses_YYYYMMDD.sql

Each source is a full snapshot, so a course from these two sources that is no
longer in the snapshot is marked closed (never deleted, so saved favorites keep
working). Other sources (복지관 원본 표, 50플러스) are never touched.
"""
import argparse
import json
from pathlib import Path
import urllib.parse

SOURCES = {'seoul_yeyak': {'yeyak.seoul.go.kr'}, 'lftm_std': None}  # None: any public https site
COLUMNS = {'facility_name': 'text', 'source': 'text', 'source_id': 'bigint', 'service_group': 'text',
           'title': 'text', 'category': 'text', 'description': 'text', 'schedule': 'text', 'target': 'text',
           'period': 'text', 'how_to_apply': 'text', 'fee': 'text', 'is_free': 'boolean', 'capacity': 'integer',
           'place': 'text', 'note': 'text', 'source_url': 'text', 'source_verified_at': 'timestamptz',
           'source_status': 'text', 'registration_starts_on': 'date', 'registration_ends_on': 'date',
           'program_ends_on': 'date', 'contact_phone': 'text', 'preparations': 'text',
           'location_is_offsite': 'boolean', 'lat': 'double precision', 'lng': 'double precision',
           'district': 'text', 'senior_focused': 'boolean'}


def check(rows):
    if len({(r['source'], r['source_id']) for r in rows}) != len(rows):
        raise ValueError('Duplicate source keys')
    for r in rows:
        if r['source'] not in SOURCES:
            raise ValueError(f"Unreviewed source {r['source']}")
        if not (0 < int(r['source_id']) < 2 ** 53):
            raise ValueError('source_id out of bigint range')
        if not str(r.get('title') or '').strip() or not str(r.get('facility_name') or '').strip():
            raise ValueError('Missing title or facility name')
        url = r.get('source_url')
        if url:
            parts = urllib.parse.urlsplit(url)
            hosts = SOURCES[r['source']]
            if parts.scheme != 'https' or '@' in parts.netloc or (hosts and parts.hostname not in hosts):
                raise ValueError(f'Unsafe source URL {url}')
        if set(r) - set(COLUMNS):
            raise ValueError(f'Unknown fields {set(r) - set(COLUMNS)}')


def build(data):
    rows = data['programs']
    check(rows)
    body = json.dumps(rows, ensure_ascii=False, separators=(',', ':'))
    if '$publiccourse$' in body:
        raise ValueError('Unsafe SQL delimiter')
    root = Path(__file__).resolve().parents[1]
    sql = (root / 'supabase/public_course_catalog.sql').read_text()
    sql += '\n-- 공공데이터 강좌 사실 정보만 넣는다. 신청·보상·기관 권한은 만들지 않는다.\nbegin;\n'
    sql += 'insert into public.welfare_programs (' + ', '.join(COLUMNS) + ')\nselect ' + ', '.join(COLUMNS)
    sql += ' from jsonb_to_recordset($publiccourse$' + body + '$publiccourse$::jsonb)\nas imported('
    sql += ', '.join(k + ' ' + v for k, v in COLUMNS.items()) + ')\n'
    sql += "where program_ends_on >= (now() at time zone 'Asia/Seoul')::date\n"
    sql += 'on conflict (source, source_id) do update set\n'
    sql += ',\n'.join(k + '=excluded.' + k for k in COLUMNS if k not in ['source', 'source_id']) + ',\nupdated_at=now();\n'
    keys = json.dumps([[r['source'], str(r['source_id'])] for r in rows], separators=(',', ':'))
    sql += ("update public.welfare_programs w set source_status='closed', updated_at=now()\n"
            "where w.source in ('seoul_yeyak','lftm_std') and coalesce(w.source_status,'') <> 'closed'\n"
            "and not exists (select 1 from jsonb_array_elements($coursekeys$" + keys + "$coursekeys$::jsonb) k\n"
            " where k->>0 = w.source and (k->>1)::bigint = w.source_id);\ncommit;\n")
    sql += ("select source, count(*) filter (where coalesce(source_status,'open') <> 'closed') as open_programs,\n"
            " count(*) filter (where senior_focused) as senior_focused, count(*) as total\n"
            "from public.welfare_programs group by source order by source;\n")
    return sql


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--data', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    Path(a.output).write_text(build(json.loads(Path(a.data).read_text())))
    print('Import SQL prepared. No server changes were made.')
