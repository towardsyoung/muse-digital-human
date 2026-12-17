# muse-digital-human

在 **Meta Muse** 内直接制作多段单人数字人口播视频的端到端标准化 Skill。

调用 Muse 内置 `media.generate_video`（Muse Video，单段 4–30s），结合**每段同图锚定 + 首尾帧同图闭环、7 维实测声音锁定、逐字台词硬校验、本地离线 ASR 发音复核与拼音定向纠错、跨段接缝核验、区域 Lab 3D LUT 色彩匹配合成**，把“抽卡式单次生成”改造成一条可控、可验、可修、不浪费额度的口播生产流水线。

---

## 为什么用这个 Skill（对比直接让 Muse 生成）

| 维度 | 直接在 Muse 里聊天生成 | 使用 `muse-digital-human` Skill |
|---|---|---|
| **跨段一致性** | 用快照续接易换脸/漂移；重复传同图直接报错 | **每段图锚定 + 首尾帧同图（单图只传一次）** + 首尾帧抽帧比对 |
| **声音稳定度** | 底层不接收参考音频，跨段易变声或语速飘忽 | **实测驱动的 7 维声音锁定块**（时长/基频/语速实测，全片原字锁定） |
| **逐字与咬字** | 数字/英文专名高发读错、吞字或结尾截断 | **`validate-storyboard` 逐字校验 + 离线 `faster-whisper` 复核 + 拼音锁定定向修复** |
| **额度风控** | 易盲跑烧干单条消息 6 条成功视频额度 | **生成前 6 项硬确认关卡 + 额度预算规划**（优先 ≤4 段留修复余量）+ 断点续跑 |
| **成片质感** | 直接拼接易出现肤色/色温色差与接缝爆音 | **零依赖 `koubo_tools.py`**：接缝检查 + **区域 Lab 3D LUT 色彩匹配** + 48kHz / 15ms 微淡入淡出 |
| **工程稳定性** | 本地脚本联网易触发 Sentinel 外联审批中断 | 强制离线环境变量（`HF_HUB_OFFLINE=1` / `DO_NOT_TRACK=1`），指标全按 `ffprobe` 实测汇报 |

---

## 目录结构

```text
muse-digital-human/
├── SKILL.md                          # 核心 6 步端到端工作流与 7 条铁律
├── skill.yaml                        # Skill 元信息清单
├── references/
│   ├── prompt-template.md            # 单段首尾帧同图提示词、跨段锚定与拼音修复模板
│   └── voice-and-style-guide.md      # 7 维声音锁定块标准、实测路径与语速估算表
└── scripts/
    └── koubo_tools.py                # 零第三方依赖配套工具（Python 3.9+ & ffmpeg/ffprobe）
```

---

## 快速使用

### 1. 安装到 Muse（推荐）

将本仓库打包为 `.zip`（或克隆后直接上传），在 `https://muse.ai/` 聊天框点击 `+` 上传并发送：

```text
请将附件 muse-digital-human 解压并永久安装到你安全虚拟机的技能目录（优先放进你默认自动发现的 skills 目录，若无则放进 ~/workspace/skills/muse-digital-human/），并验证 scripts/koubo_tools.py 可正常运行。
以后我在新旁聊中说「用 muse-digital-human 做数字人口播」并提供定稿图与口播稿时，严格按其中 SKILL.md 的 6 步流程与铁律执行（先输出 6 项生成前确认清单待我同意后再生成）。
```

### 2. 安装到 Antigravity / Claude Code / Codex 等支持 `SKILL.md` 的 Agent

```bash
git clone https://github.com/towardsyoung/muse-digital-human.git ~/.agents/skills/muse-digital-human
```

### 3. 配套脚本 `scripts/koubo_tools.py` 子命令

零第三方 Python 依赖，仅需 `python3`（3.9+）与 `ffmpeg` / `ffprobe`：

```bash
# 1. 校验分镜 JSON 与原口播稿逐字一致性及单段时长合法性（4–30s）
python3 scripts/koubo_tools.py validate-storyboard storyboard.json --script-file script.txt

# 2. 单段视频质检（实测时长、分辨率、音轨与结尾静音检测）
python3 scripts/koubo_tools.py inspect-clip shots/01/raw.mp4

# 3. 相邻两段接缝跳变与色差检测（输出左右并排对比图）
python3 scripts/koubo_tools.py check-seam shots/01/video.mp4 shots/02/video.mp4 --out-image seams/seam_01_02.png

# 4. 区域 Lab 3D LUT 色彩匹配 + 接缝静音微裁与无缝合成（保留无调色备份）
python3 scripts/koubo_tools.py concat final.mp4 shots/01/video.mp4 shots/02/video.mp4 \
  --trim-seam-still 0.15 --audio-fade-ms 15
```

---

## 适用边界

- **适用**：单人固定机位数字人口播（新闻速递、知识科普、IP 观点、产品讲解等）。
- **不适用**：多角色短剧分镜、空镜混剪、纯文生图或无人物出镜的配音解说视频。
