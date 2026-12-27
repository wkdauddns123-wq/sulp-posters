# 신청 버튼으로 들어와 스태프가 승인한 포스터를 걸고, 월드 주인이 봇과의 DM 에서 지우라고 한 것을 지운다 (바로 답하는 쪽은 worker/worker.js)
#
# 신청은 스태프 채널에 있는 봇의 글 하나이고, 첫 줄이 지금 상태다 (worker.js 와 같아야 한다).
#   기다림 → (승인) → 승인함 → 이 파일이 맨 뒤 번호로 걸고 → 걸림. 자리가 없으면 다시 기다림으로 돌린다.
# 글을 고치고 신청자에게 알리는 것은 저장소에 올라간 뒤 (answer.py) — 중간에 끊기면 '승인함' 그대로라 다음 번에 다시 건다.
# 기록과 저장소에는 신청한 사람 · 제목을 남기지 않는다 (제목은 걸린 뒤 posters.json 에만).
import json
import os
import re
import time
import urllib.error

from common import ROOT, WANTED, read, renumber, warn, write
from discord_api import fetch

WAITING = '## 📮 포스터 신청'
APPROVED = '## ⏳ 승인함 · 곧 걸려요'
REMOVING = '## 🧹 지우는 중'
DONE = os.path.join(ROOT, '_applied.json')                 # 저장소에는 안 올림
TITLE = re.compile(r'^\*\*제목\*\* : (.+)$', re.M)
NUMBER = re.compile(r'^\*\*번호\*\* : (\d{1,2})(?: · 칸 (\d{1,2}))?$', re.M)      # 칸 = 그림 파일 번호. 앞의 것을 지워 번호가 당겨져도 그 포스터를 찾게
POSTER = re.compile(r'^\*\*포스터\*\* : (.+)$', re.M)
REMOVER = re.compile(r'^\*\*지운 사람\*\* : <@(\d+)>', re.M)
PERSON = re.compile(r'^\*\*신청한 사람\*\* : <@(\d+)>', re.M)
BUTTONS = [{'type': 1, 'components': [{'type': 2, 'style': 3, 'label': '승인', 'custom_id': 'approve'},
                                      {'type': 2, 'style': 4, 'label': '거절', 'custom_id': 'reject'}]}]
APPLY_BUTTON = [{'type': 1, 'components': [{'type': 2, 'style': 1, 'label': '포스터 신청 시작하기', 'emoji': {'name': '🖼️'}, 'custom_id': 'apply'}]}]
REFRESH_BUTTON = [{'type': 1, 'components': [{'type': 2, 'style': 2, 'label': '지금 반영하기', 'emoji': {'name': '🔄'}, 'custom_id': 'refresh'}]}]


def on():
    """신청 버튼을 띄우는가 (이미 들어온 신청은 꺼도 처리한다)"""
    return os.environ.get('DISCORD_APPLY_CHANNEL_ID', '').strip().isdigit()


def has_button(message, custom_id):
    return any(c.get('custom_id') == custom_id for row in message.get('components') or [] for c in row.get('components') or [])


# 명령어 — 치면 worker.js 가 바로 답한다
LIST = {'name': '목록', 'description': '지금 걸린 포스터를 나에게만 보여 줘요', 'options': []}
STAFF_COMMANDS = [LIST]                                    # 스태프 채널이 있는 서버
DM_COMMANDS = [                                            # 봇과의 DM (지우기는 worker.js 가 월드 주인인지 본다)
    {'name': '제거', 'description': '걸려 있는 포스터를 지워요 (월드 주인만)', 'contexts': [1], 'options': [
        {'type': 3, 'name': '번호', 'description': '지울 포스터 번호 (예: 7번)', 'required': True, 'autocomplete': True}]},
    {**LIST, 'contexts': [1]},
]


def commands(ch):
    """명령어가 없거나 바뀌었으면 디스코드에 올린다"""
    def core(c):
        return c['name'], c.get('description'), c.get('contexts') or [], [(o['type'], o['name'], o.get('description'), o.get('required', False), o.get('autocomplete', False)) for o in c.get('options') or []]
    app, guild = ch.call('GET', '/applications/@me')['id'], ch.call('GET', '/channels/' + ch.channel)['guild_id']
    for path, want in (('/applications/%s/guilds/%s/commands' % (app, guild), STAFF_COMMANDS), ('/applications/%s/commands' % app, DM_COMMANDS)):
        if sorted(map(core, ch.call('GET', path))) != sorted(map(core, want)):
            ch.call('PUT', path, want)
            print('명령어 %d 개를 올림' % len(want))


def take_down(m, rows, remove):
    """지우기 하나. 그 사이 그 자리가 다른 포스터로 바뀌었으면 안 지운다"""
    at, name, who = NUMBER.search(m['content']), POSTER.search(m['content']), REMOVER.search(m['content'])
    out = {'글': m['id'], '사람': who.group(1) if who else '', '뒤': False}
    if not at or not name:
        return {**out, '지움': '## ⚠️ 지우지 못했어요 (번호를 찾지 못함)'}
    n = int(at.group(1))
    key, value = ('칸', int(at.group(2))) if at.group(2) else ('번호', n)
    row = next((r for r in rows if r[key] == value), None)
    if row and (row['이름'].strip() or '(제목 없음)') != name.group(1).strip():
        return {**out, '지움': '## ⚠️ 지우지 않았어요 (그 사이 %d번이 다른 포스터로 바뀜)' % n}
    if row:
        out['뒤'] = any(row['번호'] < r['번호'] < WANTED for r in rows)
        remove(row['칸'], rows)
        print('%02d 번 지움' % n)
    return {**out, '지움': '## ✅ %d번을 지웠어요' % n}


def hang_approved(ch, rows, hang, remove):
    """승인된 신청을 걸고 지우라고 한 것을 지운다 (지우고 번호를 당긴 다음 맨 뒤에 건다). hang(글, 제목) → (번호, 까닭, 다시 해 볼 만한가) · 지금 못 받으면 None"""
    mine = ch.mine()
    done = [take_down(m, rows, remove) for m in mine if m['content'].startswith(REMOVING)]
    renumber(rows)                                           # 다 지운 다음에 한꺼번에 당긴다 — 지우는 동안은 글에 적힌 번호 그대로
    for m in mine:
        if not m['content'].startswith(APPROVED):
            continue
        title, who = TITLE.search(m['content']), PERSON.search(m['content'])
        result = hang(m, title.group(1).strip()) if title else (None, '제목을 찾지 못함', False)
        if result is None:
            continue
        n, why, again = result
        done.append({'글': m['id'], '사람': who.group(1) if who else '', '제목': title.group(1).strip() if title else '', '번호': n, '까닭': why, '다시': again})
    if done:
        print('승인된 신청과 지우기 %d 개 · 걸림 %d 개' % (len(done), sum(d.get('번호') is not None for d in done)))
        write(DONE, json.dumps(done, ensure_ascii=False).encode())


def restate(content, head, more='', drop='⚠️'):
    """첫 줄 (상태) 을 바꾸고 옛 알림 줄은 뺀다 (worker.js 의 restate 와 같은 일)"""
    lines = [head] + [l for l in content.split('\n')[1:] if not l.startswith(drop)] + [more]
    return '\n'.join(l for l in lines if l)[:2000]


def rewrite(ch, m, text, components=None):
    """글을 고친다. 오래된 글이라 못 고치면 새로 올리고 옛 글을 지운다 — 그대로 두면 같은 일을 1 분마다 되풀이한다"""
    try:
        ch.edit(m['id'], text, components=components)
    except urllib.error.HTTPError as e:
        if e.code != 429:
            raise
        a = next(iter(m.get('attachments') or []), None)
        ch.send(text, (a['filename'], fetch(a['url'], {}, 50 * 1024 * 1024)) if a else None, components=components)
        ch.delete(m['id'])


def finish(ch):
    """건 결과를 신청 글에 적고 신청자에게 DM 으로 알린다"""
    if not os.path.exists(DONE):
        return
    done = json.loads(read(DONE))
    os.remove(DONE)
    for d in done:
        try:
            m = ch.get(d['글'])
            if m is None:
                continue
            if '지움' in d:
                more = '10분쯤 뒤 월드에 반영돼요.' + (' 뒤 번호는 한 칸씩 당겨졌어요.' if d['뒤'] else '') if '✅' in d['지움'] else ''
                name = POSTER.search(m['content'])
                rewrite(ch, m, restate(NUMBER.sub('', m['content']), d['지움'], more))
                try:
                    if d['사람']:
                        ch.dm(d['사람'], d['지움'].replace('## ', '') + (' — **%s**' % name.group(1) if name else '') + ('\n' + more if more else ''))
                except urllib.error.HTTPError as e:
                    warn('지운 것을 DM 으로 못 알림 (%d)' % e.code)
                continue
            if d['다시']:
                lines = [l for l in m['content'].split('\n') if not l.startswith('**승인**')]
                rewrite(ch, m, restate('\n'.join(lines), WAITING, '⚠️ %s' % d['까닭']), components=BUTTONS)
                continue
            if d['번호'] is not None:
                head, dm = '## ✅ %d번에 걸렸어요' % d['번호'], '신청하신 **%s** 포스터가 SULP 런던 광장에 걸렸어요! 🎉 월드에는 10분쯤 뒤부터 보여요.' % d['제목']
            else:
                head, dm = '## ⚠️ 걸지 못했어요 (%s)' % d['까닭'], '신청하신 **%s** 포스터를 걸지 못했어요 (%s). 그림을 바꿔 다시 신청해 주세요.' % (d['제목'], d['까닭'])
            told = ''
            try:
                if d['사람']:
                    ch.dm(d['사람'], dm)
            except urllib.error.HTTPError as e:
                told = '(신청한 분이 DM 을 막아 두어 알리지 못했어요)' if e.code == 403 else '(신청한 분에게 알리지 못했어요)'
            rewrite(ch, m, restate(m['content'], head, told), components=[])
        except urllib.error.HTTPError as e:
            warn('신청 글을 못 고침 (%d)' % e.code)
        except OSError:
            warn('신청 글을 못 고침 — 디스코드에 닿지 못함')
        time.sleep(1)
    print('신청 결과 알림 %d 개' % len(done))
