// 포스터 신청 버튼에 답하는 작은 프로그램 (클라우드플레어 Workers 에 올림)
//
//   [포스터 신청 시작하기] → 신청 창 (제목 · 그림 · 남길 말) → 스태프 채널에 신청 글 + [승인] [거절]
//   [승인]  → 신청 글을 '승인함' 으로 바꾸고 깃허브를 깨움 → tools/from_discord.py 가 맨 뒤 번호로 걸고 신청자에게 알림
//   [거절]  → 까닭을 적는 창 → 신청 글을 '거절함' 으로 바꾸고 신청자에게 알림
//   [지금 반영하기] → 깃허브를 깨움
//   /제거      → 봇과의 DM 에서 월드 주인만. 번호를 고르고 [지우기] 를 눌러야 스태프 채널에 '지우는 중' 글이 올라가고, tools/from_discord.py 가 지운 뒤 DM 으로 알림
//   /목록      → 친 사람에게만 목록을 보여 줌
//   1 분마다 → 스태프 채널에 새 글이나 승인된 신청이 있으면 깃허브를 깨움 (깃허브 시간표가 안 도는 날에도 저절로 걸리게)
//
// 따로 저장하는 것은 없다. 신청은 스태프 채널의 글로만 남는다.
// 비밀 값 (Settings → Variables and Secrets): DISCORD_BOT_TOKEN · GITHUB_TOKEN (이 저장소의 Actions 쓰기만) · STAFF_CHANNEL (채널 번호)
const PUBLIC_KEY = 'd350c18aadeb5667949241459db76fe176ac6ade4c840203a8e37df2d2c5d020';                          // 디스코드가 보낸 것인지 확인하는 공개 열쇠 (비밀이 아님)
const REPO = 'wkdauddns123-wq/sulp-posters';
const API = 'https://discord.com/api/v10';

// 신청 글의 첫 줄 = 지금 상태 (tools/applications.py 와 같아야 한다)
const WAITING = '## 📮 포스터 신청';
const APPROVED = '## ⏳ 승인함 · 곧 걸려요';
const REJECTED = '## 🚫 거절함';
const REMOVING = '## 🧹 지우는 중 · 1분쯤 걸려요';

const MAX_BYTES = 10 * 1024 * 1024 - 64 * 1024;               // 봇이 올릴 수 있는 크기가 10 MB
const MAX_SIDE = 8192;
const MAX_RATIO = 6;
const MAX_BODY = 200 * 1024;
const MAX_WAITING = 3;                                        // 한 사람이 한꺼번에 기다리게 할 수 있는 신청 수
const MAX_ALL = 30;                                           // 모두 합쳐 이만큼 밀리면 새 신청을 잠시 안 받음
const HOSTS = ['cdn.discordapp.com', 'media.discordapp.net'];

const text = new TextEncoder();
const bytes = hex => new Uint8Array(hex.match(/../g).map(h => parseInt(h, 16)));
const reply = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json; charset=utf-8' } });
const quiet = { parse: [] };
const whisper = content => ({ type: 4, data: { content, flags: 64, allowed_mentions: quiet } });          // 누른 사람에게만 보이는 답

/** 부르기 · 주소 · 줄바꿈 · 꾸밈 글자를 뺀 한 줄. links = 주소는 남긴다 (글자 뒤에 숨긴 주소는 못 쓰게 [ ] 를 뺀다) */
function tidy(s, max, links) {
  s = String(s || '').replace(links ? /<@?[^>]*>|[@|<>`*[\]]/g : /<[^>]*>|https?:\/\/\S+|[@|<>`*]/g, ' ').replace(/[\p{C}\p{Zl}\p{Zp}]/gu, ' ');
  return Array.from(s.split(/\s+/).filter(Boolean).join(' ')).slice(0, max).join('').trim();
}

/** 디스코드가 보낸 것이 맞는가 (아니면 401 을 준다 — 디스코드가 가끔 일부러 틀린 서명을 보내 확인한다) */
async function genuine(request, body, env) {
  const sign = request.headers.get('X-Signature-Ed25519') || '', at = request.headers.get('X-Signature-Timestamp') || '';
  if (!/^[0-9a-f]{128}$/i.test(sign) || !/^\d+$/.test(at) || Math.abs(Date.now() / 1000 - at) > 300) return false;
  const key = await crypto.subtle.importKey('raw', bytes(env.PUBLIC_KEY || PUBLIC_KEY), { name: 'Ed25519' }, false, ['verify']);
  return crypto.subtle.verify({ name: 'Ed25519' }, key, bytes(sign), text.encode(at + body));
}

const pause = ms => new Promise(r => setTimeout(r, ms));

async function discord(env, method, path, body, ms = 8000) {
  const r = await fetch(API + path, {
    method, body: body && JSON.stringify(body), signal: AbortSignal.timeout(ms),
    headers: { Authorization: 'Bot ' + env.DISCORD_BOT_TOKEN, 'Content-Type': 'application/json', 'User-Agent': 'DiscordBot (https://github.com, 1.0)' },
  });
  if (!r.ok) throw new Error('디스코드 ' + r.status);
  return r.status === 204 ? null : r.json();
}

/** 단추를 누른 자리에 뒤늦게 답한다. 첫 답이 아직 디스코드에 닿기 전이면 404 가 오므로 조금 뒤 다시 한다 */
async function tell(i, method, path, data) {
  for (let turn = 0; turn < 4; turn++) {
    const r = await fetch(`${API}/webhooks/${i.application_id}/${i.token}${path}`, {
      method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...data, allowed_mentions: quiet }), signal: AbortSignal.timeout(8000),
    }).catch(() => null);
    if (r && r.status !== 404) return;
    await pause(700);
  }
}

/** 깃허브의 포스터 작업을 돌린다. 못 돌리면 까닭을 돌려준다 */
async function wake(env) {
  try {
    const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/posters.yml/dispatches`, {
      method: 'POST', body: JSON.stringify({ ref: 'main', inputs: { quiet: 'true' } }), signal: AbortSignal.timeout(2000),
      headers: { Authorization: 'Bearer ' + env.GITHUB_TOKEN, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'sulp-posters' },
    });
    if (r.ok) return '';
    console.log('깃허브를 못 깨움', r.status);
    return r.status === 401 || r.status === 403 ? '깃허브 열쇠가 끝났거나 권한이 없어요' : '깃허브가 답을 거절했어요 (' + r.status + ')';
  } catch (e) {
    console.log('깃허브를 못 깨움', e.name);
    return '깃허브에 닿지 못했어요';
  }
}

const label = (name, description, component) => ({ type: 18, label: name, description, component });

const APPLY = {
  type: 9,
  data: {
    custom_id: 'apply', title: '포스터 신청',
    components: [
      label('행사 이름 (포스터 제목)', '40자까지', { type: 4, custom_id: 'title', style: 1, min_length: 2, max_length: 40, placeholder: '예: 겨울 파티', required: true }),
      label('포스터 그림', '세로로 긴 그림 · PNG JPG WebP · 10 MB 아래. 승인되면 누구나 볼 수 있게 공개돼요', {
        type: 19, custom_id: 'file', min_values: 1, max_values: 1, required: true, file_types: ['.png', '.jpg', '.jpeg', '.webp'],
      }),
      label('스태프에게 남길 말', '행사 날짜나 링크 등 (안 적어도 돼요)', { type: 4, custom_id: 'memo', style: 2, max_length: 300, required: false }),
    ],
  },
};
const REJECT = {
  type: 9,
  data: {
    custom_id: 'reject', title: '신청 거절',
    components: [label('까닭', '적으면 신청한 분에게 같이 전해져요 (안 적어도 돼요)', { type: 4, custom_id: 'why', style: 2, max_length: 300, required: false })],
  },
};
const BUTTONS = [{
  type: 1,
  components: [{ type: 2, style: 3, label: '승인', custom_id: 'approve' }, { type: 2, style: 4, label: '거절', custom_id: 'reject' }],
}];

const field = (i, id) => (i.data.components || []).map(c => c.component || c).find(c => c.custom_id === id) || {};
const person = i => (i.member && i.member.user) || i.user;

/** 첫 줄 (상태) 을 바꾸고, 앞서 붙었던 알림 줄은 빼고, 끝에 한 줄 더한다 */
function restate(content, head, more) {
  return [head, ...content.split('\n').slice(1).filter(l => !l.startsWith('⚠️')), more].filter(Boolean).join('\n').slice(0, 2000);
}

/** 신청 글을 그림과 함께 스태프 채널에 올린다. 그림은 읽지 않고 흘려보낸다 (무료 판의 짧은 셈 시간 안에 끝나게) */
async function hand(env, file, ext, payload) {
  const picture = await fetch(file.url, { signal: AbortSignal.timeout(20000) });
  if (!picture.ok || !picture.body) throw new Error('그림 ' + picture.status);
  const edge = 'sulp' + crypto.randomUUID().replace(/-/g, '');
  const kind = { png: 'image/png', webp: 'image/webp' }[ext] || 'image/jpeg';
  const head = text.encode(`--${edge}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n${JSON.stringify(payload)}\r\n`
    + `--${edge}\r\nContent-Disposition: form-data; name="files[0]"; filename="poster.${ext}"\r\nContent-Type: ${kind}\r\n\r\n`);
  const tail = text.encode(`\r\n--${edge}--\r\n`);
  const { readable, writable } = new FixedLengthStream(head.length + file.size + tail.length);
  const pour = async () => {
    let w = writable.getWriter();
    await w.write(head);
    w.releaseLock();
    await picture.body.pipeTo(writable, { preventClose: true });
    w = writable.getWriter();
    await w.write(tail);
    await w.close();
  };
  const [r] = await Promise.all([fetch(`${API}/channels/${env.STAFF_CHANNEL}/messages`, {
    method: 'POST', body: readable, signal: AbortSignal.timeout(20000),
    headers: { Authorization: 'Bot ' + env.DISCORD_BOT_TOKEN, 'Content-Type': 'multipart/form-data; boundary=' + edge, 'User-Agent': 'DiscordBot (https://github.com, 1.0)' },
  }), pour()]);
  if (!r.ok) throw new Error('디스코드 ' + r.status);
  return r.json();
}

/** 신청 창에 적은 것 */
function form(i) {
  const file = ((i.data.resolved || {}).attachments || {})[(field(i, 'file').values || [])[0]];
  return {
    title: tidy(field(i, 'title').value, 40), memo: tidy(field(i, 'memo').value, 300, true),
    file, ext: file && (/\.(png|jpe?g|webp)$/i.exec(file.filename) || [])[1],
  };
}

/** 받을 수 없는 신청이면 까닭 (그림 속은 깃허브 쪽이 걸기 전에 본다) */
function wrong({ title, file, ext }) {
  if (Array.from(title).length < 2) return '제목을 글자로 적어 다시 신청해 주세요.';
  if (!ext || !HOSTS.includes(new URL(file.url).hostname)) return 'PNG · JPG · WebP 그림만 받을 수 있어요. 다시 신청해 주세요.';
  if (!(file.size > 0) || file.size > MAX_BYTES) return '그림이 10 MB 를 넘어요. 줄여서 다시 신청해 주세요.';
  const long = Math.max(file.width || 0, file.height || 0), short = Math.min(file.width || 0, file.height || 0);
  if (long > MAX_SIDE) return `그림이 너무 커요 (긴 쪽 ${MAX_SIDE} px 까지). 줄여서 다시 신청해 주세요.`;
  if (short && long > MAX_RATIO * short) return '그림이 너무 길쭉해요. 포스터 모양으로 다시 신청해 주세요.';
  return '';
}

/** 확인을 기다리는 신청들 (오래된 차례로) */
async function waiting(i, env) {
  const recent = await discord(env, 'GET', `/channels/${env.STAFF_CHANNEL}/messages?limit=100`);
  return recent.filter(m => m.author.id === i.application_id && m.content.startsWith(WAITING)).sort((a, b) => BigInt(a.id) < BigInt(b.id) ? -1 : 1);
}

/** 신청 창에 적은 것 → 스태프 채널 */
async function apply(i, env) {
  const say = content => tell(i, 'PATCH', '/messages/@original', { content });
  try {
    const who = person(i), { title, memo, file, ext } = form(i);
    const own = list => list.filter(m => m.content.includes(`\n**신청한 사람** : <@${who.id}>`));
    const full = `⚠️ 확인을 기다리는 신청이 이미 ${MAX_WAITING}개 있어요. 결과가 나온 뒤 다시 신청해 주세요.`;
    const before = await waiting(i, env);
    if (own(before).length >= MAX_WAITING) return say(full);
    if (before.length >= MAX_ALL) return say('⚠️ 지금 확인할 신청이 많이 밀려 있어요. 나중에 다시 신청해 주세요.');
    const lines = [WAITING, `**제목** : ${title}`, `**신청한 사람** : <@${who.id}> (${tidy(who.username, 40)})`];
    if (memo) lines.push(`**남긴 말** : ${memo}`);
    const sent = await hand(env, file, ext.toLowerCase().replace('jpeg', 'jpg'), { content: lines.join('\n'), flags: 4, allowed_mentions: quiet, components: BUTTONS });
    // 거의 동시에 여럿 보내면 위에서 서로를 못 본다 → 올린 뒤 다시 세어 넘치는 것은 거둔다
    if (own(await waiting(i, env).catch(() => [])).findIndex(m => m.id === sent.id) >= MAX_WAITING) {
      await discord(env, 'DELETE', `/channels/${env.STAFF_CHANNEL}/messages/${sent.id}`);
      return say(full);
    }
    return say(`✅ **${title}** 포스터를 신청했어요! 스태프가 확인한 뒤 결과를 DM 으로 알려 드려요.\n(DM 을 막아 두셨다면 이 서버의 DM 허용을 켜 주세요)`);
  } catch (e) {
    console.log('신청을 못 받음', e.message);
    return say('⚠️ 잠시 문제가 생겨 신청이 안 됐어요. 조금 뒤 다시 해 주세요.');
  }
}

/** 저장소에 있는 JSON 파일 하나 */
async function stored(env, path, ms) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/contents/${path}`, {
    headers: { Authorization: 'Bearer ' + env.GITHUB_TOKEN, Accept: 'application/vnd.github.raw+json', 'User-Agent': 'sulp-posters' }, signal: AbortSignal.timeout(ms),
  });
  if (!r.ok) throw new Error('깃허브 ' + r.status);
  return r.json();
}
const posters = async env => (await stored(env, 'posters.json', 2000))['포스터'];
const WANTED = 99;                                            // '모집 중' — 지울 수 없음
const slot = r => r['칸'] || r['번호'];                        // 그림 파일 번호 — 걸려 있는 동안 안 바뀐다 (보이는 번호는 앞의 것을 지우면 당겨진다)
const last = rows => Math.max(0, ...rows.map(r => r['번호']).filter(n => n !== WANTED));
const option = i => String(((i.data.options || [])[0] || {}).value || '');

/** 번호를 고르기 쉽게 걸려 있는 포스터를 보여 준다 (글자를 치면 번호나 제목에 그 글자가 든 것만) */
async function suggest(i, env) {
  const want = option(i).toLowerCase().replace(/번$/, '').trim();
  const rows = (await posters(env)).filter(r => r['번호'] !== WANTED && (String(r['번호']).startsWith(want) || r['이름'].toLowerCase().includes(want)));
  return { type: 8, data: { choices: rows.slice(0, 25).map(r => ({ name: `${r['번호']}번 ${r['이름']}`.slice(0, 100), value: String(r['번호']) })) } };
}

/** 앱 주인 (봇을 만든 디스코드 계정) 이 봇과의 DM 에서 부른 것인가 — 지우기는 이때만 된다 */
let boss = '';
async function master(i, env) {
  if (i.guild_id || !i.user) return false;
  if (!boss) boss = (await discord(env, 'GET', '/applications/@me', undefined, 2000)).owner.id;
  return i.user.id === boss;
}
const NOT_HERE = whisper('지우기는 월드 주인만, 봇과의 DM 에서 할 수 있어요.');

/** /제거 → 정말 지울지 묻는다 */
async function remove(i, env) {
  const n = Number((/^\D*(\d{1,3})\D*$/.exec(option(i)) || [])[1]);
  if (!n) return whisper('`/제거 7번` 처럼 번호 하나만 적어 주세요.');
  if (n === WANTED) return whisper('99번 (모집 중) 은 늘 걸려 있어서 지울 수 없어요.');
  const rows = await posters(env), row = rows.find(r => r['번호'] === n), end = last(rows);
  if (!row) return whisper(`${n}번은 없어요. 지금 ${end}번까지 걸려 있어요.`);
  return {
    type: 4,
    data: {
      content: `**${n}번** ${tidy(row['이름'], 60) || '(제목 없음)'}\n이 포스터를 지울까요? 월드에서도 사라${n < end ? '지고, 뒤 번호는 한 칸씩 당겨져요' : '져요'}.`, allowed_mentions: quiet,
      components: [{ type: 1, components: [{ type: 2, style: 4, label: '지우기', custom_id: 'remove:' + tag(row) }, { type: 2, style: 2, label: '취소', custom_id: 'keep' }] }],
    },
  };
}
const tag = row => `${slot(row)}:${Array.from(row['이름']).slice(0, 40).join('')}`;      // 묻는 사이 그 칸이 다른 포스터로 바뀌면 달라진다

/** [지우기] → 스태프 채널에 기록을 남기고 깃허브를 깨운다. 실제로 지우는 것은 tools/from_discord.py */
async function removeNow(i, env, later) {
  const want = i.data.custom_id.slice('remove:'.length);
  const row = (await posters(env)).find(r => slot(r) === Number(want.split(':')[0])), n = row && row['번호'], name = row && (row['이름'] || '(제목 없음)');
  const say = content => ({ type: 7, data: { content, components: [], allowed_mentions: quiet } });
  if (!row) return say('이미 지워진 포스터예요.');
  if (tag(row) !== want) return say(`⚠️ 그 사이 다른 포스터로 바뀌어 지우지 않았어요. \`/제거\` 를 다시 해 주세요.`);
  later((async () => {
    try {
      await discord(env, 'POST', `/channels/${env.STAFF_CHANNEL}/messages`, { content: [REMOVING, `**번호** : ${n} · 칸 ${slot(row)}`, `**포스터** : ${name}`, `**지운 사람** : <@${i.user.id}>`].join('\n'), allowed_mentions: quiet });
    } catch (e) {
      console.log('지우기를 못 넘김', e.message);
      return tell(i, 'PATCH', '/messages/@original', { content: `⚠️ 잠시 문제가 생겨 ${n}번을 못 지웠어요. \`/제거\` 를 다시 해 주세요.` });
    }
    await wake(env);                                          // 못 깨워도 1 분마다 보는 look() 이 다시 깨운다
  })());
  return say(`🧹 **${n}번** ${tidy(name, 60)} 포스터를 지우는 중이에요. 1분쯤 뒤 다 되면 알려 드려요.`);
}

async function list(env) {
  const rows = (await posters(env)).sort((a, b) => a['번호'] - b['번호']);
  return whisper([`**지금 걸린 포스터 ${rows.filter(r => r['켬']).length}장**`, ...rows.map(r => `\`${String(r['번호']).padStart(2, '0')}번\` ${tidy(r['이름'], 60) || '(제목 없음)'}${r['켬'] ? '' : ' (내려 둠)'}`)].join('\n').slice(0, 2000));
}

/** 신청 글의 지금 모습 (다른 스태프가 먼저 눌렀을 수 있다) */
const now = (i, env) => discord(env, 'GET', `/channels/${i.channel_id || i.channel.id}/messages/${i.message.id}`, undefined, 2000);      // 3 초 안에 답해야 한다
const DONE = whisper('이미 처리한 신청이에요.');

async function approve(i, env, later) {
  const m = await now(i, env);
  if (!m.content.startsWith(WAITING)) return DONE;
  // 글부터 바꾼다 — 그 사이 다른 스태프가 거절하지 못하게. 깃허브를 못 깨워도 1 분마다 보는 look() 이 다시 깨운다
  later(wake(env).then(why => why && tell(i, 'POST', '', { content: `⚠️ 승인은 됐는데 ${why}. 저절로 다시 해 볼게요. 10분이 지나도 안 걸리면 관리자에게 알려 주세요.`, flags: 64 })));
  return { type: 7, data: { content: restate(m.content, APPROVED, `**승인** : <@${person(i).id}>`), components: [], allowed_mentions: quiet } };
}

async function reject(i, env, later) {
  const m = await now(i, env);
  if (!m.content.startsWith(WAITING)) return DONE;
  const why = tidy(field(i, 'why').value, 300);
  const content = restate(m.content, REJECTED, `**거절** : <@${person(i).id}>${why ? ' — ' + why : ''}`);
  const who = (/^\*\*신청한 사람\*\* : <@(\d+)>/m.exec(m.content) || [])[1], title = (/^\*\*제목\*\* : (.+)$/m.exec(m.content) || [])[1] || '';
  later((async () => {
    await pause(1500);                                        // 거의 동시에 다른 스태프가 승인했거나 답이 늦어 안 바뀌었으면 알리지 않는다
    const left = await now(i, env).catch(() => null);
    if (left && !left.content.startsWith(REJECTED)) return;
    try {
      const dm = await discord(env, 'POST', '/users/@me/channels', { recipient_id: who });
      await discord(env, 'POST', `/channels/${dm.id}/messages`, {
        content: `SULP 런던 광장에 신청하신 **${title}** 포스터는 이번에 걸지 못하게 됐어요.${why ? '\n까닭: ' + why : ''}`, allowed_mentions: quiet,
      });
    } catch (e) {
      await tell(i, 'PATCH', '/messages/@original', { content: (content + '\n(신청한 분이 DM 을 막아 두어 알리지 못했어요)').slice(0, 2000) });
    }
  })());
  return { type: 7, data: { content, components: [], allowed_mentions: quiet } };
}

async function answer(i, env, later) {
  const id = (i.data || {}).custom_id;
  if (i.type === 1) return { type: 1 };
  if (i.type === 3 && id === 'apply') return APPLY;
  if (i.type === 4) return await master(i, env) ? suggest(i, env) : { type: 8, data: { choices: [] } };      // /제거 를 치는 동안
  if (i.type === 2) {
    if (i.data.name === '목록') return list(env);
    return i.data.name !== '제거' ? whisper('모르는 명령어예요.') : await master(i, env) ? remove(i, env) : NOT_HERE;
  }
  if (i.type === 3 && String(id).startsWith('remove:')) return await master(i, env) ? removeNow(i, env, later) : NOT_HERE;
  if (i.type === 3 && id === 'keep') return { type: 7, data: { content: '지우지 않았어요.', components: [] } };
  if (['approve', 'reject', 'refresh'].includes(id) && String(i.channel_id) !== String(env.STAFF_CHANNEL)) return whisper('스태프 채널에서만 누를 수 있어요.');
  if (i.type === 3 && id === 'reject') return i.message.content.startsWith(WAITING) ? REJECT : DONE;
  if (i.type === 3 && id === 'approve') return approve(i, env, later);
  if (i.type === 3 && id === 'refresh') {
    const why = await wake(env);
    return whisper(why ? `⚠️ ${why}. 조금 뒤 다시 눌러 주세요.` : '🔄 지금 읽고 있어요. 1분쯤 뒤 답과 목록이 바뀌어요.');
  }
  if (i.type === 5 && id === 'apply') {
    const why = wrong(form(i));
    if (why) return whisper('⚠️ ' + why);
    later(apply(i, env));
    return { type: 5, data: { flags: 64 } };
  }
  if (i.type === 5 && id === 'reject') return reject(i, env, later);
  return whisper('모르는 단추예요.');
}

/** 스태프 채널에 아직 안 읽은 글이나 승인된 신청이 있으면 깃허브를 깨운다 */
async function look(env) {
  const [seen, recent] = await Promise.all([
    stored(env, 'state/discord.json', 8000),
    discord(env, 'GET', `/channels/${env.STAFF_CHANNEL}/messages?limit=100`),
  ]);
  const last = BigInt(seen['마지막 글'] || 0), asked = seen['제목 기다림'] || [];
  const news = recent.filter(m => m.author.bot ? m.content.startsWith(APPROVED) || m.content.startsWith(REMOVING)
    : BigInt(m.id) > last || (asked.includes(m.id) && Date.now() - Date.parse(m.edited_timestamp || 0) < 6 * 60000));      // 뒤쪽 = 그림 글을 고쳐 제목을 적음
  // 깃허브 쪽이 자꾸 실패하는 글이면 1 분마다 깨우지 않고 30 분에 한 번만 다시 해 본다
  const fresh = news.some(m => Date.now() - Date.parse(m.edited_timestamp || m.timestamp) < 20 * 60000);
  const minute = new Date().getUTCMinutes();
  if (fresh || (news.length && minute % 30 === 0) || minute === 0) await wake(env);      // 한 시간에 한 번은 그냥도 — 내보내기가 실패했던 것이 있으면 다시 나가게
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== 'POST') return new Response('SULP 포스터');
    if (!(request.headers.get('Content-Length') < MAX_BODY)) return new Response('너무 큼', { status: 413 });
    const body = await request.text();
    if (!await genuine(request, body, env)) return new Response('서명이 맞지 않음', { status: 401 });
    try {
      return reply(await answer(JSON.parse(body), env, p => ctx.waitUntil(p)));
    } catch (e) {
      console.log('답을 못 함', e.message);
      return reply(whisper('⚠️ 잠시 문제가 생겼어요. 조금 뒤 다시 눌러 주세요.'));
    }
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(look(env).catch(e => console.log('못 봄', e.message)));
  },
};
