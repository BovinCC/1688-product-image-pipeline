"""
分析原图并生成拼图，供人（或视觉模型）一次性看完并标注角度。

输出两样东西：
 1) analysis.json —— 每张图的白底判定、饱和度、边缘密度、墨量（估算文字占比）
 2) contact-sheet.jpg —— 带 #编号 的拼图，一次看完全部，省掉逐张读图的开销

为什么需要人/模型看一遍：1688 的图名是哈希串，角度（正面/侧面/四分之三/细节/场景）
无法从文件名或 EXIF 推断，必须靠视觉判断。

用法: python3 analyze_images.py <目录>      # 目录下需有 raw/
"""
import glob
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw


def analyze_one(path):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im)
    H, W, _ = a.shape

    # 四边 8px 边框 → 判断是否白底
    b = np.concatenate([a[:8].reshape(-1, 3), a[-8:].reshape(-1, 3),
                        a[:, :8].reshape(-1, 3), a[:, -8:].reshape(-1, 3)])
    bm, bstd = b.mean(0), b.std(0).mean()

    mx = a.max(2).astype(float)
    mn = a.min(2).astype(float)
    sat = float(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0).mean())

    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    edge = float((cv2.Canny(g, 80, 180) > 0).mean())
    th = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY_INV, 25, 15)
    ink = float((th > 0).mean())

    return {
        "file": os.path.basename(path), "w": W, "h": H,
        "ratio": round(W / H, 3) if H else None,
        "white_bg": bool(bm.min() > 232 and bstd < 14),
        "border_lum": round(float(bm.mean()), 1),
        "saturation": round(sat, 3),
        "edge_density": round(edge, 4),
        "ink_ratio": round(ink, 3),
    }


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    root = sys.argv[1]
    files = sorted(glob.glob(os.path.join(root, "raw", "*.jpg"))) + \
            sorted(glob.glob(os.path.join(root, "raw", "*.png")))
    if not files:
        print(f"{root}/raw/ 下没有图片")
        return 1

    info = [analyze_one(f) for f in files]
    with open(os.path.join(root, "analysis.json"), "w") as f:
        json.dump(info, f, indent=1)

    print(f"{'#':>3} {'file':16s} {'尺寸':11s} {'白底':5s} {'饱和':6s} {'边缘':7s} {'墨量':6s}")
    for i, d in enumerate(info, 1):
        print(f"{i:>3} {d['file']:16s} {str(d['w'])+'x'+str(d['h']):11s} "
              f"{'是' if d['white_bg'] else '否':5s} {d['saturation']:6.3f} "
              f"{d['edge_density']:7.4f} {d['ink_ratio']:6.3f}")
    print(f"\n白底 {sum(1 for d in info if d['white_bg'])} / "
          f"非白底 {sum(1 for d in info if not d['white_bg'])}")

    cols, t = 4, 300
    rows = (len(info) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * t, rows * t), (250, 250, 250))
    dr = ImageDraw.Draw(sheet)
    for i, d in enumerate(info):
        im = Image.open(os.path.join(root, "raw", d["file"])).convert("RGB").resize((t, t))
        x, y = (i % cols) * t, (i // cols) * t
        sheet.paste(im, (x, y))
        dr.rectangle([x, y, x + 56, y + 22], fill=(0, 0, 0))
        dr.text((x + 6, y + 5), f"#{i+1:02d}", fill=(255, 255, 255))
    out = os.path.join(root, "contact-sheet.jpg")
    sheet.save(out, quality=86)
    print(f"拼图 → {out}  {sheet.size[0]}x{sheet.size[1]}")
    print("\n下一步：看拼图，为每张图标注 spu / color / angle / is_scene，"
          "写成 labels.json，再跑 organize.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
