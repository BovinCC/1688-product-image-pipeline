"""
抓取 1688 offer 页的商品原图 + SKU 结构。

1688 详情页把数据内嵌在 HTML 里的 JSON 片段中，不需要无头浏览器。
三个要点（都是实测踩出来的）：
 1) 图片 URL 带尺寸后缀（.220x220.jpg / .310x310.jpg / .search.jpg / .summ.jpg），
    要剥掉后缀才是原图。实测 91 个 URL 剥完 + 内容去重只剩 17 张。
 2) /cms/upload/ 路径下的是平台装修素材和图标，不是商品图，要丢。
 3) SKU 行对象的字段顺序不固定，正则不能锚定第一个字段。

用法:
  python3 fetch_offer.py <offer_url_or_id> <输出目录>
"""
import hashlib
import json
import os
import re
import sys
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Referer": "https://detail.1688.com/"})
    return urllib.request.urlopen(req, timeout=40).read()


def jpeg_png_size(b):
    if b[:2] == b"\xff\xd8":
        p = 2
        while p < len(b) - 9:
            if b[p] != 0xFF:
                p += 1
                continue
            m = b[p + 1]
            if m in (0xC0, 0xC1, 0xC2):
                return (int.from_bytes(b[p + 7:p + 9], "big"),
                        int.from_bytes(b[p + 5:p + 7], "big"))
            if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
                p += 2
                continue
            p += 2 + int.from_bytes(b[p + 2:p + 4], "big")
    elif b[:8] == b"\x89PNG\r\n\x1a\n":
        return (int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big"))
    return (0, 0)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    arg, outdir = sys.argv[1], sys.argv[2]
    offer_id = re.search(r"(\d{8,})", arg).group(1)
    url = f"https://detail.1688.com/offer/{offer_id}.html"

    local_html = None
    for a in sys.argv[3:]:
        if a.startswith("--html="):
            local_html = a.split("=", 1)[1]

    if local_html:
        with open(local_html, encoding="utf-8", errors="ignore") as f:
            html = f.read()
        print(f"离线解析 {local_html}（{len(html)} 字节）")
    else:
        html = fetch(url).decode("utf-8", "ignore")

    # 反爬检测：1688 在请求频繁时返回 ~2.5KB 的 punish/captcha 页。
    # 必须显式失败 —— 否则后面一路静默返回 0 张图，看起来像「这个 offer 没图」。
    if len(html) < 20000 or "punish" in html or "captcha" in html:
        print(f"被反爬拦截（响应仅 {len(html)} 字节，含 punish/captcha 标记）。")
        print("处理方式：")
        print("  1. 隔几分钟再试，或降低请求频率")
        print("  2. 换出口 IP")
        print("  3. 用浏览器打开该页面，另存 HTML 后用 --html=<文件> 离线解析")
        return 3

    raw = os.path.join(outdir, "raw")
    os.makedirs(raw, exist_ok=True)

    title = re.search(r"<title>([^<]*)", html)
    title = title.group(1).strip() if title else ""

    # ---- 商品参数 ----
    attrs = {}
    seg_start = html.find('"productAttributes"')
    if seg_start > 0:
        seg = html[seg_start:seg_start + 4000]
        for m in re.finditer(r'\{"fid":(\d+),"name":"([^"]+)","value":"([^"]*)"', seg):
            attrs[m.group(2)] = m.group(3)

    # ---- SKU 行（字段顺序不固定，匹配含 sku1 的任意对象） ----
    sku_rows, seen_ids = [], set()
    for m in re.finditer(r"\{[^{}]*\"sku1\"[^{}]*\}", html):
        try:
            o = json.loads(m.group(0))
        except Exception:
            continue
        if o.get("skuId") in seen_ids:
            continue
        seen_ids.add(o.get("skuId"))
        sku_rows.append(o)

    axes = []
    m = re.search(r'"columnList":\s*(\[[^\]]*\])', html)
    if m:
        try:
            axes = [{"key": c.get("name"), "label": c.get("label")}
                    for c in json.loads(m.group(1))]
        except Exception:
            pass

    # ---- 图片：剥尺寸后缀 → 原图，丢 cms 装修素材 ----
    urls = set(re.findall(
        r"https://cbu0[0-9]\.alicdn\.com/[^\s\"\\']+?\.(?:jpg|jpeg|png|webp)", html))
    originals = set()
    for u in urls:
        if "/img/ibank/" not in u:
            continue
        originals.add(re.sub(r"\.(\d+x\d+|search|summ|q\d+)\.(\w+)$", r".\2", u))

    images, dedup = [], set()
    for u in sorted(originals):
        try:
            b = fetch(u)
        except Exception as e:
            print(f"  FAIL {e} {u[-44:]}")
            continue
        dg = hashlib.md5(b).hexdigest()
        if dg in dedup:            # 内容级去重，不同 URL 可能同图
            continue
        dedup.add(dg)
        ext = os.path.splitext(u)[1] or ".jpg"
        fn = f"{dg[:10]}{ext}"
        with open(os.path.join(raw, fn), "wb") as f:
            f.write(b)
        w, h = jpeg_png_size(b)
        images.append({"file": fn, "url": u, "bytes": len(b), "w": w, "h": h})

    manifest = {
        "offer_id": offer_id, "url": url, "title": title,
        "attributes": attrs,
        "sku_axes": axes,
        "sku_count": len(sku_rows),
        "sku_rows": sku_rows,
        "image_urls_found": len(urls),
        "images": images,
    }
    with open(os.path.join(outdir, "offer.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    print(f"offer {offer_id}  {title[:40]}")
    print(f"  SKU {len(sku_rows)} 行，变体轴 {[a['label'] for a in axes]}")
    print(f"  商品参数 {len(attrs)} 项: {list(attrs)[:8]}")
    print(f"  图片 URL {len(urls)} → 原图 {len(originals)} → 去重后 {len(images)} 张")
    print(f"  → {outdir}/raw/  +  offer.json")

    # 常见数据质量问题，直接报出来
    dims = {(r.get("length"), r.get("width"), r.get("height"), r.get("weight"))
            for r in sku_rows}
    if len(sku_rows) > 1 and len(dims) == 1:
        print("  ⚠ 所有 SKU 共用同一组尺寸重量 —— 不能用于分变体算运费")
    junk = [r.get("sku1") for r in sku_rows if re.match(r"^-+", str(r.get("sku1", "")))]
    if junk:
        print(f"  ⚠ SKU 选项里有 {len(junk)} 条营销文案/分隔符，非真实变体: {junk[:3]}")
    for k in ("尺寸", "货号"):
        if attrs.get(k) in ("咨询客服", "", None):
            print(f"  ⚠ 参数「{k}」是占位符而非数据")
    return 0


if __name__ == "__main__":
    sys.exit(main())
