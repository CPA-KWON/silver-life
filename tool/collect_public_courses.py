"""Collect Seoul courses that adults/older adults can join from two open-data APIs.

python3 tool/collect_public_courses.py --output data/public_courses_YYYYMMDD.json

Sources (both allow reuse with attribution):
- 서울 열린데이터광장 '교육 공공서비스예약 정보' (ListPublicReservationEducation, 공공누리 1유형)
- 공공데이터포털 '전국평생학습강좌표준데이터' (tn_pubr_public_lftm_lrn_lctre_api, 저작자표시)

API keys are read from the environment (SEOUL_API_KEY, DATA_GO_KR_KEY) or from
~/.config/silverlife/{seoul_api_key,datagokr_api_key}. Keys are never written to
the output, the repository or the app.

Only public course facts are kept. Instructor names, images and applicant data
are never copied. Children/youth/family-only courses, online-only courses and
courses that already ended are excluded.
"""
import argparse
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))
UA = {'User-Agent': 'SilverLifePublicCatalog/1.0 (open data; no login)'}

ADULT = re.compile(r'성인|누구나|제한\s*없음|지역\s*주민|구민|시민|일반|어르신|노인|시니어|실버|장년|중장년|신중년|노년|50세|60세|65세|50\+')
YOUNG_ONLY = re.compile(r'초등|유아|어린이|아동|청소년|중학생|고등학생|청년|학부모|가족|영유아|대학생|임산부')
SENIOR = re.compile(r'어르신|노인|시니어|실버|장년|중장년|신중년|노년|50세|60세|65세|50\+')


def key(name, env):
    if os.environ.get(env):
        return os.environ[env].strip()
    path = Path.home() / '.config/silverlife' / name
    if not path.exists():
        raise SystemExit(f'{env} 키가 없어요. 환경변수나 {path} 에 넣어 주세요.')
    return path.read_text().strip()


def get_json(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception:  # retry transient network errors only a few times
            if attempt == 2:
                raise
            time.sleep(2 + attempt * 3)


def stable_id(*parts):
    """Deterministic positive id below 2^53, so it survives JSON in JS/Dart too."""
    digest = hashlib.sha1('|'.join(parts).encode('utf-8')).hexdigest()
    return int(digest[:13], 16) or 1


def plain(value, limit=None):
    text = html.unescape(re.sub(r'<[^>]*>', ' ', html.unescape(str(value or ''))))
    text = re.sub(r'\s+', ' ', text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + '…'
    return text or None


def day(value):
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', str(value or ''))
    return f'{m[1]}-{m[2]}-{m[3]}' if m else None


def https(value):
    url = str(value or '').strip()
    if url.startswith('http://'):
        url = 'https://' + url[len('http://'):]
    parts = urllib.parse.urlsplit(url)
    return url if parts.scheme == 'https' and parts.netloc and '@' not in parts.netloc else None


def coordinate(value, low, high):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def adult_target(target, title=''):
    text = f'{target} {title}'
    if SENIOR.search(text):
        return True
    if YOUNG_ONLY.search(target) and not ADULT.search(target):
        return False
    return bool(ADULT.search(target)) or not target.strip()


def seoul_yeyak(api_key, today):
    rows, start = [], 1
    while True:
        data = get_json(f'http://openapi.seoul.go.kr:8088/{api_key}/json/ListPublicReservationEducation/{start}/{start + 999}/')
        body = data.get('ListPublicReservationEducation') or {}
        if body.get('RESULT', {}).get('CODE') not in (None, 'INFO-000'):
            raise SystemExit(f"서울 API 오류: {body['RESULT']}")
        page = body.get('row') or []
        rows += page
        if len(page) < 1000:
            break
        start += 1000
    kept, excluded = [], []
    for r in rows:
        title, target = plain(r.get('SVCNM')) or '', plain(r.get('USETGTINFO')) or ''
        ends = day(r.get('SVCOPNENDDT'))
        reason = None
        if r.get('SVCSTATNM') not in ('접수중', '안내중'):
            reason = 'not_open'
        elif r.get('MINCLASSNM') == '청년정보' or not adult_target(target, title):
            reason = 'not_for_adults'
        elif ends and ends < today:
            reason = 'ended'
        if reason:
            excluded.append({'source_key': r.get('SVCID'), 'reason': reason})
            continue
        place = plain(r.get('PLACENM')) or ''
        fee = plain(r.get('PAYATNM'))
        times = ' ~ '.join(t for t in [plain(r.get('V_MIN')), plain(r.get('V_MAX'))] if t)
        kept.append({
            'facility_name': place.split('>')[0].strip() or plain(r.get('AREANM')) or '서울시',
            'source': 'seoul_yeyak',
            'source_id': stable_id('seoul_yeyak', str(r.get('SVCID'))),
            'service_group': f"서울시 공공서비스예약 · {plain(r.get('AREANM')) or '서울'}",
            'title': title,
            'category': plain(r.get('MINCLASSNM')),
            'description': plain(r.get('DTLCONT'), 300),
            'schedule': ' '.join(x for x in [
                f"{day(r.get('SVCOPNBGNDT')) or ''} ~ {ends or ''}".strip(' ~'),
                times] if x) or None,
            'target': target or None,
            'period': f"{day(r.get('SVCOPNBGNDT')) or ''} ~ {ends or ''}".strip(' ~') or None,
            'how_to_apply': '서울시 공공서비스예약 누리집에서 신청',
            'fee': fee,
            'is_free': fee == '무료' if fee else None,
            'capacity': None,
            'place': place.replace('>', ' · ') or None,
            'note': '출처: 서울 열린데이터광장 교육 공공서비스예약 정보',
            'source_url': https(r.get('SVCURL')),
            'source_verified_at': dt.datetime.now(KST).isoformat(timespec='seconds'),
            'source_status': 'open',
            'registration_starts_on': day(r.get('RCPTBGNDT')),
            'registration_ends_on': day(r.get('RCPTENDDT')),
            'program_ends_on': ends,
            'contact_phone': plain(r.get('TELNO')),
            'preparations': None,
            'location_is_offsite': False,
            'lat': coordinate(r.get('Y'), 33, 39),
            'lng': coordinate(r.get('X'), 124, 132),
            'district': plain(r.get('AREANM')),
            'senior_focused': bool(SENIOR.search(f'{target} {title}')),
        })
    return kept, excluded, len(rows)


def lifelong_courses(api_key, today):
    rows, page = [], 1
    while True:
        query = urllib.parse.urlencode(dict(serviceKey=api_key, pageNo=page, numOfRows=1000, type='json'))
        data = get_json('https://api.data.go.kr/openapi/tn_pubr_public_lftm_lrn_lctre_api?' + query)
        if data.get('header', {}).get('resultCode') != '00':
            raise SystemExit(f"공공데이터포털 API 오류: {data.get('header')}")
        items = data['body']['items']
        items = items.get('item', []) if isinstance(items, dict) else (items or [])
        rows += items
        if len(items) < 1000:
            break
        page += 1
    kept, excluded, seen = [], [], set()
    for r in rows:
        address = plain(r.get('edcRdnmadr')) or ''
        institution = plain(r.get('operInstitutionNm')) or plain(r.get('insttNm')) or ''
        if not (address.startswith('서울') or (plain(r.get('insttNm')) or '').startswith('서울')):
            continue
        title, target = plain(r.get('lctreNm')) or '', plain(r.get('edcTrgetType')) or ''
        ends = day(r.get('edcEndDay'))
        source_key = '|'.join(str(r.get(k) or '') for k in ['insttCode', 'lctreNm', 'edcStartDay', 'edcPlace', 'operDay', 'edcStartTime'])
        reason = None
        if not ends or ends < today:
            reason = 'ended'
        elif (r.get('edcMthType') or '').strip() == '온라인':
            reason = 'online_only'
        elif not adult_target(target, title):
            reason = 'not_for_adults'
        elif source_key in seen:
            reason = 'duplicate'
        if reason:
            excluded.append({'source_key': source_key, 'reason': reason})
            continue
        seen.add(source_key)
        cost = str(r.get('lctreCost') or '').strip()
        fee = '무료' if cost in ('0', '0원', '무료') else (f'{int(cost):,}원' if cost.isdigit() else plain(cost))
        times = '~'.join(t for t in [plain(r.get('edcStartTime')), plain(r.get('edcColseTime'))] if t)
        operday = plain(r.get('operDay'))
        try:
            capacity = int(str(r.get('psncpa') or '').strip())
        except ValueError:
            capacity = None
        district = (re.search(r'서울특별시\s+(\S+구)', address) or re.search(r'서울특별시\s+(\S+구)', plain(r.get('insttNm')) or '') or [None, None])[1]
        kept.append({
            'facility_name': institution or plain(r.get('edcPlace')) or '서울 평생학습 기관',
            'source': 'lftm_std',
            'source_id': stable_id('lftm_std', source_key),
            'service_group': f"평생학습 강좌 · {district or '서울'}",
            'title': title,
            'category': None,
            'description': plain(r.get('lctreCo'), 300),
            'schedule': ' '.join(x for x in [f'매주 {operday}' if operday else None, times] if x)
                        or f"{day(r.get('edcStartDay')) or ''} ~ {ends} (요일·시간은 기관에 확인)".strip(' ~'),
            'target': target or None,
            'period': f"{day(r.get('edcStartDay')) or ''} ~ {ends}".strip(' ~'),
            'how_to_apply': ' · '.join(x for x in [plain(r.get('rceptMthType')), plain(r.get('slctnMthType'))] if x) or None,
            'fee': fee or None,
            'is_free': (fee == '무료') if fee else None,
            'capacity': capacity if capacity and capacity > 0 else None,
            'place': ' · '.join(x for x in [plain(r.get('edcPlace')), address] if x) or None,
            'note': '출처: 공공데이터포털 전국평생학습강좌표준데이터',
            'source_url': https(r.get('homepageUrl')),
            'source_verified_at': dt.datetime.now(KST).isoformat(timespec='seconds'),
            'source_status': 'open',
            'registration_starts_on': day(r.get('rceptStartDate')),
            'registration_ends_on': day(r.get('rceptEndDate')),
            'program_ends_on': ends,
            'contact_phone': plain(r.get('operPhoneNumber')),
            'preparations': None,
            'location_is_offsite': False,
            'lat': None,
            'lng': None,
            'district': district,
            'senior_focused': bool(SENIOR.search(f'{target} {title}')),
        })
    return kept, excluded, len(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', required=True)
    p.add_argument('--today', help='YYYY-MM-DD (기본: 오늘, 한국 시간)')
    a = p.parse_args()
    today = a.today or dt.datetime.now(KST).date().isoformat()
    yeyak, yeyak_excluded, yeyak_total = seoul_yeyak(key('seoul_api_key', 'SEOUL_API_KEY'), today)
    lftm, lftm_excluded, lftm_total = lifelong_courses(key('datagokr_api_key', 'DATA_GO_KR_KEY'), today)
    programs = yeyak + lftm
    if len({(r['source'], r['source_id']) for r in programs}) != len(programs):
        raise SystemExit('같은 강좌 키가 두 번 나왔어요. 수집을 멈춥니다.')
    summary = {
        'collected_on': today,
        'seoul_yeyak': {'fetched': yeyak_total, 'kept': len(yeyak)},
        'lftm_std': {'fetched_nationwide': lftm_total, 'kept_seoul': len(lftm)},
        'senior_focused': sum(r['senior_focused'] for r in programs),
        'with_coordinates': sum(r['lat'] is not None for r in programs),
    }
    out = {'summary': summary, 'programs': programs, 'excluded': yeyak_excluded + lftm_excluded}
    Path(a.output).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
