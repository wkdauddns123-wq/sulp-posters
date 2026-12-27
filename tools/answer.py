# from_discord.py 가 한 일을 그 글에 답으로 단다 (바뀐 것이 저장소에 올라간 뒤에 돈다)
#
# 답을 못 달아도 포스터는 이미 바뀌어 있으므로 알리기만 하고 넘어간다. 기록에는 글 내용 · 토큰을 찍지 않는다.
import json
import os
import time
import urllib.error
import urllib.request

from common import warn
from from_discord import ANSWERS, API, OPENER

MARK = {True: '✅ ', False: '⚠️ ', None: 'ℹ️ '}
WAIT = ' 10분쯤 뒤 월드에 새로 들어온 분부터 보여요.'


def post(token, channel, message, text):
    body = {'content': text, 'message_reference': {'message_id': message, 'fail_if_not_exists': False},
            'allowed_mentions': {'parse': [], 'replied_user': False}}
    req = urllib.request.Request('%s/channels/%s/messages' % (API, channel), json.dumps(body).encode(), method='POST', headers={
        'Authorization': 'Bot ' + token, 'Content-Type': 'application/json', 'User-Agent': 'DiscordBot (https://github.com, 1.0)'})
    with OPENER.open(req, timeout=30) as r:
        r.read(1024)


def main():
    if not os.path.exists(ANSWERS):
        print('달 답이 없음')
        return
    token, channel = os.environ.get('DISCORD_BOT_TOKEN', '').strip(), os.environ.get('DISCORD_CHANNEL_ID', '').strip()
    with open(ANSWERS, encoding='utf-8') as f:
        answers = json.load(f)
    os.remove(ANSWERS)
    groups = {}                                              # 글 하나에 답 하나
    for a in answers:
        groups.setdefault(a['글'], []).append(a)
    done = 0
    for message, list_ in groups.items():
        lines = [MARK[a['됨']] + a['말'] for a in list_]
        if any(a['됨'] for a in list_):
            lines[-1] += WAIT
        for turn in range(3):
            try:
                post(token, channel, message, '\n'.join(lines)[:1900])
                done += 1
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and turn < 2:
                    time.sleep(min(30, float(e.headers.get('Retry-After') or 5)))
                    continue
                warn('답을 못 달았음 (%d)%s' % (e.code, " — 봇에 '메시지 보내기' 권한을 주세요" if e.code == 403 else ''))
                if e.code in (401, 403, 404):
                    return
                break
            except OSError:
                warn('답을 못 달았음 — 디스코드에 닿지 못함')
                break
        time.sleep(0.4)
    print('답 %d 개' % done)


if __name__ == '__main__':
    main()
