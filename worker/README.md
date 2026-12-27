# 신청 버튼 프로그램

디스코드 버튼은 누른 지 3 초 안에 답해야 해서, 늘 깨어 있는 곳 (클라우드플레어 Workers 무료 판) 에 `worker.js` 하나를 올려 둡니다.
1 분마다 스태프 채널도 살펴보고, 새 글이나 승인된 신청이 있으면 깃허브 작업을 깨웁니다.
봇과의 DM 에서 월드 주인이 치는 `/제거` 와 `/목록` 명령어에도 바로 답합니다 (명령어는 `tools/applications.py` 의 `…_COMMANDS` 를 고치면 깃허브 작업이 디스코드에 올립니다).

## 켜는 법

1. 클라우드플레어에서 **Workers & Pages → Create → Worker** 로 하나 만들고, **Edit code** 에 `worker.js` 를 통째로 붙여 넣어 **Deploy** 합니다.
2. 그 Worker 의 **Settings → Variables and Secrets** 에 셋을 넣습니다 (앞의 둘은 종류를 꼭 **Secret** 으로).
   - `DISCORD_BOT_TOKEN` : 봇 토큰 (깃허브에 넣은 것과 같은 것)
   - `GITHUB_TOKEN` : 깃허브 **Fine-grained token**. 저장소는 `sulp-posters` 하나만, 권한은 **Actions: Read and write** 만
   - `STAFF_CHANNEL` : 스태프 채널 번호 (Text)
3. **Settings → Triggers → Cron Triggers** 에 `* * * * *` (1 분마다) 를 더합니다.
4. 디스코드 개발자 창 **General Information → Interactions Endpoint URL** 에 Worker 주소 (`https://….workers.dev`) 를 넣고 저장합니다. 저장되면 주소가 맞게 답한 것입니다.
5. 신청 버튼을 둘 서버에 봇을 초대하고, 그 채널에 '채널 보기' · '메시지 보내기' · '메시지 기록 보기' 권한을 줍니다.
6. 이 저장소의 **Settings → Secrets and variables → Actions** 에 `DISCORD_APPLY_CHANNEL_ID` (신청 채널 번호) 를 넣고, **Actions → Run workflow** 를 한 번 누르면 버튼이 뜹니다.

## 알아 둘 것

- 끄려면 `DISCORD_APPLY_CHANNEL_ID` 를 지우고 채널의 버튼 글을 지웁니다.
- 깃허브 열쇠는 끝나는 날이 있습니다. 끝나면 승인한 뒤 '깃허브 열쇠가 끝났거나 권한이 없어요' 라고 나옵니다 (승인한 것은 열쇠를 바꾸면 저절로 걸립니다). 새로 만들어 2 번에 다시 넣습니다.
- 봇 토큰을 새로 만들면 깃허브와 클라우드플레어 두 곳에 다시 넣습니다.
- 토큰은 파일이나 글에 적지 말고 꼭 위 자리에만 넣습니다.
- `worker.js` 를 고치면 클라우드플레어에도 다시 붙여 넣어야 합니다 (저절로 옮겨지지 않습니다).
