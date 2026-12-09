"""
颜色回灌：把 AI 重绘图的产品区域校正回原图实测色。

v2 修了两个真实踩过的坑：
 1) 参考色不能用「产品区像素均值」。1688 原图里混着粉色促销标签框和彩色文字，
    均值会被污染 —— 曾导致 army-green 被校正成米黄、beige 被校正成橄榄绿，
    而 ΔE 仍显示 0.4「达标」，因为它是对着污染后的参考值测的。
    改用 k-means 主色聚类取最大簇，对少量异色标签免疫。
 2) 校正区域不能是「所有非白像素」。生成图常带一块平涂地面投影，
    一起校正会被染成彩色矩形。改用最大连通域，只校正产品本体。

原理：在 L*a*b* 感知均匀空间对产品本体做逐通道线性校正（均值+标准差对齐）。

用法:
  python3 color_fix.py <原图> <生成图> <输出> [--crop=x0,y0,x1,y1] [--debug]

退出码: 0=ΔE 达标  2=未达标  1=产品像素不足
"""
import sys
import numpy as np
import cv2
from PIL import Image

TARGET_DE = 5.0


def srgb2lab(a):
    a = a.astype(np.float64) / 255.0
    m = a <= 0.04045
    a = np.where(m, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805],
                  [0.2126, 0.7152, 0.0722],
                  [0.0193, 0.1192, 0.9505]])
    xyz = a @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(np.clip(xyz, 1e-9, None)), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16,
                     500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], -1)


def lab2srgb(lab):
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    fy = (L + 16) / 116
    fx, fz = fy + A / 500, fy - B / 200
    g = lambda f: np.where(f ** 3 > 0.008856, f ** 3, (f - 16 / 116) / 7.787)
    xyz = np.stack([g(fx) * 0.95047, g(fy), g(fz) * 1.08883], -1)
    Mi = np.array([[3.2405, -1.5371, -0.4985],
                   [-0.9693, 1.8760, 0.0416],
                   [0.0556, -0.2040, 1.0572]])
    rgb = xyz @ Mi.T
    rgb = np.where(rgb <= 0.0031308, rgb * 12.92,
                   1.055 * np.clip(rgb, 0, None) ** (1 / 2.4) - 0.055)
    return np.clip(rgb, 0, 1) * 255


def foreground(a):
    """非白底前景。不用饱和度阈值 —— 黑/灰产品会被整体误判成背景。"""
    mx = a.max(2).astype(float)
    mn = a.min(2).astype(float)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    near_white = mn > 228
    soft_shadow = (sat < 0.06) & (mn > 196)
    return ~(near_white | soft_shadow)


def main_body(a):
    """最大连通域 = 产品本体，排除生成图里的平涂地面投影块。"""
    fg = foreground(a).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    if n <= 1:
        return fg.astype(bool)
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return lab == biggest


def dominant_lab(lab_px, k=3):
    """k-means 主色：取最大簇的中心。对少量彩色标签/文字免疫。"""
    if len(lab_px) < 50:
        return lab_px.mean(0)
    sample = lab_px[np.random.default_rng(0).choice(len(lab_px), min(20000, len(lab_px)), replace=False)]
    data = sample.astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, labels, centers = cv2.kmeans(data, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k)
    return centers[int(np.argmax(counts))].astype(np.float64)


def delta_e(l1, l2):
    return float(np.sqrt(((np.asarray(l1) - np.asarray(l2)) ** 2).sum()))


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 1
    ref_p, gen_p, out_p = sys.argv[1], sys.argv[2], sys.argv[3]
    crop, debug = None, False
    for arg in sys.argv[4:]:
        if arg.startswith("--crop"):
            crop = tuple(int(x) for x in arg.split("=")[1].split(","))
        if arg == "--debug":
            debug = True

    ref = Image.open(ref_p).convert("RGB")
    if crop:
        ref = ref.crop(crop)
    ra = np.asarray(ref)
    ga = np.asarray(Image.open(gen_p).convert("RGB"))

    def drop_contact_shadow(a, m):
        """
        从校正掩膜里剔掉接地阴影。
        阴影与产品连通，会被 main_body 收进来；一旦参与校正，
        中性灰阴影会被整体染成产品色 —— 实测表现为椅子下方出现
        粉色/土黄/淡紫的方块，排查了四轮后处理才定位到这里。
        判据：阴影是**中性**的（实测饱和度中位 0.008、p90 0.021），
        而不是「特别亮」——实测阴影亮度只有 0.729，早先用 lum>0.82 只拦住 21.7%，
        等于没拦。所以按饱和度判，再用亮度下限保住深色产品（黑色面料亮度 <0.3）。
        """
        mx = a.max(2).astype(float)
        mn = a.min(2).astype(float)
        sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
        lum = (a[..., 0] * .2126 + a[..., 1] * .7152 + a[..., 2] * .0722) / 255.0
        neutral_shadow = (sat < 0.07) & (lum > 0.50)
        return m & ~neutral_shadow

    rm = drop_contact_shadow(ra, main_body(ra))
    gm = drop_contact_shadow(ga, main_body(ga))
    rl, gl = srgb2lab(ra), srgb2lab(ga)
    rp, gp = rl[rm], gl[gm]

    if len(rp) < 500 or len(gp) < 500:
        print(f"  产品像素不足 (ref={len(rp)} gen={len(gp)})，跳过")
        return 1

    ref_dom = dominant_lab(rp)
    gen_dom = dominant_lab(gp)
    before = delta_e(ref_dom, gen_dom)
    if debug:
        print(f"    ref_dom={np.round(ref_dom,1)} gen_dom={np.round(gen_dom,1)} "
              f"ref_px={len(rp)} gen_px={len(gp)}")

    # 以主色为锚做平移，标准差按整体前景对齐（限幅防过校正）
    out = gl.copy()
    for c in range(3):
        rsd, gsd = rp[:, c].std(), gp[:, c].std()
        scale = float(np.clip((rsd / gsd) if gsd > 1e-6 else 1.0, 0.7, 1.4))
        out[..., c] = np.where(gm, (gl[..., c] - gen_dom[c]) * scale + ref_dom[c], gl[..., c])
    out[..., 0] = np.where(gm, np.clip(out[..., 0], 0, 100), out[..., 0])

    # 残差 refine：线性变换后主色簇会轻微漂移（k-means 在新分布上可能选中不同簇），
    # 所以再补 2 轮纯平移把残差压掉。
    for _ in range(3):
        cur = dominant_lab(out[gm])
        resid = ref_dom - cur
        if delta_e(resid, [0, 0, 0]) < 1.0:
            break
        for c in range(3):
            out[..., c] = np.where(gm, out[..., c] + resid[c], out[..., c])
        out[..., 0] = np.where(gm, np.clip(out[..., 0], 0, 100), out[..., 0])

    res = lab2srgb(out)
    res = np.where(gm[..., None], res, ga.astype(np.float64)).round().astype(np.uint8)
    Image.fromarray(res).save(out_p)

    after = delta_e(ref_dom, dominant_lab(srgb2lab(res)[gm]))
    ok = after < TARGET_DE
    print(f"  ΔE {before:.1f} → {after:.1f}  "
          f"{'✓ 达标' if ok else '✗ 未达标'}(<{TARGET_DE:.0f})  [{out_p.split('/')[-1]}]")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
