# posters/ + posters.json → p/ (완성 그림) + t/ (월드가 읽는 꼴) + list.txt (월드가 읽는 목록)
#
#   python tools/build.py              바뀐 포스터만 다시 만든다
#   python tools/build.py --redo 7     7 칸 (posters/07.…) 을 억지로 다시 만든다
#   python tools/build.py --site       깃허브 페이지로 내보낼 것만 _site 에 모은다
#
# 이미 있는 p/ 그림은 원본이 그대로면 손대지 않는다 (원본의 지문을 state/build.json 에 적어 둔다).
#   처음 넣은 p/ 그림은 월드에 걸려 있던 것 그대로다. 18 칸은 원본의 QR 이 너무 작아 손으로 또렷하게 다시 그린 판이라
#   --redo 18 을 하면 QR 이 흐려진다.
#
# 판 만들기: 런던 광장 액자는 가로 : 세로 = 0.604 (판 좌표 640 × 1056). 포스터를 자르지 않고 가로 (또는 세로) 에 꽉 차게 넣고,
#   남는 자리는 같은 포스터를 크게 흐리고 어둡게 깐 바탕으로 채운다. 그 판을 정사각 그림에 펴 담으면 액자에서 원래 비율로 보인다.
import argparse
import datetime
import io
import json
import os
import shutil

from PIL import Image, ImageCms, ImageEnhance, ImageFilter, ImageOps

import dxt
from common import (BadImage, FILE_RE, LIST, PAGES, POSTERS, ROOT, STATE, WANTED, WORLD, add_poster, clean, files_of, is_srgb,
                    load_posters, ok_number, open_checked, read, save_posters, sha, warn, write)

W, H = 640, 1056
SIZE = (1024, 1024)
TALL = (1024, 2048)      # posters.json 에 "크게": true — QR 이 작은 포스터는 세로로 두 배 촘촘하게 담아야 읽힌다
QUALITY = 90
SOURCES = os.path.join(STATE, 'build.json')
KST = datetime.timezone(datetime.timedelta(hours=9))


def flat_rgb(im):
    """돌림 · 색 정보 · 비치는 곳을 풀어 보통 RGB 로"""
    icc = im.info.get('icc_profile')
    im = ImageOps.exif_transpose(im)
    if im.mode in ('RGBA', 'LA', 'PA') or 'transparency' in im.info:
        im = im.convert('RGBA')
        if im.getextrema()[3][0] < 255:                      # 비치는 곳은 흰 바탕
            im = Image.alpha_composite(Image.new('RGBA', im.size, 'white'), im)
    if icc and not is_srgb(icc):
        try:
            if im.mode not in ('RGB', 'L', 'CMYK'):
                im = im.convert('RGB')
            return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile('sRGB'), outputMode='RGB')
        except Exception:
            pass                                             # 색 정보가 깨졌으면 그냥 쓴다
    return im.convert('RGB')


def make_board(im, size):
    """포스터 한 장 → 정사각으로 편 완성 그림"""
    fw, fh = size
    sx, sy = fw / W, fh / H                                  # 판 좌표 → 그림 좌표

    def fit(s, least=1):
        return im.resize((max(least, round(im.width * s * sx)), max(least, round(im.height * s * sy))), Image.LANCZOS)

    cover, contain = max(W / im.width, H / im.height), min(W / im.width, H / im.height)
    # 바탕: 판을 덮게 키워 가운데를 자르고 흐리게 · 어둡게 (세로 2048 은 흐림도 세로로 두 배 — 판 위에서 같은 흐림)
    bg = fit(cover)
    l, t = (bg.width - fw) // 2, (bg.height - fh) // 2
    bg = bg.crop((l, t, l + fw, t + fh)).filter(ImageFilter.GaussianBlur((40 * fw / 1024, 40 * fh / 1024)))
    bg = ImageEnhance.Brightness(bg).enhance(0.38)
    # 포스터: 마지막 크기로 한 번에 줄이고 살짝 선명하게
    fg = fit(contain).filter(ImageFilter.UnsharpMask(radius=1.4, percent=55, threshold=2))
    bg.paste(fg, ((fw - fg.width) // 2, (fh - fg.height) // 2))
    return bg


def jpeg(im):
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=QUALITY, subsampling=0, optimize=True)      # 글자와 QR 가장자리 색이 번지지 않게 4:4:4
    return b.getvalue()


def page(n):
    return os.path.join(PAGES, '%02d.jpg' % n)


def world(n):
    return os.path.join(WORLD, '%02d.txt' % n)


def tidy_sources(rows):
    """posters/ 에 새로 올라온 그림을 posters.json 에 맞춘다 (깃허브 웹에서 끌어다 놓은 것)"""
    numbers = set()
    for name in sorted(os.listdir(POSTERS)):
        m = FILE_RE.match(name)
        if m and ok_number(int(m.group(1))):
            numbers.add(int(m.group(1)))
        else:
            warn('posters/ 에 번호가 아닌 파일이 있어 건너뜀 (01 ~ 30 · 99 의 png · jpg · webp 만)')
    by = {r['칸']: r for r in rows}                          # 파일 이름은 보이는 번호가 아니라 칸이다
    for n in sorted(numbers | set(by)):
        names, row = files_of(n), by.get(n)
        if not names:
            if n == WANTED:
                warn('99 칸 원본이 없음 — 걸려 있던 그림을 그대로 둠')
                continue
            rows.remove(row)                                 # 원본을 지우면 그 포스터를 뺀 것
            for f in (page(n), world(n)):
                if os.path.exists(f):
                    os.remove(f)
            print('%02d 칸 뺌 (원본이 지워짐)' % n)
            continue
        fresh = [f for f in names if not row or f != row['원본']]
        if len(names) > 1 and len(fresh) > 1:
            warn('%02d 칸 그림이 여럿 — 하나만 남겨 주세요. 이번에는 그대로 둠' % n)
            continue
        pick = fresh[0] if fresh else names[0]
        try:
            data = clean(read(os.path.join(POSTERS, pick)))
        except BadImage as e:
            warn('%02d 칸 새 그림을 못 씀: %s' % (n, e))
            continue
        for f in names:
            if f != pick:
                os.remove(os.path.join(POSTERS, f))
        name = '%02d.%s' % (n, pick.rsplit('.', 1)[1].lower())
        if name != pick:
            os.replace(os.path.join(POSTERS, pick), os.path.join(POSTERS, name))
        if write(os.path.join(POSTERS, name), data):
            print('%02d 칸 원본의 숨은 정보를 지움' % n)
        if row:
            row['원본'] = name
        else:
            add_poster(rows, {'번호': 0, '이름': '', '켬': True, '원본': name, '칸': n})
            print('%02d 칸 새로 넣음' % n)


def build(redo=()):
    rows = load_posters()
    tidy_sources(rows)
    save_posters(rows)
    old = json.loads(read(SOURCES)) if os.path.exists(SOURCES) else {}
    new, lines = {}, []
    for r in rows:
        n, key, path = r['칸'], '%02d' % r['칸'], page(r['칸'])
        src = os.path.join(POSTERS, r['원본'])
        data = read(src) if os.path.isfile(src) else None
        if data is not None:
            mark = sha(data)
            if n in redo or not os.path.exists(path) or old.get(key) != mark:
                try:
                    im = make_board(flat_rgb(open_checked(data)), TALL if r.get('크게') else SIZE)
                    write(path, jpeg(im))
                    write(world(n), dxt.encode(im))
                    print('%s 칸 만듦 (%d × %d)' % (key, *im.size))
                    new[key] = mark
                except Exception as e:                       # 한 장 때문에 나머지가 모두 멈추지 않게
                    warn('%s 칸을 못 만듦: %s' % (key, e if isinstance(e, BadImage) else type(e).__name__))
            else:
                new[key] = mark
        if key not in new and key in old:
            new[key] = old[key]
        if os.path.exists(path) and not os.path.exists(world(n)):
            with Image.open(path) as im:
                write(world(n), dxt.encode(im))
            print('%s 칸 월드용 만듦' % key)
        if r['켬'] and os.path.exists(path):
            mark = sha(read(path))[:12]
            stamp(n, mark)
            lines.append('%s|%s' % (key, mark))
    write(SOURCES, (json.dumps(dict(sorted(new.items())), indent=2) + '\n').encode())
    write_list(lines)


def stamp(n, mark):
    """월드용 그림 끝에 지문 열두 글자를 붙인다. 깃허브가 옛 그림을 잠깐 더 내줄 때 월드가 알아채고 다시 받게"""
    data = read(world(n))
    if not dxt.size_of(len(data)):
        data = data[:-12]
    assert dxt.size_of(len(data)), '월드용 그림 크기가 이상함: %d 칸 %d' % (n, len(data))
    write(world(n), data + mark.encode('ascii'))


def write_list(lines):
    """첫 줄 = 판 번호 (한국 시각 yyyymmddHHMM). 목록이 그대로면 판 번호도 그대로"""
    was = read(LIST).decode().split('\n') if os.path.exists(LIST) else ['']
    if was[1:] == lines + ['']:
        print('목록 그대로 (%d 장)' % len(lines))
        return
    now = datetime.datetime.now(KST).strftime('%Y%m%d%H%M')
    if now <= was[0]:                                        # 같은 분에 두 번 고쳐도 판 번호는 커진다
        now = (datetime.datetime.strptime(was[0], '%Y%m%d%H%M') + datetime.timedelta(minutes=1)).strftime('%Y%m%d%H%M')
    write(LIST, '\n'.join([now] + lines + ['']).encode())
    print('목록 새로 씀: 판 %s · %d 장' % (now, len(lines)))


def site():
    """내보낼 것만 — 켜진 완성 그림 · 목록 · 훑어보는 쪽 (끈 포스터와 원본은 내보내지 않는다)"""
    out = os.path.join(ROOT, '_site')
    if os.path.exists(out):
        shutil.rmtree(out)
    for d in ('p', 't'):
        os.makedirs(os.path.join(out, d))
    for f in ('index.html', 'list.txt', 'posters.json', '.nojekyll'):
        shutil.copyfile(os.path.join(ROOT, f), os.path.join(out, f))
    for line in read(LIST).decode().split()[1:]:
        n = int(line.split('|')[0])
        shutil.copyfile(page(n), os.path.join(out, 'p', os.path.basename(page(n))))
        shutil.copyfile(world(n), os.path.join(out, 't', os.path.basename(world(n))))
    print('내보낼 것 모음: 그림 %d 장' % len(os.listdir(os.path.join(out, 'p'))))


if __name__ == '__main__':
    a = argparse.ArgumentParser(description='포스터 완성 그림과 목록 만들기')
    a.add_argument('--redo', type=int, nargs='+', default=[], metavar='칸')
    a.add_argument('--site', action='store_true')
    a = a.parse_args()
    site() if a.site else build(a.redo)
