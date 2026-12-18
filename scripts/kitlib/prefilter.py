"""Low-false-positive deterministic pre-filters before invoking visual LLMs (R3 / R4 / model preview).

Rejects obviously broken images immediately in Python:
- Pure black / severely underexposed frames
- Pure white / overexposed frames
- Flat monochrome frames (camera buried inside wall / single color slab)
- Missing-texture Source magenta-black checkerboard dominance
- Target region completely outside camera frustum (R3)
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image


def check_image_health(image_path: Path) -> list[str]:
    """Check an RGB image for fatal rendering defects without false positives on dim/night scenes."""
    issues: list[str] = []
    try:
        with Image.open(image_path) as im:
            rgb = np.asarray(im.convert("RGB"), dtype=np.float32)
    except Exception as e:
        return [f"图片无法读取：{e}"]
    if rgb.size == 0 or rgb.shape[0] < 16 or rgb.shape[1] < 16:
        return ["图片尺寸异常过小"]

    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    mean_l = float(lum.mean())
    std_l = float(lum.std())
    p95_l = float(np.percentile(lum, 95))

    if mean_l < 4.0 and p95_l < 12.0:
        issues.append(f"画面全黑/严重过暗（均值 {mean_l:.1f}，95分位 {p95_l:.1f}）")
    elif mean_l > 250.0 and std_l < 5.0:
        issues.append(f"画面过曝纯白（均值 {mean_l:.1f}，标准差 {std_l:.1f}）")
    elif std_l < 2.5:
        issues.append(f"画面为纯单色/贴墙死角（亮度标准差 {std_l:.2f}）")

    magenta = (rgb[:, :, 0] > 210) & (rgb[:, :, 2] > 210) & (rgb[:, :, 1] < 40)
    mag_share = float(magenta.mean())
    if mag_share > 0.08:
        issues.append(f"疑似缺材质品红棋盘格占比 {mag_share:.1%}（阈值 8%）")

    return issues


def target_in_frustum(cam_pos: tuple[float, float, float], yaw_deg: float, pitch_deg: float,
                      fov_deg: float, target_points: list[tuple[float, float, float]],
                      aspect: float = 16.0 / 10.0) -> bool:
    """Check whether at least one point of target_points falls inside the camera view frustum."""
    if not target_points:
        return True
    yr, pr = math.radians(yaw_deg), math.radians(pitch_deg)
    fwd = np.array([math.cos(pr) * math.cos(yr), math.cos(pr) * math.sin(yr), -math.sin(pr)], dtype=float)
    world_up = np.array([0.0, 0.0, 1.0], dtype=float)
    right = np.cross(fwd, world_up)
    rn = float(np.linalg.norm(right))
    right = right / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
    up = np.cross(right, fwd)
    half_h = math.tan(math.radians(max(10.0, min(160.0, fov_deg)) / 2.0))
    half_v = half_h / max(aspect, 0.5)
    cp = np.array(cam_pos, dtype=float)
    for tp in target_points:
        v = np.array(tp, dtype=float) - cp
        z = float(np.dot(v, fwd))
        if z <= 1.0:
            continue
        x = abs(float(np.dot(v, right))) / z
        y = abs(float(np.dot(v, up))) / z
        if x <= half_h * 1.05 and y <= half_v * 1.05:
            return True
    return False
