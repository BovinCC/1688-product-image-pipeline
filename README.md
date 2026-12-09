# 1688 Product Image Pipeline

把 1688 商品页的图，变成能用在欧美独立站上的商品图集。

一个 Claude Code / Cursor 可加载的 agent skill，加上五个可独立运行的 Python 脚本。
**不绑定任何生图服务商**——提示词模板给你，用你自己的生图通道。

| 原图（中文压在像素里） | 处理后 |
|---|---|
| ![before](assets/example-before.jpg) | ![after](assets/example-after.jpg) |

## 要解决的问题

1688 主图把中文促销文案、规格标注、"一件代发" **直接压在像素里**。
实测一个 offer 的 17 张原图里**只有 1 张**是干净白底，其余 16 张都带中文。

抠图换背景解决不了——文字压在产品上方和周围。必须重建。

| 处理后的白底图 | 场景合成 |
|---|---|
| ![white](assets/example-white-bg.jpg) | ![scene](assets/example-scenes.jpg) |

## 管线

```
① fetch_offer.py     offer 页 → 原图 + SKU 结构 + 商品参数（带反爬检测与离线解析）
② analyze_images.py  自动分析 + 编号拼图（一次看完，不用逐张读图）
③ 标注               看拼图写 labels.json（spu / angle / is_scene）
④ organize.py        按 SPU 分目录，角度-颜色-序号命名，颜色从色值实测反推
⑤ 生图：白底重建      带中文的图 → 干净白底产品图
⑥ color_fix.py       ΔE 门禁 + 颜色回灌（目标 ΔE < 5）
⑦ 生图：场景合成      白底图 → 电影级户外场景图
⑧ bg_clean.py        可选：清掉生图自带的平涂地面色块
```

## 安装

```bash
git clone https://github.com/BovinCC/1688-product-image-pipeline.git
cd 1688-product-image-pipeline
pip install -r requirements.txt
```

作为 skill 使用：把目录放进 `~/.claude/skills/`，agent 读 `SKILL.md` 即可。

## 用法

```bash
python3 scripts/fetch_offer.py https://detail.1688.com/offer/1065391492034.html ./out
python3 scripts/analyze_images.py ./out
# 看 ./out/contact-sheet.jpg，按 references/labels.example.json 格式写 ./out/labels.json
python3 scripts/organize.py ./out

# 用 SKILL.md 里的提示词模板生图，输出到 ./out/white/
python3 scripts/color_fix.py ./out/classified/spu-moon/front-pink-1.jpg \
        ./out/white/front-pink-1.png ./out/final/front-pink-1.png \
        --crop=147,114,665,632
```

被反爬拦截时（1688 会返回 ~2.5KB 的 punish 页），用浏览器另存 HTML 后离线解析：

```bash
python3 scripts/fetch_offer.py 1065391492034 ./out --html=saved.html
```

## 为什么要有 ΔE 门禁

**生图模型会漂移产品颜色。** 实测樱花粉被重绘成灰粉：
`a*` 从 37.1 掉到 24.6、饱和度掉 24%、**ΔE = 12.5**（>5 即明显不同色）。

客户按图下单、收到不同颜色的货，就是退货和纠纷。
`color_fix.py` 在 L\*a\*b\* 空间把产品区校正回原图实测色，退出码 2 表示未达标，
可直接接批处理做自动门禁。

## 一个 offer 往往是多个 SPU

1688 是**一个 offer 页 = 一个 SPU，SKU 做页内下拉**。
但卖家常把结构不同的产品塞进同一 offer——实测 offer `1065391492034`
同时卖**圆形月亮椅**和**带脚托长躺椅**，必须拆成两个 SPU，
否则独立站一个页面会同时卖两种椅子。

**索引粒度**：页面 / URL 按 SPU，数据库与图片按 SKU。

## 1688 数据的已知质量问题

`fetch_offer.py` 会自动报出：

- **SKU 尺寸重量不分变体**——实测 59 个 SKU 唯一尺寸组合只有 1 个，全部 11.4kg，不能用于算运费
- **SKU 选项混入营销文案**——`-----自有工厂/量大询价-----` 出现在颜色下拉框里
- **一个字段压多个维度**——`黑色7寸坦克轮【聚拢款】带桌板` = 颜色/轮型/款式/桌板 四轴
- **参数值是占位符**——`尺寸`、`货号` 的值字面是「咨询客服」
- 图片 URL 含尺寸变体——91 个 URL 剥后缀 + 内容去重后只剩 17 张

## 踩过的坑

详见 `SKILL.md`，四条最耗时的：

1. **用饱和度筛产品区会丢掉黑色产品**——`sat>0.12` 对黑椅子只剩 1 个像素
2. **参考色不能取均值**——原图的粉色促销标签框污染均值，导致 army-green 被校正成米黄，
   而 ΔE 仍显示「达标」，因为它是对着污染后的参考值测的
3. **校正掩膜必须剔掉接地阴影**——否则中性灰阴影被整体染成产品色，
   表现为产品下方出现彩色方块。判据是阴影**中性**（饱和度中位 0.008）而非「亮」
4. **颜色名必须实测反推**——卖家把同一色写成「米咖」和「米咖色」，目测也会错

## 授权

代码 MIT。

供应商图片的版权归供应商：内部选品和测试没问题，**对外发布前应取得书面授权**，
重绘不自动消除原图的权利问题。
