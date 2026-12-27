# from_discord.py 가 한 일을 그 글에 답으로 단다 (바뀐 것이 저장소에 올라간 뒤에 돈다)
#
# 답을 못 달아도 포스터는 이미 바뀌어 있으므로 알리기만 하고 넘어간다. 기록에는 글 내용 · 토큰을 찍지 않는다.
import json
import os
import time
import urllib.error

import applications
from common import read, warn
from discord_api import from_env
from from_discord import ANSWERS

MARK = {True: '✅ ', False: '⚠️ ', None: 'ℹ️ ', '제목': '✏️ '}
WAIT = ' 10분쯤 뒤 월드에 반영돼요.'


def main():
    ch = from_env()
    if ch:
        applications.finish(ch)
    if not ch or not os.path.exists(ANSWERS):
        print('달 답이 없음')
        return
    answers = json.loads(read(ANSWERS))
    os.remove(ANSWERS)
    groups = {}                                              # 글 하나에 답 하나
    for a in answers:
        groups.setdefault(a['글'], []).append(a)
    done = 0
    for message, list_ in groups.items():
        lines = [MARK[a['됨']] + a['말'] for a in list_]
        if any(a['월드'] for a in list_):
            lines[-1] += WAIT
        try:
            ch.send('\n'.join(lines)[:1900], reply=message)
            done += 1
        except urllib.error.HTTPError as e:
            warn('답을 못 달았음 (%d)%s' % (e.code, " — 봇에 '메시지 보내기' 권한을 주세요" if e.code == 403 else ''))
            if e.code in (401, 403, 404):
                return
        except OSError:
            warn('답을 못 달았음 — 디스코드에 닿지 못함')
        time.sleep(1)
    print('답 %d 개' % done)


if __name__ == '__main__':
    main()
