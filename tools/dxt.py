# 그림 → 월드가 그대로 쓰는 압축 그림 (DXT1 · 작은 판 (밉맵) 까지 · 아래 줄부터) — t/07.txt
#
# 월드 안에서 JPG 를 풀면 한 장에 5 MB 를 쓰고 그 순간 화면이 멈칫한다. 그래픽 카드가 바로 읽는 꼴로 미리 만들어 두면
#   한 장 0.7 MB 이고 풀 일이 없다. 이름이 .txt 인 까닭 = 깃허브 페이지가 글 파일만 눌러서 (gzip) 보내 준다 (절반으로 줄어듦). 속은 글이 아니다.
import numpy as np

W = np.array([[1, 0], [0, 1], [2 / 3, 1 / 3], [1 / 3, 2 / 3]])     # 번호 → 두 끝 색의 몫
LUMA = np.sqrt(np.array([0.35, 0.5, 0.15]))                        # 눈에 잘 띄는 색을 더 따짐


def _q565(c):
    """끝 색 (0~255) → 565 번호"""
    r = np.clip(np.rint(c * np.array([31, 63, 31]) / 255), 0, [31, 63, 31]).astype(np.int64)
    return r[:, 0] << 11 | r[:, 1] << 5 | r[:, 2]


def _rgb(q):
    r, g, b = q >> 11 & 31, q >> 5 & 63, q & 31
    return np.stack([r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2], 1).astype(np.float64)


def _pick(px, q0, q1):
    """네 색 가운데 가장 가까운 것 → (번호, 틀림)"""
    ends = np.stack([_rgb(q0), _rgb(q1)], 1)                       # n 2 3
    pal = np.floor(np.einsum('kj,njc->nkc', W, ends) + 1e-6)
    d = (((px[:, :, None] - pal[:, None]) * LUMA) ** 2).sum(3)     # n 16 4
    i = d.argmin(2)
    return i, np.take_along_axis(d, i[:, :, None], 2)[:, :, 0].sum(1)


def blocks(px):
    """n × 16 × 3 (0~255) → n × 8 바이트"""
    n = len(px)
    mean = px.mean(1)
    c = (px - mean[:, None]) * LUMA
    cov = np.einsum('nic,nid->ncd', c, c)
    v = np.ones((n, 3))
    for _ in range(12):                                            # 색이 가장 길게 늘어선 쪽
        v = np.einsum('ncd,nd->nc', cov, v) + 1e-9
        v /= np.linalg.norm(v, axis=1, keepdims=True)
    t = np.einsum('nic,nc->ni', c, v)
    best = None
    for inset in (0.0, 1 / 16):
        lo, hi = t.min(1), t.max(1)
        lo, hi = lo + (hi - lo) * inset, hi - (hi - lo) * inset
        q0, q1 = _q565(mean + v / LUMA * hi[:, None]), _q565(mean + v / LUMA * lo[:, None])
        for step in range(5):
            i, e = _pick(px, q0, q1)
            if best is None:
                best = [e.copy(), q0.copy(), q1.copy(), i.copy()]
            else:
                m = e < best[0]
                for a, b in zip(best, (e, q0, q1, i)):
                    a[m] = b[m]
            if step == 4:
                break
            w = W[i]                                               # 고른 번호로 두 끝을 다시 맞춤 (최소 제곱)
            aa, bb, ab = (w[:, :, 0] ** 2).sum(1), (w[:, :, 1] ** 2).sum(1), (w[:, :, 0] * w[:, :, 1]).sum(1)
            det = aa * bb - ab * ab
            ok = det > 1e-6
            pa, pb = np.einsum('ni,nic->nc', w[:, :, 0], px), np.einsum('ni,nic->nc', w[:, :, 1], px)
            d = np.where(ok, det, 1)[:, None]
            n0, n1 = (pa * bb[:, None] - pb * ab[:, None]) / d, (pb * aa[:, None] - pa * ab[:, None]) / d
            q0, q1 = np.where(ok, _q565(n0), q0), np.where(ok, _q565(n1), q1)
    e, q0, q1, i = best
    # 끝 색을 한 칸씩 흔들어 더 나은 것이 있으면
    for bit in (1 << 11, 1 << 5, 1):
        for which in (0, 1):
            for s in (1, -1):
                f = (q1 if which else q0)
                part = {1 << 11: f >> 11 & 31, 1 << 5: f >> 5 & 63, 1: f & 31}[bit]
                top = 63 if bit == 1 << 5 else 31
                g = np.where((part + s >= 0) & (part + s <= top), f + s * bit, f)
                a, b = (q0, g) if which else (g, q1)
                j, x = _pick(px, a, b)
                m = x < e - 1e-9
                q0, q1, i, e = np.where(m, a, q0), np.where(m, b, q1), np.where(m[:, None], j, i), np.where(m, x, e)
    # 네 색 꼴은 앞 색 번호가 커야 한다
    swap = q0 < q1
    q0, q1 = np.where(swap, q1, q0), np.where(swap, q0, q1)
    i = np.where(swap[:, None], np.array([1, 0, 3, 2])[i], i)
    i[q0 == q1] = 0
    out = np.zeros((n, 2), '<u4')
    out[:, 0] = q0 | q1 << 16
    out[:, 1] = (i.astype(np.uint64) << (np.arange(16, dtype=np.uint64) * 2)).sum(1).astype('<u4')
    return out.tobytes()


def _cut(a):
    h, w = a.shape[:2]
    if h % 4 or w % 4:
        a = np.pad(a, ((0, -h % 4), (0, -w % 4), (0, 0)), mode='wrap' if min(h, w) < 1 else 'edge')
        h, w = a.shape[:2]
    return a.reshape(h // 4, 4, w // 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 3)


def encode(im):
    """PIL RGB 그림 (가로 세로 2 의 거듭제곱) → 바이트"""
    a = np.asarray(im.convert('RGB'), np.float64)[::-1]            # 유니티는 아래 줄부터
    out = []
    while True:
        out.append(blocks(_cut(a)))
        h, w = a.shape[:2]
        if h == 1 and w == 1:
            return b''.join(out)
        s = a / 255                                                # 반으로 줄이기는 빛의 양으로 (글자가 어두워지지 않게)
        s = np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4)
        if h > 1:
            s = (s[0::2] + s[1::2]) / 2
        if w > 1:
            s = (s[:, 0::2] + s[:, 1::2]) / 2
        a = np.where(s <= 0.0031308, s * 12.92, 1.055 * s ** (1 / 2.4) - 0.055) * 255


def size_of(n):
    """바이트 수 → (가로, 세로)"""
    for h in (1024, 2048):
        k, a, b = 0, 1024, h
        while True:
            k += ((a + 3) // 4) * ((b + 3) // 4) * 8
            if a == 1 and b == 1:
                break
            a, b = max(1, a // 2), max(1, b // 2)
        if k == n:
            return 1024, h


def decode(data, w, h):
    """맨 큰 판만 다시 그림으로 (검사용 · 위 줄부터)"""
    b = np.frombuffer(data, '<u4', w * h // 8).reshape(-1, 2).astype(np.int64)
    q0, q1 = b[:, 0] & 65535, b[:, 0] >> 16
    ends = np.stack([_rgb(q0), _rgb(q1)], 1)
    pal = np.floor(np.einsum('kj,njc->nkc', W, ends) + 1e-6)
    i = b[:, 1:2] >> np.arange(16) * 2 & 3
    px = np.take_along_axis(pal, i[:, :, None], 1)
    return px.reshape(h // 4, w // 4, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(h, w, 3)[::-1].astype(np.uint8)
