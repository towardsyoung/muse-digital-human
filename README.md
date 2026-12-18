# muse-digital-human

在 **Meta Muse** 内直接制作多段单人数字人口播视频的端到端标准化 Skill。

调用 Muse 内置 `media.generate_video`（Muse Video，单段 4–30s），结合**每段同图锚定 + 首尾帧同图闭环、7 维实测声音锁定、逐字台词硬校验、本地离线 ASR 发音复核与拼音定向纠错、跨段接缝核验、区域 Lab 3D LUT 色彩匹配合成**，把“抽卡式单次生成”改造成一条可控、可验、可修、不浪费额度的口播生产流水线。

---

## 一、怎么用（完整实操指南）

### 方式 A：在 Meta Muse（`https://muse.ai/`）里直接使用（推荐）

#### 第 1 步：打包并安装 Skill 到 Muse

先将本仓库下载并压缩为 `.zip`（只需包含 `SKILL.md`、`skill.yaml`、`references/`、`scripts/`）：

```bash
git clone https://github.com/towardsyoung/muse-digital-human.git
zip -r muse-digital-human.zip muse-digital-human \
  -x "*/.git/*" "*/docs/*" "*/__pycache__/*" "*/.DS_Store"
```

打开 [https://muse.ai/](https://muse.ai/)，在聊天输入框左侧点击 **`+`（附加文件）** 上传 `muse-digital-human.zip`，发送以下安装指令：

```text
请将附件 muse-digital-human.zip 解压并永久安装到你安全虚拟机的技能目录
（优先放进你默认自动发现的 skills 目录，若无则放进 ~/workspace/skills/muse-digital-human/），
并检查 python3、ffmpeg、ffprobe 与 scripts/koubo_tools.py 是否可正常运行。
安装完成后汇报安装路径与自检结果。
```

#### 第 2 步：每次做新视频，新建一个「旁聊」提交

为了避免不同项目素材互相污染，**每条口播项目建议单独开一个新旁聊**：

1. 点击 `muse.ai` 左上角菜单 → **「新旁聊」**；
2. 点击底部 **`+`** 上传您的 **人物场景定稿图**（例如 `master_frame.jpg`，可选附带参考音频/参考视频）；
3. 发送类似下面这样的一段话即可触发全流程：

```text
用 muse-digital-human 帮我做一条数字人口播视频，定稿图见附件，口播稿如下：

各位玩家大家好，欢迎收看每天一分钟，游戏新鲜事。
先看一个数据，《堕落之主2》在 TGA 开预售后，全平台愿望单破了一百万。
开发商 CI Games 的 CEO 说，头两天预购量是前作的两倍，中国直接六倍，八成二的玩家买了终极版……
```

> **输入素材示例（单张「人物已在场景中」的定稿图）**：
>
> ![输入定稿图示例](docs/images/01-master-frame.jpg)

#### 第 3 步：核对「生成前 6 项确认清单」，确认后再扣额度

Skill 内置了**生成前硬确认关卡**——Muse 不会一上来盲目烧额度，而是先完成分镜拆分与 `validate-storyboard` 逐字校验，并向您展示以下 6 项清单：

1. 口播人物场景定稿图
2. 7 维声音锁定块（有参考音频时会先用 `ffmpeg` 实测时长/基频/语速）
3. 画幅比例（`16:9` / `9:16`）、姿态（`坐`/`站`）与景别
4. 分镜表（每段原文台词、预估时长、总时长；整稿 ≤30s 可选一条成片，长稿默认推荐单段 10–18s）
5. 每段完整提示词
6. 额度预算（Muse 每条消息最多 6 条成功视频，默认优先规划 ≤4 段并留出至少 2 条修复余量）

您回复 **「确认 / 开始生成」** 后，Muse 才会开始调用 `media.generate_video` 逐段生成。

#### 第 4 步：自动生成、本地离线 ASR 发音复核与定向修复

每生成完一段，Muse 会自动完成 **参数与尾帧静音检查 + 视觉抽帧核验 + 本地离线 `faster-whisper` 转录复核**：

- 一旦发现数字或同音词疑似读错（例如实测中“八成二”被识别为“8x2”、“终极版”被识别为“中级版”），自动触发**拼音锁定修复重生成**（不改原稿一字）；
- 若画质与发音均达标、仅结尾静默不足 0.5s，允许做 ≤5% 轻微调速并补齐尾帧静默，同时保留未处理原版 `raw.mp4`。

> **实际运行截图（Muse 自动发现咬字瑕疵 → 拼音重生成修复 → 补齐 0.5s 静默并交付 14s 成品）**：
>
> ![Muse 自动 ASR 复核纠错与成品交付实拍](docs/images/02-muse-delivery-asr.png)

#### 第 5 步：跨段接缝核验 + 区域 Lab 调色无缝合成整片

全部段落完成后，Muse 会用内置脚本自动检查每一处相邻接缝，输出左右并排对比图（左：上段末帧 / 右：下段首帧）：

> **实际 `check-seam` 接缝核验输出（人物五官、服装、桌面手办与背景坐标严丝合缝）**：
>
> ![跨段接缝左右对比实测图](docs/images/03-seam-check.jpg)
>
> ```json
> {
>   "verdict": "minor_color_shift",
>   "advice": "构图连续但存在轻微色温/亮度偏移，建议合成时保持区域 Lab 色彩匹配开启。",
>   "metrics": { "rgb_mae": 7.17, "edge_diff": 8.85, "lab_delta_e": 5.15 }
> }
> ```

确认无构图跳变后，自动运行 `concat` 以第 1 段为基准做**区域 Lab 3D LUT 色彩匹配**、统一 48kHz 音频并做 15ms 接缝微淡入淡出，最终直接交付一条完整成片 `final.mp4`（点击视频卡片右侧 **`··· → 保存`** 即可下载到本地）。

---

### 方式 B：安装到 Antigravity / Claude Code / Codex 等 Agent

```bash
git clone https://github.com/towardsyoung/muse-digital-human.git ~/.agents/skills/muse-digital-human
```

---

## 二、为什么用这个 Skill（对比直接让 Muse 生成）

| 维度 | 直接在 Muse 里聊天生成 | 使用 `muse-digital-human` Skill |
|---|---|---|
| **跨段一致性** | 用快照续接易换脸/漂移；重复传同图直接报错 | **每段图锚定 + 首尾帧同图（单图只传一次）** + 首尾帧抽帧比对 |
| **声音稳定度** | 底层不接收参考音频，跨段易变声或语速飘忽 | **实测驱动的 7 维声音锁定块**（时长/基频/语速实测，全片原字锁定） |
| **逐字与咬字** | 数字/英文专名高发读错、吞字或结尾截断 | **`validate-storyboard` 逐字校验 + 离线 `faster-whisper` 复核 + 拼音锁定定向修复** |
| **额度风控** | 易盲跑烧干单条消息 6 条成功视频额度 | **生成前 6 项硬确认关卡 + 额度预算规划**（优先 ≤4 段留修复余量）+ 断点续跑 |
| **成片质感** | 直接拼接易出现肤色/色温色差与接缝爆音 | **零依赖 `koubo_tools.py`**：接缝检查 + **区域 Lab 3D LUT 色彩匹配** + 48kHz / 15ms 微淡入淡出 |
| **工程稳定性** | 本地脚本联网易触发 Sentinel 外联审批中断 | 强制离线环境变量（`HF_HUB_OFFLINE=1` / `DO_NOT_TRACK=1`），指标全按 `ffprobe` 实测汇报 |

---

## 三、配套脚本 `scripts/koubo_tools.py` 速查

纯 Python 标准库零第三方依赖，仅需 `python3`（3.9+）与 `ffmpeg` / `ffprobe`：

```bash
# 1. 校验分镜 JSON 与原口播稿逐字一致性及单段时长合法性（4–30s）
python3 scripts/koubo_tools.py validate-storyboard storyboard.json --script-file script.txt

# 2. 单段视频质检（实测时长、分辨率、音轨与结尾静音检测）
python3 scripts/koubo_tools.py inspect-clip shots/01/raw.mp4

# 3. 相邻两段接缝跳变与色差检测（输出左右并排对比图）
python3 scripts/koubo_tools.py check-seam shots/01/video.mp4 shots/02/video.mp4 --out-image seams/seam_01_02.png

# 4. 区域 Lab 3D LUT 色彩匹配 + 接缝静音微裁与无缝合成（保留无调色备份 final-original.mp4）
python3 scripts/koubo_tools.py concat final.mp4 shots/01/video.mp4 shots/02/video.mp4 \
  --trim-seam-still 0.15 --audio-fade-ms 15
```

---

## 四、目录结构

```text
muse-digital-human/
├── README.md                         # 图文使用指南与实测效果展示
├── SKILL.md                          # 核心 6 步端到端工作流与 7 条铁律
├── skill.yaml                        # Skill 元信息清单
├── docs/images/                      # README 实测截图与对比图
├── references/
│   ├── prompt-template.md            # 单段首尾帧同图提示词、跨段锚定与拼音修复模板
│   └── voice-and-style-guide.md      # 7 维声音锁定块标准、实测路径与语速估算表
└── scripts/
    └── koubo_tools.py                # 零第三方依赖配套工具（校验/质检/接缝/Lab调色合成）
```

---

## 五、适用边界

- **适用**：单人固定机位数字人口播（新闻速递、知识科普、IP 观点、产品讲解等）。
- **不适用**：多角色短剧分镜、空镜混剪、纯文生图或无人物出镜的配音解说视频。
