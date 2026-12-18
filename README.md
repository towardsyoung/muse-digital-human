# muse-digital-human

在 **Meta Muse** 内直接制作多段单人数字人口播视频的端到端标准化 Skill。

调用 Muse 内置 `media.generate_video`（Muse Video，单段 4–30s），结合**每段同图锚定 + 首尾帧同图闭环、7 维实测声音锁定、逐字台词硬校验、本地离线 ASR 发音复核与拼音定向纠错、跨段接缝核验、区域 Lab 3D LUT 色彩匹配合成**，把“抽卡式单次生成”改造成一条可控、可验、可修、不浪费额度的口播生产流水线。

---

## 一、怎么用（3 步上手）

### 第 1 步：把 Git 链接发给 Muse 一键安装

打开 [https://muse.ai/](https://muse.ai/)，直接发送以下指令，让 Muse 自动拉取并安装：

```text
请从 https://github.com/towardsyoung/muse-digital-human 拉取并安装 muse-digital-human 这个 skill 到你的技能目录，检查 scripts/koubo_tools.py 是否可用，安装完成后告诉我结果。
```

### 第 2 步：每次做新视频，新建一个「旁聊」提交

为了避免不同项目素材互相污染，**每条口播项目建议单独开一个新旁聊**：

1. 点击 `muse.ai` 左上角菜单 → **「新旁聊」**；
2. 点击底部 **`+`** 上传您的 **人物场景定稿图**（可选附带参考音频或参考视频）；
3. 发送指令与口播稿即可触发：

```text
用 muse-digital-human 帮我做一条数字人口播视频，定稿图见附件，口播稿如下：

各位玩家大家好，欢迎收看每天一分钟，游戏新鲜事。
先看一个数据，《堕落之主2》在 TGA 开预售后，全平台愿望单破了一百万。
开发商 CI Games 的 CEO 说，头两天预购量是前作的两倍，中国直接六倍，八成二的玩家买了终极版……
```

### 第 3 步：确认生成前清单，选择逐段或全部生成

Skill 内置**生成前硬确认关卡**——Muse 会先完成分镜拆分与逐字校验，列出以下 7 项清单供您确认，**不会盲目烧额度**：

1. 口播人物场景定稿图
2. 7 维声音锁定块（有参考音频时会先用 `ffmpeg` 实测时长/基频/语速）
3. 画幅比例（`16:9` / `9:16`）、姿态（`坐`/`站`）与景别
4. 分镜表（每段原文台词、预估时长、总时长；坚持**少段数优先**减少接缝：`≤30s` 默认 1 段、`31–55s` 默认 2 段、`56–80s` 默认 3 段）
5. 每段完整提示词
6. 额度预算（每条消息最多 6 条成功视频，默认优先规划 ≤4 段并留出至少 2 条修复余量）
7. **生成节奏确认**：**逐段生成（默认）** 还是 **全部生成**

- 选择**逐段生成（默认）**：每生成完一段即质检并交付试听，确认满意再生成下一段；全部完成后自动执行跨段接缝质检与区域 Lab 调色合成，输出**完整拼接视频 `final.mp4`**。
- 选择**全部生成**：连续完成全部段落生成、离线 ASR 复核与接缝调色合成，最终**同时输出每段视频 + 完整拼接视频 `final.mp4`**（点击视频右侧 **`··· → 保存`** 即可下载）。

---

## 二、实际运行效果截图

**1. Muse 自动 ASR 复核纠错与成品交付**（识别出「八成二/终极版」疑似咬字瑕疵后自动拼音重生成修复，并补齐 0.5s 静默收口）：

![Muse 自动 ASR 复核纠错与成品交付实拍](docs/images/02-muse-delivery-asr.png)

**2. 跨段接缝左右对比实测**（左：第 1 段末帧 / 右：第 2 段首帧，构图、人物与桌面手办严丝合缝，轻度色差由区域 Lab 3D LUT 自动拉齐）：

![跨段接缝左右对比实测图](docs/images/03-seam-check.jpg)

---

## 三、为什么用这个 Skill（对比直接让 Muse 生成）

| 维度 | 直接在 Muse 里聊天生成 | 使用 `muse-digital-human` Skill |
|---|---|---|
| **跨段一致性** | 用快照续接易换脸/漂移；重复传同图直接报错 | **每段图锚定 + 首尾帧同图（单图只传一次）** + 首尾帧抽帧比对 |
| **声音稳定度** | 底层不接收参考音频，跨段易变声或语速飘忽 | **实测驱动的 7 维声音锁定块**（时长/基频/语速实测，全片原字锁定） |
| **逐字与咬字** | 数字/英文专名高发读错、吞字或结尾截断 | **`validate-storyboard` 逐字校验 + 离线 `faster-whisper` 复核 + 拼音锁定定向修复** |
| **额度风控** | 易盲跑烧干单条消息 6 条成功视频额度 | **生成前 7 项硬确认关卡（含逐段/全部节奏确认）+ 额度预算规划** + 断点续跑 |
| **成片质感** | 直接拼接易出现肤色/色温色差与接缝爆音 | **零依赖 `koubo_tools.py`**：接缝检查 + **区域 Lab 3D LUT 色彩匹配** + 48kHz / 15ms 微淡入淡出 |
| **工程稳定性** | 本地脚本联网易触发 Sentinel 外联审批中断 | 强制离线环境变量（`HF_HUB_OFFLINE=1` / `DO_NOT_TRACK=1`），指标全按 `ffprobe` 实测汇报 |

---

## 四、配套脚本 `scripts/koubo_tools.py` 速查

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

## 五、目录结构与适用边界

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

- **适用**：单人固定机位数字人口播（新闻速递、知识科普、IP 观点、产品讲解等）。
- **不适用**：多角色短剧分镜、空镜混剪、纯文生图或无人物出镜的配音解说视频。
