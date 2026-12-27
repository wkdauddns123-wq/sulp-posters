# build.py 와 from_discord.py 가 함께 쓰는 것 — 폴더 자리 · posters.json 읽고 쓰기 · 그림 확인 · 숨은 정보 지우기
import hashlib
import io
import json
import os
import re
import struct
import sys
import zlib

from PIL import Image, ImageCms

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, 'reconfigure'):
        _s.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTERS = os.path.join(ROOT, 'posters')
PAGES = os.path.join(ROOT, 'p')
WORLD = os.path.join(ROOT, 't')          # 월드가 읽는 꼴 (dxt.py)
STATE = os.path.join(ROOT, 'state')
JSON = os.path.join(ROOT, 'posters.json')
LIST = os.path.join(ROOT, 'list.txt')

FIRST, LAST = 1, 30          # 월드가 아는 칸 (주소가 월드에 박혀 있어 늘리려면 월드를 다시 올려야 한다)
WANTED = 99                  # '포스터 모집 중' — 늘 맨 끝, 끄지 않는다
MAX_BYTES = 20 * 1024 * 1024
MAX_SIDE = 8192
MAX_RATIO = 6                # 이보다 길쭉하면 판을 덮는 바탕을 만들 때 그림이 터무니없이 커진다
EXT_OF = {'PNG': 'png', 'JPEG': 'jpg', 'WEBP': 'webp'}      # 받는 형식
FILE_RE = re.compile(r'^(\d{1,2})\.(png|jpg|jpeg|webp)$', re.I)


class BadImage(Exception):
    """쓸 수 없는 그림 (까닭을 글로 담음)"""


def ok_number(n):
    return FIRST <= n <= LAST or n == WANTED


def warn(text):
    # 깃허브 액션에서는 노란 알림으로 보인다
    print(('::warning::' if os.environ.get('GITHUB_ACTIONS') else '주의: ') + text)


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def write(path, data):
    """내용이 다를 때만 쓴다. 쓰다 끊겨도 옛 파일이 남게 옆에 쓴 뒤 바꾼다"""
    if os.path.exists(path) and read(path) == data:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'wb') as f:
        f.write(data)
    os.replace(path + '.tmp', path)
    return True


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ── posters.json ──────────────────────────────────────────────
def load_posters():
    """[{번호, 이름, 켬, 원본, 칸, (크게)}] — 적힌 차례 그대로, 모집 중은 맨 끝으로
    번호 = 사람에게 보이는 번호. 적힌 차례대로 1 부터 빈칸 없이 (하나를 지우면 뒤가 당겨진다)
    칸   = 그림 파일과 월드 주소의 번호 (posters/07.png · t/07.txt). 걸려 있는 동안 안 바뀐다 — 번호가 당겨져도 월드가 그림을 다시 받지 않게"""
    try:
        rows = json.loads(read(JSON).decode('utf-8-sig'))['포스터']
    except ValueError as e:
        raise SystemExit('posters.json 의 글이 깨졌습니다 (쉼표 · 따옴표를 봐 주세요): %s' % e)
    except (KeyError, TypeError):
        raise SystemExit('posters.json 에 "포스터" 목록이 없습니다')
    out, seen = [], set()
    for r in rows:
        n = r.get('칸', r.get('번호')) if isinstance(r, dict) else None      # 칸이 없으면 번호가 곧 칸 (예전에 적은 것)
        if type(n) is not int or not ok_number(n):
            raise SystemExit('posters.json: 칸은 %d ~ %d 또는 %d 이어야 합니다' % (FIRST, LAST, WANTED))
        if type(r.get('켬', True)) is not bool:
            raise SystemExit('posters.json: 칸 %d 의 "켬" 은 true 나 false 여야 합니다' % n)
        if n in seen:
            raise SystemExit('posters.json: 칸 %d 이 두 번 있습니다' % n)
        seen.add(n)
        row = {'번호': n, '이름': str(r.get('이름', '')), '켬': r.get('켬', True) or n == WANTED, '원본': str(r.get('원본', '')), '칸': n}
        if r.get('크게') is True:
            row['크게'] = True
        out.append(row)
    out.sort(key=lambda r: r['칸'] == WANTED)
    renumber(out)
    return out


def renumber(rows):
    """번호를 차례대로 1, 2, 3 … 으로 다시 매긴다 (모집 중은 늘 99)"""
    n = FIRST
    for r in rows:
        r['번호'] = WANTED if r['칸'] == WANTED else n
        n += r['칸'] != WANTED


def save_posters(rows):
    rows = sorted(rows, key=lambda r: r['칸'] == WANTED)
    renumber(rows)
    body = ',\n'.join('    ' + json.dumps(r, ensure_ascii=False) for r in rows)
    return write(JSON, ('{\n  "포스터": [\n%s\n  ]\n}\n' % body).encode('utf-8'))


def add_poster(rows, row):
    """새 포스터는 '모집 중' 바로 앞에 — 맨 뒤 번호가 된다"""
    at = next((i for i, r in enumerate(rows) if r['칸'] == WANTED), len(rows))
    rows.insert(at, row)
    renumber(rows)


def files_of(n):
    """posters/ 안에서 n 칸의 그림 파일들 (7.png · 07.PNG 도 7 칸으로 본다)"""
    out = []
    for name in sorted(os.listdir(POSTERS)):
        m = FILE_RE.match(name)
        if m and int(m.group(1)) == n:
            out.append(name)
    return out


# ── 그림 확인 ─────────────────────────────────────────────────
def open_checked(data):
    """받는 형식 · 크기인지 보고 다 읽은 그림을 준다. 아니면 BadImage"""
    if len(data) > MAX_BYTES:
        raise BadImage('20 MB 를 넘음')
    try:
        im = Image.open(io.BytesIO(data), formats=list(EXT_OF))      # 여기서는 머리말만 읽는다
        if max(im.size) > MAX_SIDE:
            raise BadImage('%d px 를 넘음' % MAX_SIDE)
        if max(im.size) > MAX_RATIO * min(im.size):
            raise BadImage('너무 길쭉한 그림')
        im.load()
    except BadImage:
        raise
    except Exception:
        raise BadImage('PNG · JPG · WebP 로 열리지 않음')
    return im


def kind_of(im):
    """그림 형식. 휴대폰 사진에 흔한 겹그림 JPG (MPO) 도 JPEG 로 본다 — 숨은 정보를 지울 때 첫 그림만 남는다"""
    return 'JPEG' if im.format == 'MPO' else im.format


# ── 숨은 정보 지우기 (화소는 그대로) ───────────────────────────
def is_srgb(icc):
    try:
        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc)))
        return name.strip().lower().startswith('srgb')
    except Exception:
        return False


def _orientation(im):
    try:
        o = im.getexif().get(0x0112, 1)
    except Exception:
        return 1
    return o if o in range(2, 9) else 1


def _clean_png(b, keep_icc, exif):
    keep = {b'IHDR', b'PLTE', b'tRNS', b'sRGB', b'gAMA', b'cHRM', b'sBIT', b'IDAT', b'IEND'} | ({b'iCCP'} if keep_icc else set())
    out, p = [b[:8]], 8
    while p < len(b):
        n = struct.unpack('>I', b[p:p + 4])[0]
        t = b[p + 4:p + 8]
        if t in keep:
            out.append(b[p:p + 12 + n])
        if t == b'IHDR' and exif:
            c = b'eXIf' + exif
            out.append(struct.pack('>I', len(exif)) + c + struct.pack('>I', zlib.crc32(c)))
        p += 12 + n
        if t == b'IEND':
            break
    return b''.join(out)


def _clean_webp(b, keep_icc, exif):
    keep = {b'VP8X', b'VP8 ', b'VP8L', b'ALPH', b'ANIM', b'ANMF'} | ({b'ICCP'} if keep_icc else set())
    end = min(len(b), 8 + struct.unpack('<I', b[4:8])[0])
    out, p = [], 12
    while p + 8 <= end:
        t, n = b[p:p + 4], struct.unpack('<I', b[p + 4:p + 8])[0]
        body = b[p + 8:p + 8 + n]
        if t == b'VP8X':
            flags = body[0] & ~(0x20 | 0x08 | 0x04)          # ICC · EXIF · XMP 표시
            body = bytes([flags | (0x20 if keep_icc else 0) | (0x08 if exif else 0)]) + body[1:]
        if t in keep:
            out.append(t + struct.pack('<I', n) + body + b'\0' * (n & 1))
        p += 8 + n + (n & 1)
    if exif and out and out[0][:4] == b'VP8X':
        out.append(b'EXIF' + struct.pack('<I', len(exif)) + exif + b'\0' * (len(exif) & 1))
    body = b'WEBP' + b''.join(out)
    return b'RIFF' + struct.pack('<I', len(body)) + body


def _clean_jpeg(b, keep_icc, exif):
    app1 = b'Exif\0\0' + exif if exif else b''
    out, p = [b'\xff\xd8'], 2
    if app1:
        out.append(b'\xff\xe1' + struct.pack('>H', len(app1) + 2) + app1)
    while p < len(b):
        if b[p] != 0xFF:
            raise BadImage('JPG 짜임이 이상함')
        while b[p + 1] == 0xFF:                               # 채움 글자
            p += 1
        m = b[p + 1]
        if m == 0xD9:
            break
        n = struct.unpack('>H', b[p + 2:p + 4])[0]
        seg = b[p:p + 2 + n]
        p += 2 + n
        body = seg[4:]
        drop = m == 0xFE or 0xE1 <= m <= 0xEF
        if m == 0xE0 and not body.startswith(b'JFIF'):
            drop = True
        if m == 0xEE and body.startswith(b'Adobe'):           # 색 뒤집힘을 알려 주는 값이라 남긴다
            drop = False
        if m == 0xE2 and body.startswith(b'ICC_PROFILE') and keep_icc:
            drop = False
        if not drop:
            out.append(seg)
        if m == 0xDA:                                         # 그림 알맹이 — 다음 표시까지 그대로
            q = p
            while True:
                q = b.find(b'\xff', q)
                if q < 0 or q + 1 >= len(b):
                    q = len(b)
                    break
                if b[q + 1] == 0 or 0xD0 <= b[q + 1] <= 0xD7:
                    q += 2
                    continue
                break
            out.append(b[p:q])
            p = q
    return b''.join(out) + b'\xff\xd9'


def clean(data):
    """찍은 곳 · 기기 · 글 같은 숨은 정보를 지운 그림. 화소가 하나라도 달라지면 BadImage.
    사진 돌림 값과 (sRGB 가 아닌) 색 정보만 남긴다 — 없으면 그림이 달라 보인다"""
    im = open_checked(data)
    icc = im.info.get('icc_profile')
    keep_icc = bool(icc) and not is_srgb(icc)
    o = _orientation(im)
    exif = b'' if o == 1 else b'II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0' + struct.pack('<HHI', o, 0, 0)
    fn = {'PNG': _clean_png, 'WEBP': _clean_webp, 'JPEG': _clean_jpeg}[kind_of(im)]
    try:
        new = fn(data, keep_icc, exif)
        im2 = open_checked(new)
    except (BadImage, struct.error, IndexError):
        raise BadImage('숨은 정보를 지우지 못함')
    if (im.mode, im.size, im.tobytes()) != (im2.mode, im2.size, im2.tobytes()) or _orientation(im2) != o:
        raise BadImage('숨은 정보를 지우니 그림이 달라짐')
    return new
