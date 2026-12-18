#!/usr/bin/env python3
"""muse-digital-human 配套工具脚本（兼容 Python 3.9+，零第三方依赖，仅依赖 ffmpeg/ffprobe）。

子命令：
  validate-storyboard  校验分镜 JSON 的逐字台词一致性、单段时长合法性与结构完整性
  inspect-clip         单段视频质检（基础参数、音轨完整性、尾部静音/截断检测）
  check-seam           检测相邻两段接缝处的跳变与色差，并输出左右并排对比图
  concat               多段统一规格合成（支持区域 Lab 3D LUT 色彩匹配与接缝静默微裁）
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ----------------------------- 通用工具 -----------------------------


def run_cmd(cmd: Sequence[str], binary: bool = False) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"命令执行失败 ({proc.returncode}): {' '.join(cmd)}\n{err}")
    if not binary:
        proc.stdout = proc.stdout.decode("utf-8", errors="replace")  # type: ignore[assignment]
        proc.stderr = proc.stderr.decode("utf-8", errors="replace")  # type: ignore[assignment]
    return proc


def require_ffmpeg() -> Tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("未在 PATH 中找到 ffmpeg 或 ffprobe，请先安装 ffmpeg（如 brew install ffmpeg）。")
    return ffmpeg, ffprobe


def normalize_alnum(text: str) -> str:
    """只保留字母、数字与汉字，去除标点、空白和符号，用于严格逐字比对。"""
    return "".join(ch for ch in text if ch.isalnum())


def parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 24.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return float(num) / d if d else 24.0
    return float(rate_str)


def probe_video(path: str) -> Dict[str, Any]:
    _, ffprobe = require_ffmpeg()
    proc = run_cmd([
        ffprobe, "-v", "error",
        "-show_entries", "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,sample_rate,channels",
        "-show_entries", "format=duration,size",
        "-of", "json",
        path,
    ])
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise RuntimeError(f"视频文件不含有效视频流: {path}")
    duration = float(data.get("format", {}).get("duration") or 0.0)
    fps = parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "24/1")
    return {
        "path": str(Path(path).resolve()),
        "width": int(v_stream.get("width") or 0),
        "height": int(v_stream.get("height") or 0),
        "fps": round(fps, 3),
        "duration": round(duration, 3),
        "video_codec": v_stream.get("codec_name", ""),
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name", "") if a_stream else None,
        "sample_rate": int(a_stream.get("sample_rate") or 0) if a_stream else None,
        "channels": int(a_stream.get("channels") or 0) if a_stream else None,
    }


def detect_silences(path: str, noise_db: float = -32.0, min_dur: float = 0.15) -> List[Tuple[float, float]]:
    """使用 ffmpeg silencedetect 返回所有静音区间 [(start, end), ...]。"""
    ffmpeg, _ = require_ffmpeg()
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats", "-i", path,
            "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
            "-f", "null", "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    stderr = proc.stderr.decode("utf-8", errors="replace")
    starts = [float(m.group(1)) for m in re.finditer(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(m.group(1)) for m in re.finditer(r"silence_end:\s*([0-9.]+)", stderr)]
    intervals: List[Tuple[float, float]] = []
    for idx, st in enumerate(starts):
        if idx < len(ends):
            intervals.append((st, ends[idx]))
        else:
            intervals.append((st, -1.0))  # 一直静音到结尾
    return intervals


def measure_boundary_silence(path: str, duration: float, noise_db: float = -32.0) -> Tuple[float, float]:
    """返回 (开头连续静音秒数, 结尾连续静音秒数)。"""
    intervals = detect_silences(path, noise_db=noise_db, min_dur=0.12)
    leading = 0.0
    trailing = 0.0
    for st, en in intervals:
        real_end = duration if en < 0 else en
        if st <= 0.08:
            leading = max(leading, real_end)
        if en < 0 or (duration - real_end) <= 0.08:
            trailing = max(trailing, max(0.0, duration - st))
    return round(leading, 3), round(trailing, 3)


# ----------------------------- 色彩空间与 Lab 工具 -----------------------------

Lab = Tuple[float, float, float]


def _srgb_to_linear(v: float) -> float:
    n = v / 255.0
    return n / 12.92 if n <= 0.04045 else ((n + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(v: float) -> float:
    n = max(0.0, min(1.0, v))
    return 255.0 * (n * 12.92 if n <= 0.0031308 else 1.055 * (n ** (1.0 / 2.4)) - 0.055)


def rgb_to_lab(r: float, g: float, b: float) -> Lab:
    rl = _srgb_to_linear(r)
    gl = _srgb_to_linear(g)
    bl = _srgb_to_linear(b)
    x = (0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl) / 0.95047
    y = 0.2126729 * rl + 0.7151522 * gl + 0.072175 * bl
    z = (0.0193339 * rl + 0.119192 * gl + 0.9503041 * bl) / 1.08883
    fx = x ** (1.0 / 3.0) if x > 0.008856 else 7.787 * x + 16.0 / 116.0
    fy = y ** (1.0 / 3.0) if y > 0.008856 else 7.787 * y + 16.0 / 116.0
    fz = z ** (1.0 / 3.0) if z > 0.008856 else 7.787 * z + 16.0 / 116.0
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def lab_to_rgb(lab: Lab) -> Tuple[float, float, float]:
    l_val, a_val, b_val = lab
    fy = (l_val + 16.0) / 116.0
    fx = fy + a_val / 500.0
    fz = fy - b_val / 200.0

    def inv(n: float) -> float:
        n3 = n ** 3
        return n3 if n3 > 0.008856 else (n - 16.0 / 116.0) / 7.787

    x = 0.95047 * inv(fx)
    y = inv(fy)
    z = 1.08883 * inv(fz)
    return (
        _linear_to_srgb(3.2404542 * x - 1.5371385 * y - 0.4985314 * z),
        _linear_to_srgb(-0.969266 * x + 1.8760108 * y + 0.041556 * z),
        _linear_to_srgb(0.0556434 * x - 0.2040259 * y + 1.0572252 * z),
    )


def _median(vals: List[float]) -> float:
    vals.sort()
    mid = len(vals) // 2
    if len(vals) % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def sample_rgb_frame(path: str, second: Optional[float], width: int, height: int) -> bytes:
    """从图片或视频指定时间点采样缩放后的 rgb24 原始字节。"""
    ffmpeg, _ = require_ffmpeg()
    cmd = [ffmpeg, "-v", "error"]
    if second is not None:
        cmd.extend(["-ss", f"{second:.3f}"])
    cmd.extend([
        "-i", path,
        "-frames:v", "1",
        "-vf", f"scale={width}:{height}:flags=area,format=rgb24",
        "-f", "rawvideo", "pipe:1",
    ])
    proc = run_cmd(cmd, binary=True)
    expected = width * height * 3
    if len(proc.stdout) < expected:
        raise RuntimeError(f"采样帧数据不足: {path} (got {len(proc.stdout)}, expected {expected})")
    return proc.stdout[:expected]


def analyze_video_regions(path: str, role: str) -> Dict[str, Lab]:
    """复刻 voiceover 区域 Lab 色彩统计（兼容 9:16 竖屏与 16:9 横屏）。"""
    info = probe_video(path)
    duration = info["duration"]
    is_landscape = info["width"] >= info["height"]
    aw, ah = (214, 120) if is_landscape else (120, 214)

    positions = [0.35, 0.55, 0.70, 0.82, 0.92] if role == "reference" else [0.06, 0.14, 0.28, 0.50, 0.75]
    regions: Dict[str, List[Lab]] = {"neutral": [], "skin": [], "wall": [], "global": []}

    for pos in positions:
        sec = max(0.1, min(max(0.1, duration - 0.2), duration * pos))
        raw = sample_rgb_frame(path, sec, aw, ah)
        for y in range(ah):
            ny = y / ah
            row_off = y * aw * 3
            for x in range(aw):
                nx = x / aw
                off = row_off + x * 3
                r, g, b = raw[off], raw[off + 1], raw[off + 2]
                mx = r if r >= g and r >= b else (g if g >= b else b)
                mn = r if r <= g and r <= b else (g if g <= b else b)
                sat = (mx - mn) / mx if mx else 0.0
                lab = rgb_to_lab(r, g, b)
                if 12.0 < lab[0] < 96.0:
                    regions["global"].append(lab)
                if 0.18 < nx < 0.82 and 0.43 < ny < 0.83 and lab[0] > 52.0 and sat < 0.2:
                    regions["neutral"].append(lab)
                cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
                cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
                if (
                    0.27 < nx < 0.73 and 0.12 < ny < 0.52 and lab[0] > 35.0
                    and 76.0 < cb < 128.0 and 132.0 < cr < 178.0 and r > g > b
                ):
                    regions["skin"].append(lab)
                in_wall = ((0.02 < nx < 0.28) or (0.67 < nx < 0.93)) and 0.05 < ny < 0.36
                if in_wall and 25.0 < lab[0] < 82.0 and sat < 0.38:
                    regions["wall"].append(lab)

    def summarize(vals: List[Lab], fallback: Lab) -> Lab:
        if len(vals) < 80:
            return fallback
        return (
            _median([v[0] for v in vals]),
            _median([v[1] for v in vals]),
            _median([v[2] for v in vals]),
        )

    global_med = summarize(regions["global"], (50.0, 0.0, 0.0))
    return {
        "global": global_med,
        "neutral": summarize(regions["neutral"], global_med),
        "skin": summarize(regions["skin"], global_med),
        "wall": summarize(regions["wall"], global_med),
    }


def build_lab_corrections(reference: Dict[str, Lab], target: Dict[str, Lab]) -> Dict[str, Lab]:
    limits = (8.0, 6.0, 6.0)
    out: Dict[str, Lab] = {}
    for name in ("neutral", "skin", "wall", "global"):
        ref_v = reference[name]
        tgt_v = target[name]
        out[name] = (
            max(-limits[0], min(limits[0], ref_v[0] - tgt_v[0])),
            max(-limits[1], min(limits[1], ref_v[1] - tgt_v[1])),
            max(-limits[2], min(limits[2], ref_v[2] - tgt_v[2])),
        )
    return out


def _similarity(lab: Lab, center: Lab, scales: Lab) -> float:
    acc = 0.0
    for i in range(3):
        d = (lab[i] - center[i]) / scales[i]
        acc += d * d
    return math.exp(-acc)


def write_color_cube(path: str, target: Dict[str, Lab], corrections: Dict[str, Lab]) -> None:
    size = 17
    lines = [
        'TITLE "muse digital human regional Lab color match"',
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    names = ("neutral", "skin", "wall", "global")
    for b_idx in range(size):
        b_val = b_idx * 255.0 / (size - 1)
        for g_idx in range(size):
            g_val = g_idx * 255.0 / (size - 1)
            for r_idx in range(size):
                r_val = r_idx * 255.0 / (size - 1)
                lab = rgb_to_lab(r_val, g_val, b_val)
                edge_fade = min(1.0, max(0.0, (lab[0] - 5.0) / 15.0), max(0.0, (98.0 - lab[0]) / 12.0))
                weights = {
                    "global": 0.18,
                    "neutral": 1.2 * _similarity(lab, target["neutral"], (24.0, 10.0, 12.0)),
                    "skin": 1.6 * _similarity(lab, target["skin"], (22.0, 13.0, 15.0)),
                    "wall": 0.9 * _similarity(lab, target["wall"], (25.0, 14.0, 16.0)),
                }
                total_w = sum(weights.values())
                corr = [
                    sum(corrections[n][ch] * weights[n] for n in names) / total_w
                    for ch in range(3)
                ]
                mapped = lab_to_rgb((
                    lab[0] + corr[0] * edge_fade,
                    lab[1] + corr[1] * edge_fade,
                    lab[2] + corr[2] * edge_fade,
                ))
                lines.append(" ".join(f"{max(0.0, min(1.0, c / 255.0)):.7f}" for c in mapped))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------- 子命令实现 -----------------------------


def allowed_durations(mode: str, model: str) -> Tuple[List[int], str]:
    return list(range(4, 31)), "4-30s（Muse Video 单段 4-30s，少段数优先，推荐 15-25s）"


def cmd_validate_storyboard(args: argparse.Namespace) -> int:
    sb_path = Path(args.storyboard)
    board = json.loads(sb_path.read_text(encoding="utf-8"))
    errors: List[str] = []
    warnings: List[str] = []

    mode = str(board.get("mode", "muse-video"))
    valid_modes = ("muse-video",)
    if mode not in valid_modes:
        errors.append(f"未知 mode: {mode}，仅允许 {', '.join(valid_modes)}")

    model = str(board.get("model", "muse-video-2.0-par"))
    aspect = str(board.get("aspect_ratio", "16:9"))
    if aspect not in ("9:16", "16:9", "1:1", "4:3", "3:4"):
        errors.append(f"不支持的画幅 aspect_ratio: {aspect}，可选 16:9 / 9:16 / 1:1 / 4:3 / 3:4")

    stance = str(board.get("stance", "")).strip()
    if stance not in ("坐", "站"):
        errors.append(f"全片姿态 stance 必须为 '坐' 或 '站'，当前为: {stance!r}")

    shots = board.get("shots")
    if not isinstance(shots, list) or not shots:
        errors.append("shots 必须为非空数组")
        print(json.dumps({"ok": False, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 1

    valid_durs, dur_desc = allowed_durations(mode, model)
    all_dialogues: List[str] = []

    for i, shot in enumerate(shots, start=1):
        idx = shot.get("index")
        if idx != i:
            errors.append(f"第 {i} 项 index={idx} 不连续")
        dlg = str(shot.get("dialogue", "")).strip()
        if not dlg:
            errors.append(f"第 {i} 段台词为空")
        all_dialogues.append(dlg)

        dur = shot.get("duration_sec")
        if not isinstance(dur, int) or dur not in valid_durs:
            errors.append(f"第 {i} 段 duration_sec={dur} 不符合 {model} ({mode}) 允许范围 {dur_desc}")

        if str(shot.get("stance", stance)) != stance:
            errors.append(f"第 {i} 段姿态与全片姿态({stance})不一致")

        if not str(shot.get("end_frame", "")).strip():
            errors.append(f"第 {i} 段缺少 end_frame 收口描述")

        cont = str(shot.get("continuity", ""))
        if i == 1 and cont != "开篇":
            errors.append(f"第 1 段 continuity 应为 '开篇'，当前为 {cont!r}")

        # 语速粗查预警（防止单段台词塞太满导致末尾被截断）
        char_count = len(normalize_alnum(dlg))
        if isinstance(dur, int) and dur > 0:
            effective_speech_sec = max(1.0, dur - 0.8)  # 扣除 0.3s 起势 + 0.5s 静默收口
            cps = char_count / effective_speech_sec
            if cps > 7.2:
                warnings.append(
                    f"第 {i} 段台词 {char_count} 字 / {dur}s（有效约 {cps:.1f} 字/秒），偏快，容易导致末字截断，建议延长时长或重切"
                )

    # 逐字一致性硬校验
    script_text: Optional[str] = None
    if args.script_file:
        script_text = Path(args.script_file).read_text(encoding="utf-8")
    elif board.get("script"):
        script_text = str(board["script"])

    if script_text is not None:
        expected_norm = normalize_alnum(script_text)
        actual_norm = normalize_alnum("".join(all_dialogues))
        if expected_norm != actual_norm:
            # 寻找首个差异点
            pos = 0
            limit = min(len(expected_norm), len(actual_norm))
            while pos < limit and expected_norm[pos] == actual_norm[pos]:
                pos += 1
            exp_snip = expected_norm[max(0, pos - 8):pos + 12]
            act_snip = actual_norm[max(0, pos - 8):pos + 12]
            errors.append(
                f"分镜台词与原口播稿逐字不一致（原文 {len(expected_norm)} 字，分镜 {len(actual_norm)} 字，"
                f"首个差异在位置 {pos}：原文 '...{exp_snip}...' vs 分镜 '...{act_snip}...')"
            )

    result = {
        "ok": len(errors) == 0,
        "mode": mode,
        "model": model,
        "shot_count": len(shots),
        "total_duration_sec": sum(int(s.get("duration_sec", 0)) for s in shots),
        "errors": errors,
        "warnings": warnings,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def extract_last_frame(video_path: str, dest_png: str) -> None:
    ffmpeg, _ = require_ffmpeg()
    run_cmd([
        ffmpeg, "-y", "-sseof", "-1", "-i", video_path,
        "-map", "0:v:0", "-an",
        "-fps_mode", "passthrough",
        "-update", "1",
        dest_png,
    ])


def extract_first_frame(video_path: str, dest_png: str) -> None:
    ffmpeg, _ = require_ffmpeg()
    run_cmd([
        ffmpeg, "-y", "-i", video_path,
        "-map", "0:v:0", "-an",
        "-frames:v", "1",
        dest_png,
    ])


def cmd_inspect_clip(args: argparse.Namespace) -> int:
    video = str(Path(args.video).resolve())
    info = probe_video(video)
    warnings: List[str] = []
    status = "ok"

    leading = 0.0
    trailing = 0.0
    if not info["has_audio"]:
        status = "error_no_audio"
        warnings.append("视频缺少音轨，需重新生成或检查下载文件。")
    else:
        leading, trailing = measure_boundary_silence(video, info["duration"], noise_db=args.noise_db)
        if trailing < args.min_tail_silence:
            status = "warn_truncated"
            warnings.append(
                f"结尾静音仅 {trailing:.2f}s（低于 {args.min_tail_silence:.2f}s），疑似最后几个字被截断，请试听确认。"
            )

    print(json.dumps({
        "status": status,
        "video": info,
        "leading_silence_sec": leading,
        "trailing_silence_sec": trailing,
        "warnings": warnings,
    }, ensure_ascii=False, indent=2))
    return 0 if status != "error_no_audio" else 1


def _frame_metrics(raw_a: bytes, raw_b: bytes, w: int, h: int) -> Dict[str, float]:
    n = w * h
    rgb_diff_sum = 0.0
    lab_de_sum = 0.0
    center_de_sum = 0.0
    center_n = 0

    gray_a = [0.0] * n
    gray_b = [0.0] * n

    for y in range(h):
        ny = y / h
        row = y * w
        for x in range(w):
            nx = x / w
            idx = row + x
            off = idx * 3
            ra, ga, ba = raw_a[off], raw_a[off + 1], raw_a[off + 2]
            rb, gb, bb = raw_b[off], raw_b[off + 1], raw_b[off + 2]
            rgb_diff_sum += (abs(ra - rb) + abs(ga - gb) + abs(ba - bb)) / 3.0
            gray_a[idx] = 0.299 * ra + 0.587 * ga + 0.114 * ba
            gray_b[idx] = 0.299 * rb + 0.587 * gb + 0.114 * bb

            # 隔像素算 Lab ΔE，保持速度极快且统计等价
            if (x & 1) == 0 and (y & 1) == 0:
                la = rgb_to_lab(ra, ga, ba)
                lb = rgb_to_lab(rb, gb, bb)
                de = math.sqrt((la[0] - lb[0]) ** 2 + (la[1] - lb[1]) ** 2 + (la[2] - lb[2]) ** 2)
                lab_de_sum += de
                if 0.25 < nx < 0.75 and 0.15 < ny < 0.75:
                    center_de_sum += de
                    center_n += 1

    # 简易 Sobel/差分边缘差异，衡量人物构图轮廓是否位移跳变
    edge_diff_sum = 0.0
    edge_n = 0
    for y in range(1, h - 1):
        row = y * w
        for x in range(1, w - 1):
            idx = row + x
            ea = abs(gray_a[idx + 1] - gray_a[idx - 1]) + abs(gray_a[idx + w] - gray_a[idx - w])
            eb = abs(gray_b[idx + 1] - gray_b[idx - 1]) + abs(gray_b[idx + w] - gray_b[idx - w])
            edge_diff_sum += abs(ea - eb)
            edge_n += 1

    lab_samples = ((w + 1) // 2) * ((h + 1) // 2)
    return {
        "rgb_mae": round(rgb_diff_sum / n, 2),
        "edge_diff": round(edge_diff_sum / max(1, edge_n), 2),
        "lab_delta_e": round(lab_de_sum / max(1, lab_samples), 2),
        "center_lab_delta_e": round(center_de_sum / max(1, center_n), 2),
    }


def cmd_check_seam(args: argparse.Namespace) -> int:
    ffmpeg, _ = require_ffmpeg()
    va = str(Path(args.video_a).resolve())
    vb = str(Path(args.video_b).resolve())
    info_a = probe_video(va)
    info_b = probe_video(vb)

    is_landscape = info_a["width"] >= info_a["height"]
    aw, ah = (214, 120) if is_landscape else (120, 214)

    with tempfile.TemporaryDirectory(prefix="koubo_seam_") as td:
        last_a = os.path.join(td, "last_a.png")
        first_b = os.path.join(td, "first_b.png")
        extract_last_frame(va, last_a)
        extract_first_frame(vb, first_b)

        raw_a = sample_rgb_frame(last_a, None, aw, ah)
        raw_b = sample_rgb_frame(first_b, None, aw, ah)
        metrics = _frame_metrics(raw_a, raw_b, aw, ah)

        if args.out_image:
            out_img = Path(args.out_image).resolve()
            out_img.parent.mkdir(parents=True, exist_ok=True)
            # 统一高度、中间加 6px 白色分隔线左右拼接，无需字体依赖
            target_h = info_a["height"]
            filter_complex = (
                f"[0:v]scale=-2:{target_h},pad=iw+6:ih:0:0:white[left];"
                f"[1:v]scale=-2:{target_h}[right];"
                f"[left][right]hstack=inputs=2"
            )
            run_cmd([
                ffmpeg, "-y", "-i", last_a, "-i", first_b,
                "-filter_complex", filter_complex,
                "-frames:v", "1",
                str(out_img),
            ])
            comparison_path = str(out_img)
        else:
            comparison_path = None

    # 判定逻辑
    if metrics["edge_diff"] >= 16.0 or metrics["rgb_mae"] >= 26.0:
        verdict = "jump_detected"
        advice = "接缝处画面或人物构图跳变明显，请查看对比图并考虑重做后一段（或检查首尾帧/线稿绑定）。"
    elif metrics["lab_delta_e"] >= 4.5 or metrics["center_lab_delta_e"] >= 5.0:
        verdict = "minor_color_shift"
        advice = "构图连续但存在轻微色温/亮度偏移，建议合成时保持区域 Lab 色彩匹配开启。"
    else:
        verdict = "smooth"
        advice = "接缝画面与色彩衔接自然。"

    # 附加检查规格一致性
    spec_warnings: List[str] = []
    if info_a["width"] != info_b["width"] or info_a["height"] != info_b["height"]:
        spec_warnings.append(
            f"分辨率不一致: {info_a['width']}x{info_a['height']} vs {info_b['width']}x{info_b['height']}（合成时将自动统一到第 1 段规格）"
        )

    print(json.dumps({
        "verdict": verdict,
        "advice": advice,
        "metrics": metrics,
        "comparison_image": comparison_path,
        "spec_warnings": spec_warnings,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_concat(args: argparse.Namespace) -> int:
    ffmpeg, _ = require_ffmpeg()
    clips = [str(Path(c).resolve()) for c in args.clips]
    if not clips:
        raise RuntimeError("至少需要 1 个输入视频。")

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    infos = [probe_video(c) for c in clips]
    ref_w, ref_h = infos[0]["width"], infos[0]["height"]
    ref_fps = infos[0]["fps"]

    # 单段直接复制即可
    if len(clips) == 1:
        shutil.copy2(clips[0], str(out_path))
        print(json.dumps({
            "ok": True,
            "output": str(out_path),
            "clips": 1,
            "color_match_applied": False,
            "reason": "single_clip",
        }, ensure_ascii=False, indent=2))
        return 0

    # 先保留直拼/无调色备份（如需）
    original_backup: Optional[str] = None
    if args.keep_original:
        original_backup = str(out_path.with_name(out_path.stem + "-original.mp4"))

    # 计算接缝静默微裁区间（仅在静音范围内裁切，不伤语音）
    trims: List[Tuple[float, float]] = []
    max_trim = max(0.0, float(args.trim_seam_still))
    for i, (clip, info) in enumerate(zip(clips, infos)):
        dur = info["duration"]
        start_t = 0.0
        end_t = dur
        if max_trim > 0.0 and info["has_audio"]:
            leading, trailing = measure_boundary_silence(clip, dur)
            if i > 0 and leading > 0.08:
                start_t = min(max_trim, max(0.0, leading - 0.05))
            if i < len(clips) - 1 and trailing > 0.08:
                cut_tail = min(max_trim, max(0.0, trailing - 0.05))
                end_t = max(start_t + 0.5, dur - cut_tail)
        trims.append((round(start_t, 3), round(end_t, 3)))

    def render_concat(dest_file: str, cubes: List[Optional[str]]) -> None:
        cmd = [ffmpeg, "-y"]
        for c in clips:
            cmd.extend(["-i", c])

        fade_sec = max(0.0, float(args.audio_fade_ms) / 1000.0)
        graph: List[str] = []
        concat_inputs: List[str] = []

        for idx, (info, (st, en)) in enumerate(zip(infos, trims)):
            seg_dur = max(0.1, en - st)
            v_filters = [
                f"trim=start={st:.3f}:end={en:.3f}",
                "setpts=PTS-STARTPTS",
                f"scale={ref_w}:{ref_h}:force_original_aspect_ratio=decrease",
                f"pad={ref_w}:{ref_h}:(ow-iw)/2:(oh-ih)/2",
                f"fps={ref_fps}",
                "setsar=1",
            ]
            if cubes[idx]:
                # Windows/POSIX 路径转义冒号与单引号
                escaped = str(cubes[idx]).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
                v_filters.append(f"lut3d=file='{escaped}':interp=tetrahedral")
            v_filters.append("format=yuv420p")
            graph.append(f"[{idx}:v]{','.join(v_filters)}[v{idx}]")

            if info["has_audio"]:
                a_filters = [
                    f"atrim=start={st:.3f}:end={en:.3f}",
                    "asetpts=PTS-STARTPTS",
                    "aresample=48000:async=1:first_pts=0",
                    "aformat=sample_fmts=fltp:channel_layouts=stereo",
                ]
                if fade_sec > 0:
                    if idx > 0:
                        a_filters.append(f"afade=t=in:st=0:d={fade_sec:.3f}")
                    if idx < len(clips) - 1:
                        fade_out_st = max(0.0, seg_dur - fade_sec)
                        a_filters.append(f"afade=t=out:st={fade_out_st:.3f}:d={fade_sec:.3f}")
                graph.append(f"[{idx}:a]{','.join(a_filters)}[a{idx}]")
            else:
                graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={seg_dur:.3f}[a{idx}]")

            concat_inputs.append(f"[v{idx}][a{idx}]")

        graph.append(f"{''.join(concat_inputs)}concat=n={len(clips)}:v=1:a=1[v][a]")
        tmp_out = str(Path(dest_file).with_name(f".tmp-{uuid.uuid4().hex[:8]}.mp4"))
        cmd.extend([
            "-filter_complex", ";".join(graph),
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "16",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart",
            tmp_out,
        ])
        try:
            run_cmd(cmd)
            os.replace(tmp_out, dest_file)
        finally:
            if os.path.exists(tmp_out):
                os.unlink(tmp_out)

    # 先生成无调色备份（如果开启）
    if original_backup:
        render_concat(original_backup, [None] * len(clips))

    color_applied = False
    color_error: Optional[str] = None
    corrections_report: List[Optional[Dict[str, Lab]]] = [None]

    if args.no_color_match:
        if original_backup:
            shutil.copy2(original_backup, str(out_path))
        else:
            render_concat(str(out_path), [None] * len(clips))
    else:
        with tempfile.TemporaryDirectory(prefix="koubo_lut_") as td:
            try:
                ref_stats = analyze_video_regions(clips[0], "reference")
                cubes: List[Optional[str]] = [None]
                for idx in range(1, len(clips)):
                    tgt_stats = analyze_video_regions(clips[idx], "target")
                    corr = build_lab_corrections(ref_stats, tgt_stats)
                    cube_file = os.path.join(td, f"match_{idx}.cube")
                    write_color_cube(cube_file, tgt_stats, corr)
                    cubes.append(cube_file)
                    corrections_report.append(corr)
                render_concat(str(out_path), cubes)
                color_applied = True
            except Exception as exc:
                color_error = str(exc)
                if original_backup and os.path.exists(original_backup):
                    shutil.copy2(original_backup, str(out_path))
                else:
                    render_concat(str(out_path), [None] * len(clips))

    final_info = probe_video(str(out_path))
    print(json.dumps({
        "ok": True,
        "output": str(out_path),
        "original_backup": original_backup,
        "clips": len(clips),
        "duration_sec": final_info["duration"],
        "resolution": f"{final_info['width']}x{final_info['height']}",
        "color_match_applied": color_applied,
        "color_match_error": color_error,
        "trims": trims,
    }, ensure_ascii=False, indent=2))
    return 0


# ----------------------------- CLI 入口 -----------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="muse-digital-human 配套校验、质检、接缝核验与区域 Lab 调色合成工具")
    sub = p.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate-storyboard", help="校验分镜 JSON 逐字台词与时长合法性")
    p_val.add_argument("storyboard", help="storyboard.json 路径")
    p_val.add_argument("--script-file", help="原始口播稿文本路径（可选，优先于 JSON 内 script 字段）")
    p_val.set_defaults(func=cmd_validate_storyboard)


    p_ins = sub.add_parser("inspect-clip", help="单段视频基础参数与尾部截断检测")
    p_ins.add_argument("video", help="视频路径")
    p_ins.add_argument("--noise-db", type=float, default=-32.0, help="静音检测阈值 dB（默认 -32）")
    p_ins.add_argument("--min-tail-silence", type=float, default=0.25, help="判定收口正常的最小结尾静音秒数（默认 0.25）")
    p_ins.set_defaults(func=cmd_inspect_clip)

    p_seam = sub.add_parser("check-seam", help="检测两段视频衔接处的画面跳变与色差")
    p_seam.add_argument("video_a", help="前一段视频")
    p_seam.add_argument("video_b", help="后一段视频")
    p_seam.add_argument("--out-image", help="输出左右并排对比图路径（如 seam_01_02.png）")
    p_seam.set_defaults(func=cmd_check_seam)

    p_cat = sub.add_parser("concat", help="多段视频色彩匹配与无缝合成")
    p_cat.add_argument("out", help="输出成片路径（如 final.mp4）")
    p_cat.add_argument("clips", nargs="+", help="按顺序排列的视频分段路径")
    p_cat.add_argument("--no-color-match", action="store_true", help="关闭区域 Lab 色彩匹配")
    p_cat.add_argument("--trim-seam-still", type=float, default=0.0, help="接缝处最大静音微裁秒数（首尾帧模式建议 0.12-0.18）")
    p_cat.add_argument("--audio-fade-ms", type=float, default=15.0, help="接缝处音频微淡入淡出毫秒数（默认 15ms 防爆音）")
    p_cat.add_argument("--no-keep-original", dest="keep_original", action="store_false", default=True, help="不保留无调色对比备份")
    p_cat.set_defaults(func=cmd_concat)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
