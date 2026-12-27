# 디스코드와 말하는 곳 — 읽기 · 쓰기 · 고치기 · 지우기 (from_discord.py · answer.py · board.py 가 함께 씀)
#
# 오류 글에 주소나 글 내용이 섞여 기록에 남지 않게, 부르는 쪽은 번호 (e.code) 만 찍는다.
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = 'https://discord.com/api/v10'
AGENT = 'DiscordBot (https://github.com, 1.0)'
KIND = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                                          # 토큰이나 요청이 다른 곳으로 넘어가지 않게


OPENER = urllib.request.build_opener(NoRedirect)


def fetch(url, headers, limit):
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, **headers})
    with OPENER.open(req, timeout=30) as r:
        return r.read(limit + 1)


class Channel:
    """채널 하나. 너무 자주 물어봤다고 하면 (429) 기다렸다 다시 한다
    올린 지 1 시간이 넘은 글은 한 시간에 몇 번밖에 못 고친다 (429 · 30046). 이것은 기다려도 소용없어 바로 알린다 — 부르는 쪽이 새로 올린다"""

    def __init__(self, token, channel):
        self.token, self.channel = token, channel

    def call(self, method, path, body=None, file=None):
        headers = {'Authorization': 'Bot ' + self.token, 'User-Agent': AGENT}
        data = None
        if file:                                             # (파일 이름, 알맹이)
            edge = uuid.uuid4().hex
            parts = [('name="payload_json"', 'application/json', json.dumps(body, ensure_ascii=False).encode()),
                     ('name="files[0]"; filename="%s"' % file[0], KIND.get(file[0].rsplit('.', 1)[-1].lower(), 'image/jpeg'), file[1])]
            data = b''.join(('--%s\r\nContent-Disposition: form-data; %s\r\nContent-Type: %s\r\n\r\n' % (edge, d, t)).encode() + b + b'\r\n'
                            for d, t, b in parts) + ('--%s--\r\n' % edge).encode()
            headers['Content-Type'] = 'multipart/form-data; boundary=' + edge
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode()
            headers['Content-Type'] = 'application/json'
        for turn in range(4):
            req = urllib.request.Request(API + path, data, method=method, headers=headers)
            try:
                with OPENER.open(req, timeout=60) as r:
                    raw = r.read(50 * 1024 * 1024)
                return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                if e.code != 429 or turn == 3 or b'30046' in e.read(2000):
                    raise
                time.sleep(min(60, float(e.headers.get('Retry-After') or 5)))

    def me(self):
        return self.call('GET', '/users/@me')['id']

    def page(self, **q):
        return self.call('GET', '/channels/%s/messages?%s' % (self.channel, urllib.parse.urlencode({'limit': 100, **q})))

    def get(self, message):
        """글 하나. 지워졌으면 None"""
        try:
            return self.call('GET', '/channels/%s/messages/%s' % (self.channel, message))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def mine(self):
        """이 봇이 쓴 글 (오래된 차례로, 채널의 마지막 2000 글 안에서)"""
        me, out, before = self.me(), [], {}
        for _ in range(20):
            page = self.page(**before)
            out += [m for m in page if m['author']['id'] == me]
            if len(page) < 100:
                break
            before = {'before': min(page, key=lambda m: int(m['id']))['id']}
        return sorted(out, key=lambda m: int(m['id']))

    def dm(self, person, text):
        room = self.call('POST', '/users/@me/channels', {'recipient_id': person})['id']
        self.call('POST', '/channels/%s/messages' % room, {'content': text, 'allowed_mentions': {'parse': []}})

    def send(self, text, file=None, reply=None, components=None, quiet=False):
        body = {'content': text, 'allowed_mentions': {'parse': [], 'replied_user': False}}
        if quiet:                                            # 알림 소리 없이
            body['flags'] = 4096
        if reply:
            body['message_reference'] = {'message_id': reply, 'fail_if_not_exists': False}
        if components:
            body['components'] = components
        return self.call('POST', '/channels/%s/messages' % self.channel, body, file)

    def edit(self, message, text, file=None, components=None):
        body = {'content': text, 'allowed_mentions': {'parse': []}}
        if file:                                             # 옛 그림을 치우고 새 그림 하나만
            body['attachments'] = [{'id': 0, 'filename': file[0]}]
        if components is not None:                           # 빈 목록 = 단추를 뗀다
            body['components'] = components
        return self.call('PATCH', '/channels/%s/messages/%s' % (self.channel, message), body, file)

    def delete(self, message):
        try:
            self.call('DELETE', '/channels/%s/messages/%s' % (self.channel, message))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise


def from_env(name='DISCORD_CHANNEL_ID'):
    """환경 변수에서 채널을 만든다. 안 켜져 있으면 None"""
    token, channel = os.environ.get('DISCORD_BOT_TOKEN', '').strip(), os.environ.get(name, '').strip()
    return Channel(token, channel) if token and channel.isdigit() else None
