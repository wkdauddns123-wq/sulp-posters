# 디스코드 채널의 새 글을 읽어 posters/ 와 posters.json 을 고친다 (그 뒤에 build.py 가 완성 그림을 만든다)
#
# 글 규칙:   7  또는  7번 이름   + 그림  → 7 번을 바꿈 (이름을 안 적으면 옛 이름 그대로)
#            번호 없이 그림 (글은 이름이 됨) → 빈 번호에 새로 넣음
#            7 끔  /  7 켬                → 내림 / 다시 걸음
#
# 환경 변수: DISCORD_BOT_TOKEN · DISCORD_CHANNEL_ID · DISCORD_ALLOWED_USER_IDS (바꿀 수 있는 사람 번호, 쉼표로. '모두' = 그 채널에 쓸 수 있는 사람 모두)
#   한 일은 그 글에 답으로 알린다 (_answers.json 에 적어 두면 저장소에 올라간 뒤 answer.py 가 단다).
#   토큰이나 채널이 없으면 '아직 안 켬', 사람 목록이 비면 아무것도 안 한다.
# 기록 (깃허브 액션 로그) 은 누구나 볼 수 있으므로 글 내용 · 이름 · 토큰 · 사람 번호 · 그림 주소는 찍지 않는다.
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from common import (BadImage, EXT_OF, FIRST, LAST, MAX_BYTES, MAX_SIDE, POSTERS, ROOT, STATE, WANTED, add_poster, clean, files_of,
                    load_posters, ok_number, open_checked, read, save_posters, warn, write)

API = 'https://discord.com/api/v10'
IMAGE_HOSTS = {'cdn.discordapp.com', 'media.discordapp.net'}
SEEN = os.path.join(STATE, 'discord.json')
ANSWERS = os.path.join(ROOT, '_answers.json')              # 저장소에는 안 올림
NUMBER_RE = re.compile(r'^(\d{1,2})(?:\s*번)?(?:\s+(.*))?$')      # '3월 …' '7번가 …' '2027 …' 은 번호로 보지 않는다


class TryLater(Exception):
    """잠깐의 문제 — 이 글부터 다음 번에 다시 읽는다"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                                          # 토큰이나 요청이 다른 곳으로 넘어가지 않게


OPENER = urllib.request.build_opener(NoRedirect)


def fetch(url, headers, limit):
    req = urllib.request.Request(url, headers={'User-Agent': 'DiscordBot (https://github.com, 1.0)', **headers})
    with OPENER.open(req, timeout=30) as r:
        return r.read(limit + 1)


def new_messages(token, channel, after):
    """마지막으로 읽은 글 다음부터 오래된 차례로 (한 번에 1000 개까지)"""
    out = []
    for _ in range(10):
        q = urllib.parse.urlencode({'after': after, 'limit': 100})
        page = json.loads(fetch('%s/channels/%s/messages?%s' % (API, channel, q), {'Authorization': 'Bot ' + token}, 50 * 1024 * 1024))
        page.sort(key=lambda m: int(m['id']))
        out += page
        if len(page) < 100:
            break
        after = page[-1]['id']
    return out


def parse(text):
    """첫 줄 → (번호 또는 None, 나머지 글)"""
    line = (text.strip().splitlines() or [''])[0].strip()
    m = NUMBER_RE.match(line)
    return (int(m.group(1)), (m.group(2) or '').strip()) if m else (None, line)


def tidy_name(s):
    """이름은 공개된다 — 부르기 · 주소 · 이상한 글자를 빼고 40 자까지"""
    s = re.sub(r'<[^>]*>|https?://\S+|[@|<>`*]', ' ', s)
    s = ''.join(c if c.isprintable() else ' ' for c in s)
    return ' '.join(s.split())[:40].strip()


def images_of(message):
    return [a for a in message.get('attachments', []) if re.search(r'\.(png|jpe?g|webp)$', a.get('filename', ''), re.I)]


def download(a):
    """붙은 그림 하나 → (확장자, 숨은 정보를 지운 그림)"""
    if a.get('size', 0) > MAX_BYTES:
        raise BadImage('20 MB 를 넘음')
    if max(a.get('width') or 0, a.get('height') or 0) > MAX_SIDE:
        raise BadImage('%d px 를 넘음' % MAX_SIDE)
    u = urllib.parse.urlsplit(a.get('url', ''))
    if u.scheme != 'https' or u.hostname not in IMAGE_HOSTS:
        raise BadImage('디스코드에 올린 그림이 아님')
    try:
        data = fetch(a['url'], {}, MAX_BYTES)
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            raise TryLater()
        raise BadImage('그림을 받을 수 없음 (%d)' % e.code)
    except OSError:
        raise TryLater()
    ext = EXT_OF[open_checked(data).format]
    named = a['filename'].rsplit('.', 1)[1].lower().replace('jpeg', 'jpg')
    if ext != named:
        print('  이름은 %s 인데 실제는 %s — 실제 형식으로 저장' % (named, ext))
    return ext, clean(data)


def same_image(data, n):
    """이미 걸려 있는 그림과 같은가 — 디스코드가 겉봉만 바꿔 줄 수 있어 점까지 견준다"""
    old = files_of(n)
    if len(old) != 1:
        return False
    with open(os.path.join(POSTERS, old[0]), 'rb') as f:
        was = f.read()
    if was == data:
        return True
    a, b = open_checked(was), open_checked(data)
    return a.size == b.size and a.convert('RGBA').tobytes() == b.convert('RGBA').tobytes()


def handle(message, rows, say=None):
    """글 하나를 처리한다. 바꾼 것이 있으면 posters/ 와 rows 를 고친다. say(됨, 말) = 그 글에 달 답"""
    say = say or (lambda ok, text: None)
    n, rest = parse(message.get('content', ''))
    images = images_of(message)
    by = {r['번호']: r for r in rows}
    if n is not None and not ok_number(n):
        if images or rest in ('끔', '켬'):
            print('쓸 수 없는 번호라 건너뜀 (%d ~ %d · %d 만)' % (FIRST, LAST, WANTED))
            say(False, '번호는 %d ~ %d 만 쓸 수 있어요.' % (FIRST, LAST))
        return
    if rest in ('끔', '켬') and n is not None and not images:
        if n not in by:
            print('%02d 번은 비어 있어 건너뜀' % n)
            say(False, '%d번은 비어 있어요.' % n)
        elif n == WANTED:
            print('99 번 (모집 중) 은 끄고 켜지 않음')
            say(False, '99번 (모집 중) 은 늘 걸려 있어요.')
        else:
            by[n]['켬'] = rest == '켬'
            print('%02d 번 %s' % (n, rest))
            say(True, '%d번을 %s.' % (n, '다시 걸었어요' if rest == '켬' else '내렸어요'))
        return
    if not images:
        return                                               # 그냥 이야기
    if n is not None and len(images) > 1:
        print('%02d 번에 그림이 여럿 — 첫 그림만 씀' % n)
        images = images[:1]
    # 받기가 다 된 뒤에 고친다 — 중간에 끊기면 이 글을 통째로 다시 읽으므로 두 번 들어가지 않게
    got = []
    for a in images:
        try:
            got.append(download(a))
        except BadImage as e:
            print('그림을 건너뜀: %s' % e)
            say(False, '그림을 못 읽었어요 (%s).' % e)
    for ext, data in got:
        k = n
        if k is None:
            k = next((i for i in range(FIRST, LAST + 1) if i not in {r['번호'] for r in rows} and not files_of(i)), None)
            if k is None:
                warn('빈 번호가 없어 새 포스터를 못 넣음')
                say(False, '빈 번호가 없어요. 바꿀 번호를 앞에 적어 다시 올려 주세요.')
                return
        row = {r['번호']: r for r in rows}.get(k)
        same = row is not None and same_image(data, k)
        if row is None:
            row = {'번호': k, '이름': '', '켬': True, '원본': ''}
            add_poster(rows, row)
            print('%02d 번에 새로 넣음' % k)
            say(True, '%d번에 새로 걸었어요.' % k)
        elif same:
            print('%02d 번 그림은 그대로' % k)
            say(None, '%d번은 이미 이 그림이에요.' % k)
        else:
            print('%02d 번 그림 바꿈' % k)
            say(True, '%d번을 이 그림으로 바꿨어요.' % k)
        if not same:                                         # 같은 그림이면 완성 그림도 다시 만들지 않는다
            name = '%02d.%s' % (k, ext)
            for f in files_of(k):
                if f != name:
                    os.remove(os.path.join(POSTERS, f))
            write(os.path.join(POSTERS, name), data)
            row['원본'] = name
        row['켬'] = rest != '끔' or k == WANTED
        if rest not in ('끔', '켬') and tidy_name(rest):
            row['이름'] = tidy_name(rest)


def main():
    token = os.environ.get('DISCORD_BOT_TOKEN', '').strip()
    channel = os.environ.get('DISCORD_CHANNEL_ID', '').strip()
    who = os.environ.get('DISCORD_ALLOWED_USER_IDS', '').strip()
    everyone = who in ('모두', 'all')                         # 채널이 비공개일 때만 — 글을 쓸 수 있는 사람 모두
    allowed = {s.strip() for s in who.split(',') if s.strip().isdigit()}
    if not token or not channel:
        print('디스코드: 아직 안 켬')
        return
    if not channel.isdigit():
        warn('DISCORD_CHANNEL_ID 는 숫자여야 합니다')
        return
    if not allowed and not everyone:
        print('디스코드: 바꿀 수 있는 사람이 정해지지 않아 아무것도 안 함 (DISCORD_ALLOWED_USER_IDS)')
        return
    state = json.loads(read(SEEN)) if os.path.exists(SEEN) else {}
    last = str(state.get('마지막 글', '0'))
    first = last == '0'
    try:
        messages = new_messages(token, channel, last)
    except urllib.error.HTTPError as e:
        why = {401: '토큰이 틀림', 403: '봇이 채널을 볼 권한이 없음', 404: '채널을 찾지 못함', 429: '너무 자주 물어봄'}.get(e.code, '디스코드 쪽 문제')
        warn('디스코드를 못 읽음 (%d · %s) — 이번에는 건너뜀' % (e.code, why))
        return
    except (OSError, ValueError):
        warn('디스코드에 닿지 못함 — 이번에는 건너뜀')
        return
    mine = [m for m in messages if (everyone or m.get('author', {}).get('id') in allowed) and not m.get('author', {}).get('bot') and m.get('type', 0) in (0, 19)]
    if mine and not any(m.get(k) for m in mine for k in ('content', 'attachments', 'embeds', 'sticker_items', 'poll')):
        warn('글이 모두 비어 보임 — 디스코드 개발자 창에서 봇의 Message Content Intent 를 켜 주세요. 켠 뒤 다시 읽음')
        return
    rows = load_posters()
    print('새 글 %d 개 (바꿀 수 있는 사람 글 %d 개)' % (len(messages), len(mine)))
    ids = {m['id'] for m in mine}
    answers = []
    for m in messages:
        if m['id'] in ids:
            try:
                mark = len(answers)
                handle(m, rows, lambda ok, text, i=m['id']: answers.append({'글': i, '됨': ok, '말': text}))
            except TryLater:
                warn('그림을 받다 끊김 — 이 글부터 다음 번에 다시 읽음')
                del answers[mark:]
                break
        last = m['id']
    save_posters(rows)
    state['마지막 글'] = last
    write(SEEN, (json.dumps(state, ensure_ascii=False) + '\n').encode())
    if first:                                                # 처음 켠 날엔 이미 걸려 있던 것까지 읽으므로 '그대로' 라는 답은 안 단다
        answers = [a for a in answers if a['됨'] is not None]
    # 답은 바뀐 것이 저장소에 올라간 뒤에 단다 (tools/answer.py)
    if answers:
        write(ANSWERS, json.dumps(answers, ensure_ascii=False).encode())


if __name__ == '__main__':
    main()
