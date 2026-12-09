---
name: 1688-product-image-pipeline
description: Turn a 1688 (Alibaba China wholesale) offer page into a clean, Western-market-ready product image set. Scrapes originals, splits one offer into multiple SPUs, names files by measured angle and colour, rebuilds white-background shots that drop the baked-in Chinese promo text, verifies colour fidelity with a ΔE gate, and composes cinematic outdoor lifestyle scenes. Use when sourcing product photography from 1688 / Alibaba for a DTC or B2B site.
---

# 1688 商品图处理管线

把 1688 offer 页的图变成能用在欧美独立站上的商品图集。

解决的核心问题：**1688 主图把中文促销文案、规格标注、"一件代发" 直接压在像素里。**
实测一个 offer 的 17 张原图中只有 1 张是干净白底，其余 16 张都带中文。
抠图改背景解决不了——文字压在产品上方和周围，必须重建。

## 管线

```
① fetch_offer.py     offer 页 → 原图 + SKU 结构 + 商品参数
② analyze_images.py  自动分析 + 生成编号拼图（一次看完，不用逐张读图）
③ 人/视觉模型标注     看拼图写 labels.json（spu / angle / is_scene）
④ organize.py        按 SPU 分目录，角度-颜色-序号命名，颜色从色值实测反推
⑤ 生图：白底重建      带中文的图 → 干净白底产品图
⑥ color_fix.py       ΔE 门禁 + 颜色回灌，目标 ΔE < 5
⑦ 生图：场景合成      白底图 → 电影级户外场景图
```

## 快速开始

```bash
# 依赖：Pillow, numpy, opencv-python
python3 scripts/fetch_offer.py https://detail.1688.com/offer/1065391492034.html ./out
python3 scripts/analyze_images.py ./out
# 看 ./out/contact-sheet.jpg，写 ./out/labels.json
python3 scripts/organize.py ./out
# 生图（见下方提示词模板），输出到 ./out/white/
python3 scripts/color_fix.py ./out/classified/spu-moon/front-pink-1.jpg \
        ./out/white/front-pink-1.png ./out/final/front-pink-1.png \
        --crop=147,114,665,632
```

## 一个 offer 往往是多个 SPU

1688 是 **一个 offer 页 = 一个 SPU，SKU 做页内下拉**（URL 是 `/offer/{offerId}.html`，
SKU 只作为 `hotSaleSkuId` 查询参数）。但卖家常把结构不同的产品塞进同一个 offer。

实测案例：offer `1065391492034` 同时卖**圆形月亮椅**和**带脚托长躺椅**，
必须拆成 `spu-moon` 和 `spu-recliner` 两个 SPU，否则独立站一个页面会卖两种椅子。

**索引粒度建议**：页面 / URL 按 SPU，数据库与图片按 SKU。
影响搜索词的轴（帐篷人数、睡袋温标）拆独立 SPU；不影响搜索词的轴（颜色、轮型）做页内变体。

## 生图提示词模板

### 白底重建（必须用中文，英文易触发 SAFETY 拦截）

```
参考图中的{颜色}{产品}，重新生成一张电商白底产品图。

严格要求：
1. 背景必须是纯白色无缝背景，从上到下完全一致的白，不要画地面、不要地板、
   不要台面、不要底座托盘、不要任何方形或圆形的色块垫在产品下面。
2. 产品之下只允许有一道很淡的中性灰色接地阴影，阴影不能带任何颜色。
3. 画面中不出现任何文字、标签、箭头、尺寸标注、收纳袋、水印或装饰元素。
4. 保持产品真实外形、{材质与结构细节}，颜色保持{颜色}。

棚拍柔光，{角度}视角，居中构图，正方形。
```

第 1、2 条不能省。少了它们，模型会自己画一块平涂的彩色地面托盘，
而这个托盘通过产品底部与产品连通，后处理极难干净剔除（实测后处理迭代四轮都没清净）。

### 场景合成（英文，电影摄影参数越具体越好）

```
A hyper-realistic commercial lifestyle photograph of the {colour} {product}
from the reference image, placed in {具体场景}. {光线方向与质感：
Strong golden-hour backlighting from the upper right creates warm rim light
along the product's edges and a subtle cinematic lens flare. Soft large-source
diffused fill light from the front preserves {材质细节}}. Behind it, a deeply
blurred creamy bokeh background of {背景元素}. {道具}. Rich warm colour grading,
deep contrast, slightly lifted shadows. {机位：Low camera angle at seat height}.
Shot on {85mm} lens, f/{1.4}, 8k resolution, ultra-detailed, photorealistic,
cinematic lighting. No people, no text, no logos.
Keep the product's exact shape, proportions and {colour} colour identical to the reference.
```

必须写明的六项：**光线方向 / 填充光 / 焦外背景 / 色彩分级 / 机位高度 / 镜头与光圈**。
缺了就会得到「AI 味」的平光图。

落地页 hero 图要加 `Negative space on the left side of the frame for headline text`。

## 颜色保真：ΔE 门禁

**生图模型会漂移产品颜色。** 实测樱花粉被重绘成灰粉：`a*` 从 37.1 掉到 24.6、
饱和度掉 24%、**ΔE = 12.5**。客户按图下单收到不同颜色，就是退货和纠纷。

`color_fix.py` 在 L\*a\*b\* 空间把生成图的产品区校正回原图实测色，并输出 ΔE：

| ΔE | 含义 |
|---|---|
| < 1 | 肉眼分辨不出 |
| 2–5 | 并排对比能看出 |
| > 5 | 明显是两个颜色 |

门禁取 **ΔE < 5**（电商看图下单、非并排对色的场景）。要更严可用 3，
纺织印刷生产对色通常要求 1–3。退出码 2 表示未达标，可直接接批处理做自动门禁。

## 四个踩过的坑

这些都是实测排查出来的，照着做能省掉同样的弯路。

**1. 用饱和度筛产品区会丢掉黑色产品。**
`sat > 0.12` 对黑椅子只剩 1 个像素。改用「非近白背景」判前景。

**2. 参考色不能取产品区均值。**
1688 原图混着粉色促销标签框，均值被污染，导致 army-green 被校正成米黄、
beige 被校正成橄榄绿，而 ΔE 仍显示 0.4「达标」——**指标是对着污染后的参考值测的**。
改用 k-means 主色聚类取最大簇。

**3. 校正掩膜必须剔掉接地阴影，否则中性灰阴影会被整体染成产品色。**
表现是产品下方出现粉色/土黄/淡紫方块。
判据是阴影**中性**（实测饱和度中位 0.008），不是「亮」——
实测阴影亮度只有 0.729，用 `lum > 0.82` 只拦住 21.7%，等于没拦。

**4. 颜色名必须实测反推，不能靠目测或照抄卖家标注。**
卖家把同一色写成「米咖」和「米咖色」；我目测把 L\*79 a\*4 b\*24（浅卡其）标成了 army-green。

## 1688 数据的已知质量问题

`fetch_offer.py` 会自动报出这几项：

| 问题 | 实测表现 |
|---|---|
| **SKU 尺寸重量不分变体** | 59 个 SKU 唯一尺寸组合只有 1 个，全部 11.4kg。不能用于分变体算运费 |
| **SKU 选项混入营销文案** | `-----自有工厂/量大询价-----`、`-----可定制贴标-----` 出现在颜色下拉框里 |
| **一个字段压多个维度** | `黑色7寸坦克轮【聚拢款】带桌板` = 颜色/轮型/款式/桌板 四轴拼接，必须拆开 |
| **参数值是占位符** | `尺寸` 和 `货号` 的值字面是「咨询客服」 |
| 图片 URL 含尺寸变体 | 91 个 URL 剥后缀 + 内容去重后只剩 17 张原图 |
| `/cms/upload/` 路径 | 平台装修素材与图标，非商品图 |

## 产品图规格建议（欧美市场）

| 用途 | 规格 | 数量 |
|---|---|---|
| 主图 | 4:5 纵向，白底，产品占画面 75% | 每 SKU 1 张 |
| 场景图 | 16:9，真实户外环境 | 每 SPU 2–3 张 |
| 细节图 | 1:1，缝线/拉链/材质/折叠结构特写 | 每 SPU 2–3 张 |
| 落地页 hero | 21:9，左侧留文案空区 | 3–5 张备选 |

格式 WebP，长边 ≤ 1600px，单图 ≤ 200 KB。

## 授权提醒

供应商图片的版权归供应商。用于内部选品和测试没问题；
**对外发布前应取得供应商书面授权**，即使经过重绘也不自动消除原图的权利问题。
