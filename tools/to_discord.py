# 봇을 처음 켰을 때 채널에 등록 방법 안내와 지금 걸린 포스터를 한 번 올린다 (다시 올리려면 state/discord.json 의 '올린 것' 을 지움)
#
# 봇이 쓴 글은 from_discord.py 가 읽지 않으므로 포스터가 두 번 들어가지 않는다.
# 어디까지 올렸는지 적어 두어, 중간에 끊기면 다음 번에 이어서 올린다. 기록에는 이름 · 토큰을 찍지 않는다.
import json
import os
import time
import urllib.error
import urllib.request
import uuid

from common import FIRST, LAST, POSTERS, WANTED, load_posters, read, warn, write
from from_discord import API, OPENER, SEEN

DONE = '올린 것'
GUIDE = """## 📌 월드 포스터 등록 방법
이 채널에 그림을 올리면 런던 광장 포스터 판에 걸려요. 월드를 다시 올릴 필요가 없어요.

**새로 걸기** : 그림을 붙이고 글에 행사 이름만 적기 → 빈 번호에 걸려요
**바꾸기** : 그림을 붙이고 `7번` 이라고 적기 → 7번 그림이 바뀌어요 (`7번 새 이름` 이면 이름도)
**내리기 / 다시 걸기** : 그림 없이 `7 끔` / `7 켬`

• 한 글에 포스터 하나씩 · 번호는 %d ~ %d
• 세로로 긴 그림이 꼭 맞아요 (1024 × 1696 추천) · PNG · JPG · WebP · 20 MB 아래
• QR 은 가로의 1/5 보다 크게
• 30분쯤마다 읽어 가고, 걸리면 이 봇이 답을 달아요. 월드에는 새로 들어온 분부터 보여요
• 올린 그림과 이름은 누구나 볼 수 있는 곳에 공개돼요. 주인에게 허락받은 포스터만 올려 주세요

지금 걸려 있는 포스터는 아래에 있어요.""" % (FIRST, LAST)


def send(token, channel, text, name=None, data=None):
    body = json.dumps({'content': text, 'allowed_mentions': {'parse': []}}, ensure_ascii=False).encode()
    edge = uuid.uuid4().hex
    parts = [(b'name="payload_json"', b'application/json', body)]
    if data is not None:
        kind = {'png': b'image/png', 'jpg': b'image/jpeg', 'webp': b'image/webp'}[name.rsplit('.', 1)[1]]
        parts.append((b'name="files[0]"; filename="' + name.encode() + b'"', kind, data))
    raw = b''.join(b'--%s\r\nContent-Disposition: form-data; %s\r\nContent-Type: %s\r\n\r\n%s\r\n' % (edge.encode(), d, t, b) for d, t, b in parts)
    raw += b'--%s--\r\n' % edge.encode()
    req = urllib.request.Request('%s/channels/%s/messages' % (API, channel), raw, method='POST', headers={
        'Authorization': 'Bot ' + token, 'Content-Type': 'multipart/form-data; boundary=' + edge, 'User-Agent': 'DiscordBot (https://github.com, 1.0)'})
    with OPENER.open(req, timeout=60) as r:
        r.read(1024)


def main():
    token, channel = os.environ.get('DISCORD_BOT_TOKEN', '').strip(), os.environ.get('DISCORD_CHANNEL_ID', '').strip()
    if not token or not channel.isdigit():
        print('디스코드: 아직 안 켬')
        return
    state = json.loads(read(SEEN)) if os.path.exists(SEEN) else {}
    if state.get(DONE) == '모두':
        print('이미 올림')
        return
    done = state.get(DONE) or []
    todo = [('안내', GUIDE, None)] + [(r['번호'], '**%d번** %s%s' % (r['번호'], r['이름'], '' if r['켬'] or r['번호'] == WANTED else ' (내려 둠)'), r['원본'])
                                     for r in load_posters() if r['원본']]
    ok = True
    for key, text, file in todo:
        if key in done:
            continue
        data = None
        if file:
            with open(os.path.join(POSTERS, file), 'rb') as f:
                data = f.read()
        sent = False
        for turn in range(4):
            try:
                send(token, channel, text, file, data)
                sent = True
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and turn < 3:
                    time.sleep(min(60, float(e.headers.get('Retry-After') or 5)))
                    continue
                warn('채널에 못 올림 (%d)%s — 다음 번에 이어서' % (e.code, " — 봇에 '메시지 보내기' 와 '파일 첨부' 권한을 주세요" if e.code == 403 else ''))
                break
            except OSError:
                warn('디스코드에 닿지 못함 — 다음 번에 이어서')
                break
        if not sent:
            ok = False
            break
        done.append(key)
        time.sleep(1.2)
    state[DONE] = '모두' if ok else done
    write(SEEN, (json.dumps(state, ensure_ascii=False) + '\n').encode())
    print('채널에 올린 글 %d 개%s' % (len(done), '' if ok else ' (남음)'))


if __name__ == '__main__':
    main()
