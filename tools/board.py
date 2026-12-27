# 채널을 저장소와 똑같이 맞춘다 — 등록 방법 안내 · 포스터 카드 (번호 + 제목 + 그림) · 번호별 목록 · (다른 채널에) 신청 버튼
#
# 안내  : 맨 처음 글. 바뀌면 그 자리에서 고친다.
# 카드  : 포스터 한 장에 글 하나. 새로 걸리면 올리고, 번호 · 제목 · 그림이 바뀌면 그 자리에서 고치고, 지워지면 지운다.
#         오래된 글을 여럿 고치면 디스코드가 막으므로, 막힌 카드부터는 새로 올리고 옛 것을 지운다 (차례는 늘 번호대로).
# 신청  : DISCORD_APPLY_CHANNEL_ID 를 넣었을 때만. 그 채널에 [포스터 신청 시작하기] 글 하나를 띄워 둔다 (버튼에 답하는 쪽은 worker/worker.js).
# 목록  : 채널에 하나만. 바뀌거나 누가 '/목록' 이라고 적으면 옛 것을 지우고 맨 아래에 새로 띄운다.
#
# 따로 적어 두는 것 없이 채널에 있는 봇의 글을 보고 견준다 → 중간에 끊겨도 다음 번에 저절로 맞는다.
# 봇이 쓴 글만 고치고 지운다. 기록에는 제목 · 토큰을 찍지 않는다.
import io
import os
import re
import time
import urllib.error

from PIL import Image

import applications
from common import LAST, POSTERS, WANTED, load_posters, open_checked, read, sha, warn
from discord_api import from_env
from from_discord import RELIST

GUIDE_HEAD = '## 📌 월드 포스터 등록 방법'
LIST_HEAD = '## 📋 지금 걸린 포스터'
CARD_RE = re.compile(r'^\*\*(\d{1,2})번\*\*')
FILE_NO = re.compile(r'^(\d\d)[-.]')                          # 카드에 붙은 그림 이름의 앞 두 글자 = 칸 (번호가 당겨져도 어느 포스터의 카드인지 안다)
MAX_SEND = 8 * 1024 * 1024                                   # 디스코드에 올릴 수 있는 크기가 10 MB 라 넉넉히
PANEL_HEAD = '## 🖼️ SULP 런던 광장 포스터 신청'
PANEL = PANEL_HEAD + """
VRChat 월드 **SULP** 런던 광장의 흐르는 포스터 판에 여러분의 행사 포스터를 걸어 드려요.

**1.** 아래 버튼을 누르고 **행사 이름**과 **포스터 그림**을 넣어 주세요
**2.** 스태프가 확인해요
**3.** 승인되면 월드에 걸리고, 결과를 DM 으로 알려 드려요

• 세로로 긴 그림이 꼭 맞아요 (1024 × 1696 추천) · PNG · JPG · WebP · 10 MB 아래
• 움직이는 그림과 투명한 곳이 있는 그림은 걸 수 없어요
• QR 은 가로의 1/5 보다 크게
• 걸린 그림과 제목은 누구나 볼 수 있는 곳에 공개돼요. 직접 만들었거나 허락받은 포스터만 신청해 주세요"""
GUIDE = GUIDE_HEAD + """
이 채널에 **그림과 제목을 같이** 올리면 런던 광장 포스터 판에 걸려요. 월드를 다시 올릴 필요가 없어요.

**새로 걸기** : 그림을 붙이고 글에 제목 적기 → 맨 뒤 번호로 걸려요
**그림 바꾸기** : 그림을 붙이고 `7번` 이라고 적기 (`7번 새 제목` 이면 제목도)
**제목 고치기** : 그림 없이 `7번 제목 새 제목`
**지우기** : 월드 주인만 할 수 있어요 (SULP 포스터 봇과의 DM 에서 `/제거`)
**잠깐 내리기 / 다시 걸기** : `7 끔` / `7 켬`
**목록 보기** : `/목록` (나에게만 보여요)

• 제목이 없으면 걸지 않고 봇이 물어봐요. 그 글에 **답장으로 제목만** 적으면 걸려요
• 번호는 늘 1번부터 빈칸 없이 이어져요. 하나를 지우면 **뒤 번호가 한 칸씩 당겨지니** 번호를 적기 전에 맨 아래 목록을 봐 주세요
• 한 글에 포스터 하나씩 · 모두 %d장까지
• 세로로 긴 그림이 꼭 맞아요 (1024 × 1696 추천) · PNG · JPG · WebP · 20 MB 아래
• QR 은 가로의 1/5 보다 크게
• 올린 글은 봇이 1 ~ 2분 안에 읽고 답을 달아요 (오프라인으로 보이는 게 정상). 급하면 맨 아래 목록의 **지금 반영하기**
• 다른 주최자의 신청은 **승인 · 거절** 단추가 붙은 글로 여기에 와요. 승인하면 맨 뒤 번호로 걸려요
• 올린 그림과 제목은 누구나 볼 수 있는 곳에 공개돼요. 주인에게 허락받은 포스터만 올려 주세요

아래에 포스터가 번호와 제목별로 있고, 맨 아래 목록이 늘 지금 모습이에요.""" % LAST


def plain(name):
    """제목 속 글자가 기울임이나 취소선으로 바뀌지 않게"""
    return re.sub(r'([\\_~])', r'\\\1', name) or '(제목 없음)'


def card_text(r):
    return '**%d번** %s%s' % (r['번호'], plain(r['이름']), '' if r['켬'] else ' (내려 둠)')


def card_file(r):
    """(파일 이름, 알맹이) — 이름에 지문을 넣어 그림이 바뀌었는지 알아본다"""
    data = read(os.path.join(POSTERS, r['원본']))
    mark, ext = sha(data)[:8], r['원본'].rsplit('.', 1)[1].lower().replace('jpeg', 'jpg')
    if len(data) > MAX_SEND:
        im = open_checked(data).convert('RGB')
        im.thumbnail((1600, 2400), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, 'JPEG', quality=90)
        data, ext = out.getvalue(), 'jpg'
    return '%02d-%s.%s' % (r['칸'], mark, ext), data


def same_file(message, r):
    """카드에 붙은 그림이 지금 그림인가"""
    a = (message.get('attachments') or [{}])[0]
    if re.match(r'^\d\d-[0-9a-f]{8}\.', a.get('filename', '')):
        return a['filename'][3:11] == sha(read(os.path.join(POSTERS, r['원본'])))[:8]
    return a.get('size') == os.path.getsize(os.path.join(POSTERS, r['원본']))      # 처음 올린 카드는 이름에 지문이 없다


def list_text(rows):
    rows = sorted(rows, key=lambda r: r['번호'])
    free = LAST - sum(r['번호'] != WANTED for r in rows)
    lines = ['`%02d번` %s%s' % (r['번호'], plain(r['이름']), '' if r['켬'] else ' (내려 둠)') for r in rows]
    foot = '%d장 더 걸 수 있어요 · 새로 걸기 = 그림 + 제목 · 제목 고치기 = `7번 제목 새 제목`' % free
    text = '\n'.join(['%s %d장' % (LIST_HEAD, sum(r['켬'] for r in rows))] + lines + ['', foot])
    return text if len(text) <= 2000 else text[:1999] + '…'


def sync(ch, rows, again=False, rest=1.1):
    did = {'올림': 0, '고침': 0, '지움': 0}

    def step(kind, fn, *a, **k):
        out = fn(*a, **k)
        did[kind] += 1
        time.sleep(rest / 4 if kind == '지움' else rest)
        return out

    def fix(m, *a):
        """고쳤으면 True. 오래된 글이라 디스코드가 못 고치게 하면 False"""
        try:
            step('고침', ch.edit, m['id'], *a)
            return True
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            return False

    guides, cards, lists = [], {}, []
    for m in ch.mine():
        text = m.get('content', '')
        c = CARD_RE.match(text)
        if text.startswith(GUIDE_HEAD):
            guides.append(m)
        elif text.startswith(LIST_HEAD):
            lists.append(m)
        elif c and m.get('attachments'):
            f = FILE_NO.match(m['attachments'][0].get('filename', ''))
            cards.setdefault(int((f or c).group(1)), []).append(m)
    if not guides:
        step('올림', ch.send, GUIDE)
    elif guides[0]['content'] != GUIDE:
        fix(guides[0], GUIDE)                                # 못 고치면 다음 번에
    rows = [r for r in rows if r['원본']]
    slots = {r['칸'] for r in rows}
    for slot, have in cards.items():                         # 없어진 포스터와 겹친 카드
        for m in have if slot not in slots else have[1:]:
            step('지움', ch.delete, m['id'])
    last = 0
    for r in sorted(rows, key=lambda r: r['번호']):           # 카드는 위에서부터 번호 차례. 하나를 새로 올리면 그 뒤도 차례로 새로 올린다
        m, text = cards.get(r['칸'], [None])[0], card_text(r)
        if m and int(m['id']) > last:
            same = same_file(m, r)
            if (same and m['content'] == text) or fix(m, text, None if same else card_file(r)):
                last = int(m['id'])
                continue
        last = int(step('올림', ch.send, text, card_file(r), quiet=True)['id'])
        if m:
            step('지움', ch.delete, m['id'])
    text, button = list_text(rows), applications.REFRESH_BUTTON if applications.on() else None
    if again or did['올림'] or len(lists) != 1 or lists[0]['content'] != text or applications.has_button(lists[0], 'refresh') != bool(button):
        step('올림', ch.send, text, components=button, quiet=True)                          # 새 것을 띄운 다음 옛 것을 지운다 — 끊겨도 목록이 사라지지 않게
        for m in lists:
            step('지움', ch.delete, m['id'])
    return did


def panel(ch):
    """신청 버튼 글 하나를 띄워 둔다"""
    have = [m for m in ch.mine() if applications.has_button(m, 'apply')]
    if not have:
        ch.send(PANEL, components=applications.APPLY_BUTTON)
        print('신청 버튼을 띄움')
    elif have[-1]['content'] != PANEL:
        ch.edit(have[-1]['id'], PANEL, components=applications.APPLY_BUTTON)
        print('신청 버튼 글을 고침')


def main():
    ch = from_env()
    if not ch:
        print('디스코드: 아직 안 켬')
        return
    again = os.path.exists(RELIST)
    if again:
        os.remove(RELIST)
    try:
        did = sync(ch, load_posters(), again)
    except urllib.error.HTTPError as e:
        warn('채널을 다 못 맞춤 (%d)%s — 다음 번에 이어서' % (e.code, " — 봇에 '메시지 보내기' 와 '파일 첨부' 권한을 주세요" if e.code == 403 else ''))
        return
    except OSError:
        warn('디스코드에 닿지 못함 — 다음 번에 이어서')
        return
    print('채널 맞춤: ' + ' · '.join('%s %d' % kv for kv in did.items()))
    if applications.on():
        try:
            applications.commands(ch)
        except urllib.error.HTTPError as e:
            warn('명령어를 못 올림 (%d) — 글로 적는 것은 그대로 됨' % e.code)
        except OSError:
            warn('명령어를 못 올림 — 디스코드에 닿지 못함')
        try:
            panel(from_env('DISCORD_APPLY_CHANNEL_ID'))
            if os.environ['DISCORD_APPLY_CHANNEL_ID'].strip() != os.environ.get('DISCORD_CHANNEL_ID', '').strip():
                for m in ch.mine():                          # 시험하느라 스태프 채널에 띄웠던 버튼은 치운다
                    if applications.has_button(m, 'apply'):
                        ch.delete(m['id'])
        except urllib.error.HTTPError as e:
            warn('신청 버튼을 못 띄움 (%d) — 봇이 그 서버에 있고, 그 채널의 채널 보기 · 메시지 보내기 · 메시지 기록 보기 권한이 있는지 봐 주세요' % e.code)
        except OSError:
            warn('신청 버튼을 못 띄움 — 디스코드에 닿지 못함')


if __name__ == '__main__':
    main()
