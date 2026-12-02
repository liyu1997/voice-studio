# 剪映网感音色库 · 配音工作台

把原来的 163 音色「只能试听」清单，升级成一个能真正出活的配音工作台：

- **输入文案 → 选音色 → 直接生成 mp3**（44.1kHz 单声道，−16 LUFS 响度归一）
- **音色选择**：搜索、分类筛选、点「选用」即选中；倍速按音色推荐值自动带出
- **音色置顶**：卡片右上角图钉，置顶的音色永远排在最前面，存浏览器本地
- **多音色试读 / 试听架**：同一段文案换不同音色生成，版本自动归到一组；可顺序对比、反复试听、单独下载或删除
- **固定播放器**：刚生成的、试听架里的、音色试听的音频，全部进底部同一条播放器；支持进度、±5 秒、倍速、音量、静音、循环、字幕、下载
- **音色工厂 · 文字创作**：写一句描述（性别、年龄、音色、语速、情绪、口音…），本地生成全新声线，可直接配音、分享、走 API
- **音色工厂 · 音色克隆**：上传/录一段 3–30 秒原声 + 逐字文案，克隆出可试听、可配音的新音色
- **跨设备**：自建音色档案存在服务端，手机/平板/另一台电脑打开同一网址即可看到并生成；每张卡可复制专属链接，打开自动选中
- **公共 HTTP API**：任何剪辑工具、Python 脚本、快捷指令、其他网页都能调用
- 163 个音色的试听样本已内置，离线也能翻库、试听

> 音色来自剪映 / 抖音云端 TTS（SAMI 通道），不是仿声，也不需要装剪映、登录或会员。

---

## 快速开始

```bash
cd voice-studio
./start.sh
```

打开 <http://127.0.0.1:8788>。

线上地址：

- Cloudflare Pages：<https://douyin-voice-library.pages.dev>
- 固定公网服务：<https://voice.jujuli.com.cn>

> 之前那个 `7bc30510.douyin-voice-library.pages.dev` 是旧预览部署，不会自动更新；请用上面的生产地址。

首次运行会自动创建 `.venv` 并安装 `websockets`；系统需要已有 `ffmpeg` / `ffprobe`。

### 开机自启（已安装）

```bash
./install-service.sh          # 本机服务（登录后自动运行）
./uninstall-service.sh        # 卸载本机服务
./install-tunnel.sh           # Cloudflare Tunnel，提供固定公网地址
./uninstall-tunnel.sh         # 卸载 Tunnel（不删除云端 tunnel / DNS）
```

日志：`logs/voice-studio.log`、`~/Library/Logs/voicestudio-tunnel.log`。

---

## 怎么用

1. 在下方音色卡片里搜索 / 筛选，点 **选用**（也可以点卡片右上角 📌 先置顶）。
2. 在上方输入框写文案，倍速会自动套用该音色的推荐值，也可以手动改。
3. 点 **生成配音**，完成后会直接进入底部 **固定播放器** 并开始播放；也可以下载 mp3、复制 curl。

底部播放器对所有音频统一生效：

- 进度条拖动、`−5s` / `+5s`、倍速（0.75~2×）、音量 / 静音、循环；
- 「字幕」展开全文，按字数估算时间并高亮当前句，点任意一句可跳转；
- 新生成的音频、试听架里的任意一条、音色卡片的「试听」都会替换到同一条播放器里，不会出现多个播放器同时响。

### 音色工厂 / 文字创作与音色克隆

点顶部 **音色工厂**，有两个入口：

**✨ 文字创作**：不用录音，直接用文字描述你想要的声线。

1. 写音色名称和一段描述，例如「三十岁左右的温柔女声，中低音，语速偏慢，尾音带一点气声，适合深夜情感旁白」；
2. 样本文案默认已填好（10–60 字最稳），它会作为这个音色的参考音频；
3. 点「创作音色」，等 30–120 秒生成样本；试听满意后点「用这个音色」回主界面，像普通音色一样配任意文案。

描述越具体越像：**性别 / 年龄 / 音色 / 语速 / 情绪 / 口音 / 场景**。不要写「像某某明星」，用声音特征描述更稳定。不满意就改描述再创作一版；卡片上的「复用描述」会把描述带回表单。

**🎙 音频克隆**：上传或直接录一段 **3–30 秒**（推荐 5–15 秒）干净人声，逐字填写参考文案，创建后等 20–90 秒生成试听。

> 参考文案必须是音频里**一字不差的原文**，不能是改写、摘要或「视频逐字稿」这类标题行。Qwen3-TTS 的克隆是 in-context learning，参考音频和参考文案对不上时，模型会先复述十几秒听不清的内容、最后才读正文。所以创建音色时会用本地 whisper 把参考音频重听一遍，和文案比对；对不上就以识别结果为准（原稿保留在 `transcript_input`，卡片上会提示）。参考音频也会自动掐掉首尾静音、高通 70Hz 并归一化到 −1dBFS，再限制单次生成帧数，避免跑飞。


限制：单次自建音色配音最多 **300 字**（长文案请分段）；克隆 / 创作任务排在同一个本地队列里，一次只跑一个；8GB 内存也能跑，但生成时电脑可能变慢。创作出的音色和克隆音色一样，可以试听、配音、分享链接和走 API。

**调节克隆音色**：每张克隆音色卡上有「调节」，可以改

- **模型**：`0.6B 4bit`（最快）/ `0.6B 8bit`（量化噪声更小，更自然）/ `1.7B`（最像，需要 16GB 内存；8GB 机器会自动禁用）
- **语气起伏** `temperature` 0.5–1.2：低更稳，高更活
- **稳定性** `top_p` 0.7–1.0：越低越保守
- **防重复** `repetition_penalty` 1.0–1.2：卡顿、复读时调高

改完点「保存并重新试听」，用同一句试听文案对比；参数存在音色档案里，之后配音按新参数生成。也可以直接调 `POST /api/clones/{id}/settings`。

**跨设备使用**：自建音色档案保存在服务端 `clones/`，手机、平板或另一台电脑打开 <https://voice.jujuli.com.cn>，在「音色工厂 → 我的音色」里就能看到同一批音色。每张卡有「复制链接」，链接形如 `https://voice.jujuli.com.cn/?clone=cl_xxx`，在别的设备打开会自动选中这个音色。

注意：自建音色的生成由这台 Mac 上的本地模型执行，**Mac 需要保持开机并联网**；Mac 关机或断网时，其他设备仍能看到音色档案和已生成的试听，但无法生成新音频。若要做到 Mac 关机也能生成，需要把模型部署到云端 GPU（可另行接 Replicate / fal / Modal 等服务）。

克隆 / 创作引擎依赖：

```bash
./install-clone.sh     # 创建 ../voice-clone/.venv，安装 mlx-audio，并预下载克隆 + 创作模型
```

需要 Apple Silicon（M1 及以上）；克隆约 5GB 内存，创作约 4GB，队列保证同一时间只加载一个。音色只存在本机，参考音频不会上传云端。
创作模型默认用 4bit（8GB 内存友好）；内存充足时可以用 `VOICE_DESIGN_MODEL` 指向 8bit / bf16 版本，音质略好、速度更慢。
最多保留 50 个自建音色；相关接口有每分钟 30 次的 IP 限流。

每次生成都会自动进入 **试听架**（服务端持久化，不占浏览器存储）：

- 同一段文案用不同音色生成，会自动归到同一组，顶部显示「N 个音色」；
- 点「▶ 顺序对比」会挨个播放这一组，适合 A/B 选音色；
- 每条可「换这个音色」——把文案、音色、倍速放回输入区，直接再生成一版；
- 也可下载、删除、清空；默认最多保留 300 条 / 1GB，超出自动淘汰最旧的（可用 `VOICE_LIBRARY_MAX`、`VOICE_LIBRARY_MAX_BYTES` 调整）。

置顶、选中音色、倍速和草稿存在当前浏览器（`localStorage`）；试听架在服务端，换浏览器/换域名都能看到。

输入框下面有 **存入文案库 / 文案库**：手动存一条，或者每次点「生成配音」自动把这段文案收进文案库（同内容只留一条，按最近使用排序）。文案库存在服务端 `texts/index.json`，换浏览器、换手机都能在首页看到，点「填入」就回到输入框，也可以复制、删除；最多保留 200 条（`VOICE_TEXT_MAX` 可调）。音色工厂里的参考逐字稿、音色描述也会在本地草稿里保留，刷新不丢。

---

## 公共 API

服务地址：

- 本机：`http://127.0.0.1:8788`
- 公网：`https://voice.jujuli.com.cn`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/voices` | 全部音色 |
| `POST` | `/api/tts` | JSON `{text, voice, speed?, save?}` → `audio/mpeg`；`save=true` 存入试听架 |
| `GET` | `/api/tts?text=…&voice=…&speed=…` | 查询参数版，直接返回 mp3 |
| `GET` | `/api/library` | 试听架列表（服务端持久化） |
| `GET` | `/api/library/{id}.mp3` | 播放 / 下载试听架音频（支持 Range） |
| `DELETE` | `/api/library/{id}` | 删除一条 |
| `DELETE` | `/api/library` | 清空试听架 |
| `GET` | `/api/texts` | 文案库：存过的文案（服务端持久化） |
| `POST` | `/api/texts` | 存一条文案 `{text}`，按内容去重 |
| `DELETE` | `/api/texts/{id}` | 删除一条文案 |
| `GET` | `/api/clones` | 我的自建音色（创作 + 克隆） |
| `POST` | `/api/clones` | 创建克隆音色（`audio_base64`） |
| `POST` | `/api/clones/{id}/preview` | 生成克隆试听，返回 `job` |
| `POST` | `/api/clones/{id}/settings` | 调节音色：`{model, params:{temperature,top_p,repetition_penalty}}` |
| `POST` | `/api/clones/{id}/tts` | 异步克隆合成，返回 `job` |
| `GET` | `/api/clones/jobs/{job}` | 轮询克隆任务 |
| `GET` | `/api/clones/jobs/{job}/audio` | 任务完成后的 mp3 |
| `POST` | `/api/designs` | 按文字描述创作音色（`name`、`prompt`、`sample_text?`、`language?`）→ `job` |
| `GET` | `/api/designs/jobs/{job}` | 轮询音色创作任务 |
| `GET` | `/api/designs/jobs/{job}/audio` | 创作完成后的音色样本 mp3 |
| `GET` | `/api/health` | 健康检查 |
| `GET` | `/api` | 接口索引（JSON） |

`voice` 可以传中文名（`熊二`）或 `speaker_id`（`zh_male_xionger_stream_gpu`）。
不传 `speed` 时使用该音色的推荐倍速；返回头里有 `X-Voice-Id`、`X-Speed`、`X-Cache`。

文字创作 / 克隆出来的音色会以 `clone:cl_xxx` 出现在 `/api/voices`；合成走 `POST /api/clones/{id}/tts` 异步任务
（创作接口只负责生成音色样本，完成后返回 `clone_id`，再用同一个合成接口配任意文案）。
传 `save=true`（或 `?save=1`）会同时存入试听架，返回头里多 `X-Library-Id`、`X-Saved`。

### curl

```bash
curl -X POST http://127.0.0.1:8788/api/tts \
  -H 'Content-Type: application/json' \
  -d '{"text":"今天给你看个好东西","voice":"熊二","speed":1.25}' \
  -o out.mp3

# 或者最简形式
curl 'http://127.0.0.1:8788/api/tts?text=你好&voice=解说小帅' -o out.mp3
```

### Python（标准库）

```python
import json
import urllib.request

BASE = "http://127.0.0.1:8788"
body = json.dumps({"text": "今天给你看个好东西", "voice": "熊二", "speed": 1.25}).encode()
req = urllib.request.Request(
    BASE + "/api/tts", data=body, headers={"Content-Type": "application/json"}
)
# 如果系统代理拦截了 localhost，绕过它：
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(req) as resp, open("熊二.mp3", "wb") as f:
    f.write(resp.read())
```

### JavaScript（任何网页 / 插件）

```js
const res = await fetch("http://127.0.0.1:8788/api/tts", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text: "今天给你看个好东西", voice: "熊二", speed: 1.25 }),
});
if (!res.ok) throw new Error((await res.json()).error);
const url = URL.createObjectURL(await res.blob());
new Audio(url).play();
```

### 命令行客户端

```bash
.venv/bin/python voice_cli.py list 解说
.venv/bin/python voice_cli.py say "今天给你看个好东西" -v 熊二 -o out.mp3
.venv/bin/python voice_cli.py say "..." -v 熊二 -o out.mp3 --save   # 同时进试听架
.venv/bin/python voice_cli.py library                              # 看试听架
.venv/bin/python voice_cli.py say "..." -v BV411_streaming -s 1.1 --api http://127.0.0.1:8788
echo "长文案" | .venv/bin/python voice_cli.py say -v 紫薇 -o out.mp3
```

---

## 公网访问

固定地址已经配好：**<https://voice.jujuli.com.cn>**

链路：`voice.jujuli.com.cn` → Cloudflare Tunnel（`voice-studio`）→ 本机 `127.0.0.1:8788`。
只要这台 Mac 开着、三个 LaunchAgent 在跑，外部设备与剪辑工具就能随时调用。

```bash
# 查看三个服务
launchctl print gui/$(id -u)/com.yiming.voicestudio
launchctl print gui/$(id -u)/com.yiming.voicestudio.tunnel
launchctl print gui/$(id -u)/com.yiming.voicestudio.tunnel.watchdog

# 重启
launchctl kickstart -k gui/$(id -u)/com.yiming.voicestudio
launchctl kickstart -k gui/$(id -u)/com.yiming.voicestudio.tunnel
```

### Error 1033 为什么会出现，怎么自愈

`Error 1033 / Cloudflare Tunnel error` 的意思是：Cloudflare 边缘找不到这台 Mac 上的 tunnel connector。常见两种原因：

1. **本机 cloudflared 挂了**——launchd 的 `KeepAlive` 会立刻拉起；
2. **连接“假活”**（更隐蔽）——本机 `/ready` 还报着 2 条健康连接，但边缘那头已经断开。原因通常是本机走了代理的 fake-IP / TUN（`198.18.0.x`），代理节点切换时 TCP 变成半开，cloudflared 既收不到断开事件、也不会重连，于是外网一直 1033。

看门狗 `tunnel-watchdog.sh` 每分钟做一次判断，专门治第 2 种：

- `cloudflared tunnel info voice-studio` 查**边缘**的 connector 数，连续 2 次为 0 就重启 tunnel（权威信号）；
- 查边缘失败时，退回公网 `https://voice.jujuli.com.cn/api/health`，连续 2 次不通也重启；
- 重启后 150 秒内不判定，10 分钟内最多重启一次，避免网络抖动时连环重启。

```bash
# 看门狗日志（每次判定/重启都记在这里）
tail -f ~/Library/Logs/voicestudio-watchdog.log

# 手动确认边缘有没有连上（0 行 CONNECTOR = 外网一定是 1033）
cloudflared tunnel --config ~/.voicestudio/cloudflared.yml info voice-studio
```

需要一个临时地址（不依赖固定域名）时：

```bash
cloudflared tunnel --url http://127.0.0.1:8788 --protocol http2
```

---

## 纯云迁移

当前架构依赖这台 Mac + Cloudflare Tunnel。若要让 Mac 关机也能用，见项目根目录 [CLOUD.md](../CLOUD.md)：推荐 Cloudflare Worker + R2/D1 + fal.ai（全 Serverless），或一台 Linux VPS（保留现有 ffmpeg/克隆链路）。

## 目录

```
voice-studio/
├── server.py            # HTTP 服务：静态页 + API + 合成
├── voice_cli.py         # 命令行客户端
├── start.sh             # 启动（自动建 venv）
├── install-service.sh   # 安装本机服务登录自启
├── install-tunnel.sh    # 安装固定公网地址（Cloudflare Tunnel + 看门狗）
├── tunnel-watchdog.sh   # 隧道看门狗：边缘 connector 为 0 时自动重启（治 Error 1033）
├── cloudflared.yml      # Tunnel 配置（ingress / 凭证）
├── data/voices.json      # 163 个音色元数据
├── static/
│   ├── index.html        # 页面
│   ├── style.css
│   ├── app.js            # 选择 / 置顶 / 生成 / 文档
│   ├── voices.js         # 音色数据（前端）
│   └── audio/            # 163 段试听 mp3
├── clone_worker.py       # 本地克隆引擎 worker（Qwen3-TTS Base / MLX）
├── design_worker.py      # 本地创作引擎 worker（Qwen3-TTS VoiceDesign / MLX）
├── install-clone.sh      # 安装克隆 / 创作引擎 + 下载模型
├── cache/                # 生成结果缓存（可删）
├── clones/               # 自建音色：参考音频 / 试听 / 任务输出
├── library/              # 试听架：已保存的 mp3 + index.json
└── logs/                 # LaunchAgent 日志
```

---

## 部署

前端在 Cloudflare Pages（项目 `douyin-voice-library`），后端在本机通过 Tunnel 暴露：

```bash
wrangler pages deploy static --project-name douyin-voice-library --branch main
```

页面在 `*.pages.dev` 上会自动把 API 指向 `https://voice.jujuli.com.cn`；本地打开时则用同源 API。

> 改完 `app.js` / `style.css` / `voices.js` 后，记得把 `static/index.html` 里三处 `?v=2.3.4` 改成新版本号再部署。Cloudflare 会把 js/css 缓存 4 小时，带版本号才能让用户刷新后立刻拿到新代码。

## 实现说明

- 合成复用 `skills/douyin-voice/scripts/tts.py` 的 SAMI 通道；多句会并发请求，最后统一做 `atempo` 变速 + `loudnorm` 响度归一，再编码 mp3。
- 相同「音色 + 倍速 + 文案」会命中 `cache/`，重复生成几乎瞬间返回。
- 单 IP 默认每分钟 30 次；可用 `VOICE_RATE_LIMIT=60` 调整。
- 需要 API Key 时：

  ```bash
  VOICE_API_KEY=your-secret ./start.sh
  ```

  请求需带 `X-API-Key: your-secret`（或 `?key=your-secret`）；网页的「API 接入」弹窗里会出现填写入口。

- 单次文案上限 2000 字；更长请分段，或直接调用 `/api/tts` 多次。

## 边界

- 走的是剪映客户端内部接口，剪映升级可能导致失效；生产链路建议留 edge-tts 等降级方案。
- 文字创作音色的「像不像」取决于描述和采样随机性；同一条描述多次创作，声线会有细微差异。
- 角色声线涉及影视版权，自己创作可以；商单、带货请自行确认授权。
- 音色克隆只用于你本人或已获授权的声音；文字创作出的音色也不要用来冒充真实人物、伪造身份或诈骗。
- 不要把本服务用于冒充他人、伪造身份或诈骗。
