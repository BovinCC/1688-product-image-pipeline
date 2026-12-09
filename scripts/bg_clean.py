"""
背景净化：清掉生图模型自带的「平涂地面色块」，把背景压成纯白 + 中性柔影。

踩过的两个坑（都是判别特征选错，不是阈值没调好）：
 1) 用「最大连通域之外」判背景 —— 色块通过椅脚与产品连通，被算进主体，清不掉。
 2) 用「亮度 > 0.85」判色块 —— 实测色块比这更深更艳（粉块、土黄块），漏判。

真正有效的判别特征是**平整度**：地面色块是平涂的（局部标准差≈0），
产品面料有纹理和明暗渐变。所以用局部方差分离，再按面积和位置确认。

用法: python3 bg_clean.py <输入> <输出> [--shadow=0.92] [--flat=2.0] [--debug]
"""
import sys
import numpy as np
import cv2
from PIL import Image


def local_std(gray, k=9):
    g = gray.astype(np.float32)
    mu = cv2.blur(g, (k, k))
    mu2 = cv2.blur(g * g, (k, k))
    return np.sqrt(np.maximum(mu2 - mu * mu, 0))


def detect_flat_patch(a, flat_thr=2.0, min_area_frac=0.002):
    """
    找平涂色块：局部方差低 + 有可见颜色 + 不是纯白 + 成片。
    返回布尔掩膜。
    """
    gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    sd = local_std(gray, 9)
    mx = a.max(2).astype(float)
    mn = a.min(2).astype(float)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)

    cand = (sd < flat_thr) & (sat > 0.035) & (mn < 240)
    cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN,
                            np.ones((7, 7), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    H, W = gray.shape
    out = np.zeros((H, W), bool)
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < min_area_frac * H * W:
            continue
        top = stats[i, cv2.CC_STAT_TOP]
        # 地面块一定在画面下半部
        if top < H * 0.45:
            continue
        out |= (lab == i)
    return out


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    src, dst = sys.argv[1], sys.argv[2]
    floor, flat_thr, debug = 0.92, 2.0, False
    for arg in sys.argv[3:]:
        if arg.startswith("--shadow"):
            floor = float(arg.split("=")[1])
        if arg.startswith("--flat"):
            flat_thr = float(arg.split("=")[1])
        if arg == "--debug":
            debug = True

    img = Image.open(src).convert("RGB")
    a = np.asarray(img)
    H, W, _ = a.shape

    patch = detect_flat_patch(a, flat_thr)
    # 把色块连同它周围的渐变边缘一起吃掉
    if patch.any():
        patch = cv2.dilate(patch.astype(np.uint8), np.ones((9, 9), np.uint8), 2).astype(bool)

    mx = a.max(2).astype(float)
    mn = a.min(2).astype(float)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    near_white = mn > 232

    # 产品轮廓 = 有纹理的区域。地面色块及其渐变边缘都是平涂/低纹理，
    # 所以取纹理图的最大连通域再填洞，就是椅子本体（含其平滑内部）。
    gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    textured = (local_std(gray, 7) > 2.5).astype(np.uint8)
    textured = cv2.morphologyEx(textured, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(textured, connectivity=8)
    silhouette = np.zeros((H, W), np.uint8)
    if n > 1:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        silhouette = (lab == big).astype(np.uint8)
        cnts, _ = cv2.findContours(silhouette, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(silhouette, cnts, -1, 1, thickness=cv2.FILLED)
        silhouette = cv2.dilate(silhouette, np.ones((5, 5), np.uint8), 1)
    sil = silhouette.astype(bool)

    bg = patch | near_white | ((sat < 0.05) & (mn > 205)) | (~sil & (mn > 120))

    lum = (a[..., 0] * .2126 + a[..., 1] * .7152 + a[..., 2] * .0722) / 255.0
    bgl = lum[bg]
    lo = float(np.percentile(bgl, 3)) if bgl.size else 0.9
    scaled = np.clip(floor + (lum - lo) * (1 - floor) / max(1e-6, 1 - lo), floor, 1.0)
    scaled = np.where(lum > 0.965, 1.0, scaled)
    grey = (scaled * 255.0)[..., None].repeat(3, 2)

    out = np.where(bg[..., None], grey, a.astype(np.float64)).round().astype(np.uint8)
    Image.fromarray(out).save(dst)

    msg = f"  平涂块 {patch.mean()*100:5.2f}%  背景总占 {bg.mean()*100:5.1f}%"
    if debug:
        msg += f"  lo={lo:.3f}"
    print(msg + f"  [{dst.split('/')[-1]}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
