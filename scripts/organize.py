"""
按 SPU 分目录、按「角度-颜色-序号」命名归档，颜色名从实测色值反推。

为什么颜色要实测而不是照抄标注：
1688 卖家的颜色命名不可靠（「米咖」和「米咖色」是同一色两种写法），
人工目测也会错 —— 实测中我把一张 L*79 a*4 b*24（浅卡其）标成了 army-green。
所以这里用 k-means 主色聚类反推颜色名，标注只用来提供 spu / angle / is_scene。

输入 labels.json 格式（由人或视觉模型看 contact-sheet 后产出）：
[
  {"file":"01e7ad29b5.jpg","spu":"moon","angle":"front","is_scene":false,
   "has_text":true,"note":"白底+商品信息表格"},
  ...
]

用法: python3 organize.py <目录>      # 需要 raw/ 与 labels.json
"""
import collections
import json
import os
import shutil
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from color_fix import srgb2lab, dominant_lab, main_body  # noqa: E402

ANGLES = ("front", "three-quarter", "side", "back", "top", "detail", "scene")


def name_color(lab):
    """L*a*b* → 颜色名。阈值按户外用品常见色系定，不是通用色卡。"""
    L, a, b = lab
    C = (a * a + b * b) ** 0.5
    if C < 8:
        return "black" if L < 30 else ("grey" if L < 70 else "white")
    h = np.degrees(np.arctan2(b, a)) % 360
    if 90 <= h < 170:
        return "olive" if L < 60 else ("army-green" if L < 72 else "khaki")
    if 170 <= h < 260:
        return "teal" if L < 60 else "light-blue"
    if 260 <= h < 330:
        return "purple"
    if h < 25 or h >= 330:
        return "red" if L < 60 else "pink"
    if L < 50:
        return "brown"
    return "tan" if C > 30 else "beige"


def measure_color(path):
    """裁掉四周标签区再测主色。1688 原图边缘常有促销文案和规格表。"""
    im = Image.open(path).convert("RGB")
    W, H = im.size
    cx, cy = int(W * 0.18), int(H * 0.14)
    a = np.asarray(im.crop((cx, cy, W - cx, H - int(H * 0.22))))
    body = main_body(a)
    if body.sum() < 500:
        return None
    return dominant_lab(srgb2lab(a)[body])


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    root = sys.argv[1]
    lp = os.path.join(root, "labels.json")
    if not os.path.exists(lp):
        print(f"缺 {lp} —— 先跑 analyze_images.py，看拼图后写标注")
        return 1
    labels = json.load(open(lp))

    out_root = os.path.join(root, "classified")
    if os.path.exists(out_root):
        shutil.rmtree(out_root)

    counter = collections.Counter()
    manifest = []
    for lb in labels:
        src = os.path.join(root, "raw", lb["file"])
        if not os.path.exists(src):
            print(f"  缺图 {lb['file']}")
            continue
        angle = lb.get("angle", "front")
        if lb.get("is_scene"):
            angle = "scene"
        if angle not in ANGLES:
            print(f"  ⚠ 未知角度 {angle}，按 front 处理")
            angle = "front"

        lab = measure_color(src)
        color = name_color(lab) if lab is not None else "unknown"
        labeled = lb.get("color")

        spu = "spu-" + lb["spu"]
        key = (spu, angle, color)
        counter[key] += 1
        fn = f"{angle}-{color}-{counter[key]}.jpg"
        d = os.path.join(out_root, spu)
        os.makedirs(d, exist_ok=True)
        shutil.copy(src, os.path.join(d, fn))

        manifest.append({
            "src": lb["file"], "spu": spu, "file": fn,
            "angle": angle, "color_measured": color, "color_labeled": labeled,
            "lab": [round(float(x), 1) for x in lab] if lab is not None else None,
            "is_scene": bool(lb.get("is_scene")),
            "has_text": bool(lb.get("has_text")),
            "note": lb.get("note", ""),
        })
        flag = " ⚠改名" if labeled and labeled != color else ""
        print(f"  {spu:14s} {fn:30s} L*a*b*="
              f"{np.round(lab,1) if lab is not None else '?'}{flag}")

    with open(os.path.join(out_root, "manifest.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    renamed = sum(1 for m in manifest
                  if m["color_labeled"] and m["color_labeled"] != m["color_measured"])
    print(f"\n归档 {len(manifest)} 张到 {len(set(m['spu'] for m in manifest))} 个 SPU"
          f"，实测纠正颜色 {renamed} 处")
    print(f"清单 → {out_root}/manifest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
