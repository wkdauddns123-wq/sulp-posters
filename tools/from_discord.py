# 디스코드 채널의 새 글을 읽어 posters/ 와 posters.json 을 고친다 (그 뒤에 build.py 가 완성 그림을 만든다)
#
# 번호 = 걸린 차례대로 1 부터 빈칸 없이 (common.py 의 renumber). 글에 적는 번호는 모두 이것이고, 그림 파일은 '칸' 으로 찾는다.
#
# 글 규칙:   그림 + 제목                  → 맨 뒤 번호로 새로 넣음
#            그림만                       → 걸지 않고 제목을 물어봄. 답장 (또는 '제목 …') 으로 제목이 오면 그때 넣음
#            7  또는  7번 새 제목  + 그림  → 7 번을 바꿈 (제목을 안 적으면 옛 제목 그대로)
#            7번 제목 새 제목             → 제목만 고침
#            7 끔  /  7 켬                → 내림 / 다시 걸음
#            /제거 7번                    → 안 지움. 지우기는 월드 주인이 봇과의 DM 에서만 (worker/worker.js · applications.py)
#            /목록                        → 목록을 맨 아래에 다시 띄움 (board.py)
#
# 환경 변수: DISCORD_BOT_TOKEN · DISCORD_CHANNEL_ID · DISCORD_ALLOWED_USER_IDS (바꿀 수 있는 사람 번호, 쉼표로. '모두' = 그 채널에 쓸 수 있는 사람 모두)
#   한 일은 그 글에 답으로 알린다 (_answers.json 에 적어 두면 저장소에 올라간 뒤 answer.py 가 단다).
#   토큰이나 채널이 없으면 '아직 안 켬', 사람 목록이 비면 아무것도 안 한다.
# 기록 (깃허브 액션 로그) 과 state/ 는 누구나 볼 수 있으므로 글 내용 · 제목 · 토큰 · 사람 번호 · 그림 주소는 남기지 않는다 (글 번호만).
import copy
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse

from PIL import Image

from common import (BadImage, EXT_OF, FIRST, LAST, MAX_BYTES, MAX_SIDE, PAGES, POSTERS, ROOT, STATE, WANTED, WORLD, add_poster, clean,
                    files_of, kind_of, load_posters, ok_number, open_checked, read, save_posters, warn, write)
import applications
from build import SIZE, flat_rgb, make_board
from discord_api import fetch, from_env

IMAGE_HOSTS = {'cdn.discordapp.com', 'media.discordapp.net'}
SEEN = os.path.join(STATE, 'discord.json')
ANSWERS = os.path.join(ROOT, '_answers.json')              # 저장소에는 안 올림
RELIST = os.path.join(ROOT, '_relist')                     # '/목록' 이라고 적었음 (board.py 가 봄 · 저장소에는 안 올림)

# '3월 …' '7번가 …' '10 Minutes' '2027 …' 은 번호로 보지 않는다 — 번호 뒤에 제목을 쓸 때는 꼭 '번'
NUMBER_RE = re.compile(r'^(\d{1,2})(?:\s*번?|\s*번\s+(?P<a>.+)|\s*번?\s*(?P<b>끔|켬|(?:제목|이름)(?:\s|[:：]).*))$')
_DEL = r'(?:제거|삭제|지우기|지워)'
REMOVE_RE = re.compile(r'^(?:%s\s*(\d{1,3})\s*번?|(\d{1,3})\s*번?\s*%s(?:\s*해)?(?:\s*(?:줘|줘요|주세요))?)\s*[.!]?$' % (_DEL, _DEL))
LIST_RE = re.compile(r'^(?:포스터\s*)?(?:목록|리스트)$')
TITLE_RE = re.compile(r'^(?:제목|이름)(?:\s*[:：]\s*|\s+)(.+)$')
CHAT_RE = re.compile(r'^(?:(?:네네?|넵|넹|예|응|앗|아|오|아하|오케이|확인|이거|이게|이렇게|왜|어떻게|어디|언제|혹시|근데|그럼)(?:요|용)?(?:[\s,.!~ㅋㅎㅠㅜ]|$)|감사합|감사해|감사드|고마워|고맙|알겠|죄송|미안|잠시만|잠깐만|확인했|확인해)')
HOW = '쓸 수 있는 말: `/목록` · `7번 제목 새 제목` · `7 끔` · `7 켬`'
NO_REMOVE = '지우기는 월드 주인만 할 수 있어요 (SULP 포스터 봇과의 DM 에서 `/제거`). 잠깐 내리려면 `7 끔` 처럼 적어 주세요.'
ASK = '아직 안 걸었어요. **제목이 필요해요!** 이 글에 **답장으로 제목만** 적어 주시면 걸어 드려요. (예: `겨울 파티`)'
DAY = 24 * 3600 * 1000
KEEP_DAYS = 30


class TryLater(Exception):
    """잠깐의 문제 — 이 글부터 다음 번에 다시 읽는다"""


def new_messages(ch, after):
    """마지막으로 읽은 글 다음부터 오래된 차례로 (한 번에 1000 개까지)"""
    out = []
    for _ in range(10):
        page = sorted(ch.page(after=after), key=lambda m: int(m['id']))
        out += page
        if len(page) < 100:
            break
        after = page[-1]['id']
    return out


def first_line(text):
    return (text.strip().splitlines() or [''])[0].strip()


def parse(text):
    """첫 줄 → (번호 또는 None, 나머지 글)"""
    line = first_line(text)
    m = NUMBER_RE.match(line)
    return (int(m.group(1)), (m.group('a') or m.group('b') or '').strip()) if m else (None, line)


def tidy_name(s):
    """제목은 공개된다 — 부르기 · 주소 · 이상한 글자를 빼고 40 자까지"""
    s = re.sub(r'<[^>]*>|https?://\S+|[@|<>`*]', ' ', s)
    s = ''.join(c if c.isprintable() else ' ' for c in s)
    return ' '.join(s.split())[:40].strip()


def title_of(rest):
    """'제목: 겨울 파티' 도 '겨울 파티' 로"""
    m = TITLE_RE.match(rest)
    return tidy_name(m.group(1) if m else rest.lstrip('/'))


def looks_like_title(line):
    """답장이 아닌 그냥 글을 제목으로 봐도 되는가 — 묻는 말 · 인사 · ㅋㅋ 는 아님"""
    return 2 <= len(line) <= 40 and re.search(r'[0-9A-Za-z가-힣ぁ-ヶ一-龥]', line) and line[-1] not in '?？' and not CHAT_RE.match(line)


def images_of(message):
    return [a for a in message.get('attachments', []) if re.search(r'\.(png|jpe?g|webp)$', a.get('filename', ''), re.I)]


def written_at(message_id):
    return (int(message_id) >> 22) + 1420070400000           # 글 번호 안에 적힌 때 (1/1000 초)


def download(a, strict=False):
    """붙은 그림 하나 → (확장자, 숨은 정보를 지운 그림).
    strict = 바깥에서 온 신청 — 디스코드에서 본 것과 월드에 걸리는 것이 달라질 수 있는 그림 (움직임 · 투명한 곳) 은 안 받는다"""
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
    im = open_checked(data)
    ext = EXT_OF[kind_of(im)]
    if strict and im.format != 'MPO' and getattr(im, 'is_animated', False):
        raise BadImage('움직이는 그림')
    if strict and (im.mode in ('RGBA', 'LA', 'PA') or 'transparency' in im.info) and im.convert('RGBA').getextrema()[3][0] < 250:
        raise BadImage('투명한 곳이 있는 그림')
    named = a['filename'].rsplit('.', 1)[1].lower().replace('jpeg', 'jpg')
    if ext != named:
        print('  이름은 %s 인데 실제는 %s — 실제 형식으로 저장' % (named, ext))
    data = clean(data)
    try:
        make_board(flat_rgb(open_checked(data)), SIZE)       # 걸기 전에 한 번 만들어 본다 — 걸었다고 답한 뒤에 못 만드는 일이 없게
    except Exception:
        raise BadImage('포스터로 만들 수 없는 그림')
    return ext, data


def same_image(data, slot):
    """이미 걸려 있는 그림과 같은가 — 디스코드가 겉봉만 바꿔 줄 수 있어 점까지 견준다"""
    old = files_of(slot)
    if len(old) != 1:
        return False
    was = read(os.path.join(POSTERS, old[0]))
    if was == data:
        return True
    if Image.open(io.BytesIO(was)).size != Image.open(io.BytesIO(data)).size:      # 머리말만 읽어 빨리 거른다
        return False
    a, b = open_checked(was), open_checked(data)
    return a.size == b.size and a.convert('RGBA').tobytes() == b.convert('RGBA').tobytes()


def remove(slot, rows):
    """원본 · 완성 그림 · 월드용 그림을 지우고 목록에서 뺀다 (뒤 번호를 당기는 것은 renumber)"""
    for d, names in ((POSTERS, files_of(slot)), (PAGES, ['%02d.jpg' % slot]), (WORLD, ['%02d.txt' % slot])):
        for f in names:
            if os.path.exists(os.path.join(d, f)):
                os.remove(os.path.join(d, f))
    rows[:] = [r for r in rows if r['칸'] != slot]


def command(line, images, rows, say):
    """그림 없이 적는 말들. 알아들었으면 True"""
    slash, line = line.startswith('/'), line.lstrip('/').strip()
    by = {r['번호']: r for r in rows}
    m = REMOVE_RE.match(line)
    if m or (slash and re.match(_DEL, line)):
        say(False, NO_REMOVE + (' 이 그림은 걸지 않았어요.' if images else ''))
        return True
    if LIST_RE.match(line) and not images:
        write(RELIST, b'1')
        print('목록을 다시 띄움')
        return True
    if images:
        return False
    n, rest = parse(line)
    title = TITLE_RE.match(rest)
    if n is None or not (rest in ('끔', '켬') or title):
        if slash and re.match(r'[가-힣]', line):
            say(False, '모르는 말이에요. ' + HOW)
            return True
        return False
    if not ok_number(n):
        say(False, '번호는 %d ~ %d 만 쓸 수 있어요.' % (FIRST, LAST))
    elif n not in by:
        print('%02d 번은 없어 건너뜀' % n)
        say(False, '%d번은 없어요. 지금 %d번까지 걸려 있어요. 번호는 맨 아래 목록을 봐 주세요.' % (n, last_of(rows)))
    elif title:
        name = tidy_name(title.group(1))
        if name:
            was, by[n]['이름'] = by[n]['이름'], name
            print('%02d 번 제목 고침' % n)
            say(True, '%d번 제목을 고쳤어요: %s → **%s**' % (n, was or '(제목 없음)', name))      # 옛 제목도 — 번호를 잘못 봤으면 알아채게
        else:
            say(False, '그 제목은 쓸 수 없어요. 글자로 적어 주세요.')
    elif n == WANTED:
        print('99 번 (모집 중) 은 끄고 켜지 않음')
        say(False, '99번 (모집 중) 은 늘 걸려 있어요.')
    else:
        by[n]['켬'] = rest == '켬'
        print('%02d 번 %s' % (n, rest))
        say(True, '%d번%s 포스터를 %s.' % (n, bold(by[n]['이름']), '다시 걸었어요' if rest == '켬' else '내렸어요'), True)
    return True


def last_of(rows):
    return max([r['번호'] for r in rows if r['번호'] != WANTED], default=0)


def bold(name):
    return ' **%s**' % name if name else ''


def hang(ext, data, n, name, off, rows, say):
    """받은 그림 한 장을 n 번에 건다. None 이거나 없는 번호면 맨 뒤 번호로 새로 건다 → 걸린 번호. 자리가 없으면 None"""
    row = {r['번호']: r for r in rows}.get(n)
    twin = None if row else next((r for r in rows if same_image(data, r['칸'])), None)      # 이미 걸려 있는 그림을 또 올렸으면 두 장으로 늘리지 않는다
    row = row or twin
    fresh, same = row is None, row is not None and (twin is not None or same_image(data, row['칸']))
    if fresh:
        slot = next((i for i in range(FIRST, LAST + 1) if i not in {r['칸'] for r in rows} and not files_of(i)), None)
        if slot is None:
            warn('자리가 없어 새 포스터를 못 넣음')
            say(False, '%d장이 다 차서 못 걸었어요. 하나를 지우거나 (월드 주인이 봇 DM 에서 `/제거`), 바꿀 번호를 앞에 적어 다시 올려 주세요.' % LAST)
            return None
        row = {'번호': 0, '이름': '', '켬': True, '원본': '', '칸': slot}
        add_poster(rows, row)
    k = row['번호']
    renamed = bool(name) and name != row['이름']
    if name:
        row['이름'] = name
    back = same and not row['켬'] and not off
    label = bold(row['이름'])
    if fresh:
        print('%02d 번에 새로 넣음' % k)
        say(True, '%d번에%s 포스터를 새로 걸었어요.%s' % (k, label, ' (%d번은 아직 없는 번호라 맨 뒤에 걸었어요)' % n if n not in (None, k) else ''), True)
    elif same:
        print('%02d 번 그림은 그대로' % k)
        more = ' 제목만 고쳤어요 →%s' % label if renamed else ''
        say(True if renamed or back else None, '%d번에 이미 걸려 있는 그림이에요.%s%s' % (k, more, ' 다시 걸어 두었어요.' if back else ''), back)
    else:
        print('%02d 번 그림 바꿈' % k)
        say(True, '%d번%s 그림을 바꿨어요.%s' % (k, label, '' if row['이름'] else ' 제목이 비어 있으니 `%d번 제목 …` 이라고 적어 주세요.' % k), True)
    if not same:                                         # 같은 그림이면 완성 그림도 다시 만들지 않는다
        file = '%02d.%s' % (row['칸'], ext)
        for f in files_of(row['칸']):
            if f != file:
                os.remove(os.path.join(POSTERS, f))
        write(os.path.join(POSTERS, file), data)
        row['원본'] = file
    row['켬'] = not off or row['칸'] == WANTED
    return k


def put(message, rows, say, title=''):
    """그림이 붙은 글을 처리한다. title = 나중에 답장으로 받은 제목. 제목이 없어 못 걸었으면 False"""
    images = images_of(message)
    n, rest = parse(message.get('content', ''))
    if title:                                                # '23번 겨울 파티' 라고 답하면 번호까지 정한 것
        k, tail = parse(title)
        n, rest = (k, tail) if k is not None and n in (None, k) else (n, title)
    off = rest == '끔'
    name = '' if rest in ('끔', '켬') else title_of(rest)
    by = {r['번호']: r for r in rows}
    if n is not None and not ok_number(n):
        print('쓸 수 없는 번호라 건너뜀 (%d ~ %d · %d 만)' % (FIRST, LAST, WANTED))
        say(False, '번호는 %d ~ %d 만 쓸 수 있어요.' % (FIRST, LAST))
        return not title                                     # 답장의 번호가 틀린 것이면 계속 기다린다
    if n not in by and not name:                             # 새로 거는데 제목이 없음
        print('제목이 없어 걸지 않고 물어봄')
        say('제목', ASK)
        return False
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
        if hang(ext, data, n, name, off, rows, say) is None:
            break
    return True


class Waiting:
    """제목을 기다리는 그림 글들 (글 번호만 적어 둔다)"""

    def __init__(self, ids, get):
        self.ids, self.get = list(ids), get

    def target(self, m, line):
        """이 글이 어느 그림의 제목인가 → (그림 글, 제목) · 모르겠으면 '여럿' · 아니면 None"""
        said = TITLE_RE.match(line)
        title = said.group(1).strip() if said else line
        if not self.ids or not tidy_name(title):
            return None
        ref = (m.get('message_reference') or {}).get('message_id') if m.get('type') == 19 else None
        if ref:
            if ref not in self.ids:                          # 봇이 물어본 글에 단 답장이면 그 글이 가리키는 그림으로
                asked = self.get(ref)
                ref = ((asked or {}).get('message_reference') or {}).get('message_id') if (asked or {}).get('author', {}).get('bot') else None
            return (self.get(ref), title) if ref in self.ids else None
        if not said and not looks_like_title(line):
            return None
        near = [p for p in map(self.get, [i for i in self.ids if 0 < written_at(m['id']) - written_at(i) < DAY]) if p]
        mine = [p for p in near if p['author']['id'] == m['author']['id']] or (near if said else [])
        return (mine[0], title) if len(mine) == 1 else '여럿' if mine else None


    def forget_same(self, m):
        """제목을 기다리던 그림을 제목과 함께 다시 올렸으면 옛 글은 그만 기다린다"""
        size = {a.get('size') for a in images_of(m)}
        for i in list(self.ids):
            p = self.get(i)
            if p is None or p['author']['id'] == m['author']['id'] and size & {a.get('size') for a in images_of(p)}:
                self.ids.remove(i)


def handle(m, rows, say, waiting):
    """글 하나를 처리한다. 바꾼 것이 있으면 posters/ 와 rows 를 고친다. say(됨, 말, 월드가 바뀌는가) = 그 글에 달 답"""
    line, images = first_line(m.get('content', '')), images_of(m)
    if command(line, images, rows, say):
        return
    if images:
        if put(m, rows, say):
            waiting.forget_same(m)
        else:
            waiting.ids.append(m['id'])
        return
    hit = waiting.target(m, line)
    if hit == '여럿':
        say(False, '제목을 기다리는 그림이 여러 장이에요. 그 그림 글에 **답장으로** 제목을 적어 주세요.')
    elif hit:
        picture, title = hit
        if picture and put(picture, rows, say, title):
            waiting.ids.remove(picture['id'])


def hang_application(m, title, rows):
    """승인된 신청 하나를 건다. 바깥에서 온 글이므로 제목에 '7번' 이 있어도 번호로 보지 않고 늘 맨 뒤에 새로 건다 (걸려 있는 포스터는 안 건드림)"""
    images, name = images_of(m), tidy_name(title)
    if not images or not name:
        return None, '그림이나 제목이 없음', False
    try:
        ext, data = download(images[0], strict=True)
        twin = next((r for r in rows if same_image(data, r['칸'])), None)
    except BadImage as e:
        return None, str(e), False
    except TryLater:
        return None                                          # '승인함' 그대로 두고 다음 번에
    except Exception as e:                                   # 신청 하나 때문에 나머지가 모두 멈추지 않게
        warn('신청 그림을 읽다 멈춤 (%s)' % type(e).__name__)
        return None, '그림을 읽지 못함', False
    if twin:                                                 # 저장소에 올린 뒤 알리기 전에 끊겼으면 방금 건 것이 여기 걸린다
        if twin['켬'] and twin['이름'] == name:
            return twin['번호'], '', False
        return None, '%d번에 이미 걸려 있는 그림' % twin['번호'], False
    n = hang(ext, data, None, name, False, rows, lambda *a: None)
    return (n, '', False) if n is not None else (None, '%d장이 다 차서 아직 못 걸었어요. 하나를 지운 뒤 (월드 주인이 봇 DM 에서 `/제거`) 다시 승인해 주세요.' % LAST, True)


def main():
    ch = from_env()
    who = os.environ.get('DISCORD_ALLOWED_USER_IDS', '').strip()
    everyone = who in ('모두', 'all')                         # 채널이 비공개일 때만 — 글을 쓸 수 있는 사람 모두
    allowed = {s.strip() for s in who.split(',') if s.strip().isdigit()}
    if not ch:
        print('디스코드: 아직 안 켬 (또는 채널 번호가 숫자가 아님)')
        return
    if not allowed and not everyone:
        print('디스코드: 바꿀 수 있는 사람이 정해지지 않아 아무것도 안 함 (DISCORD_ALLOWED_USER_IDS)')
        return
    state = json.loads(read(SEEN)) if os.path.exists(SEEN) else {}
    last = str(state.get('마지막 글', '0'))
    first = last == '0'
    try:
        messages = new_messages(ch, last)
    except urllib.error.HTTPError as e:
        why = {401: '토큰이 틀림', 403: '봇이 채널을 볼 권한이 없음', 404: '채널을 찾지 못함', 429: '너무 자주 물어봄'}.get(e.code, '디스코드 쪽 문제')
        warn('디스코드를 못 읽음 (%d · %s) — 이번에는 건너뜀' % (e.code, why))
        return
    except (OSError, ValueError):
        warn('디스코드에 닿지 못함 — 이번에는 건너뜀')
        return
    mine = [m for m in messages if (everyone or m.get('author', {}).get('id') in allowed) and not m.get('author', {}).get('bot') and m.get('type', 0) in (0, 19)]
    if mine and not any(m.get(k) for m in mine for k in ('content', 'attachments', 'embeds', 'sticker_items', 'poll', 'message_snapshots')):      # 끝의 것 = 전달한 글
        warn('글이 모두 비어 보임 — 디스코드 개발자 창에서 봇의 Message Content Intent 를 켜 주세요. 켠 뒤 다시 읽음')
        messages, mine = [], []                              # 새 글은 안 읽은 것으로 두고 승인된 신청만 건다
    rows, answers = load_posters(), []
    print('새 글 %d 개 (바꿀 수 있는 사람 글 %d 개)' % (len(messages), len(mine)))

    known = {m['id']: m for m in messages}

    def get(i):
        if i not in known:
            try:
                known[i] = ch.get(i)
            except (OSError, ValueError):                    # HTTPError 도 OSError
                raise TryLater()
        return known[i]

    def sayer(i):
        return lambda ok, text, world=False: answers.append({'글': i, '됨': ok, '말': text, '월드': world})

    def broken(i, e, mark, was):
        """글 하나를 처리하다 뜻밖의 문제가 나면 그 글만 물리고 알린다 — 다음 글까지 모두 멈추지 않게"""
        warn('글 하나를 처리하다 멈춤 (%s) — 그 글만 건너뜀' % type(e).__name__)
        del answers[mark:]
        rows[:] = was
        sayer(i)(False, '이 글을 처리하다 문제가 생겨 건너뛰었어요. 그림을 다시 저장해서 새로 올려 주세요.')

    old = [i for i in state.get('제목 기다림', []) if time.time() * 1000 - written_at(i) < KEEP_DAYS * DAY]
    waiting = Waiting(old, get)
    # 그림 글을 고쳐 제목을 적어 넣었으면 그것으로 건다
    for i in old:
        mark, was = len(answers), copy.deepcopy(rows)
        try:
            m = get(i)
            if m is None:
                waiting.ids.remove(i)                        # 그림 글이 지워짐
            elif images_of(m) and title_of(parse(m.get('content', ''))[1]) and put(m, rows, sayer(i)):
                waiting.ids.remove(i)
        except TryLater:
            del answers[mark:]
        except Exception as e:
            broken(i, e, mark, was)
            waiting.ids.remove(i)
    ids = {m['id'] for m in mine}
    for m in messages:
        if m['id'] in ids:
            mark, was = len(answers), copy.deepcopy(rows)
            try:
                handle(m, rows, sayer(m['id']), waiting)
            except TryLater:
                warn('디스코드에서 받다 끊김 — 이 글부터 다음 번에 다시 읽음')
                del answers[mark:]
                break
            except Exception as e:
                broken(m['id'], e, mark, was)
        last = m['id']
    slots = {r['번호']: r['칸'] for r in rows}
    try:                                                     # 신청 버튼을 끈 뒤에도 남아 있던 신청은 끝까지 처리한다
        applications.hang_approved(ch, rows, lambda m, title: hang_application(m, title, rows), remove)
    except OSError:
        warn('승인된 신청을 읽다 끊김 — 다음 번에 다시')
    now = {r['칸']: r['번호'] for r in rows}
    for a in answers:                                        # 같은 때에 앞의 포스터가 지워졌으면 답에 적은 번호가 옛 것이 된다
        m = re.match(r'(\d{1,2})번', a['말'])
        n = now.get(slots.get(int(m.group(1)))) if m and a['됨'] is not False else None
        if n and n != int(m.group(1)):
            a['말'] += ' (앞의 포스터가 지워져서 지금은 %d번이에요.)' % n
    save_posters(rows)
    state = {'마지막 글': last}
    if waiting.ids:
        state['제목 기다림'] = waiting.ids
    write(SEEN, (json.dumps(state, ensure_ascii=False) + '\n').encode())
    answers = [a for a in answers if a['됨'] != '제목' or a['글'] in waiting.ids]      # 묻기 전에 제목이 와 있었으면 묻지 않는다
    if first:                                                # 처음 켠 날엔 이미 걸려 있던 것까지 읽으므로 '그대로' 라는 답은 안 단다
        answers = [a for a in answers if a['됨'] is not None]
    # 답은 바뀐 것이 저장소에 올라간 뒤에 단다 (tools/answer.py)
    if answers:
        write(ANSWERS, json.dumps(answers, ensure_ascii=False).encode())


if __name__ == '__main__':
    main()
