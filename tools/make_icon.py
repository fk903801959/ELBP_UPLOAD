"""生成 exe 图标（assets/app.ico）。打包前由 build_exe.bat 调用。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "app.ico"


def find_font(size: int):
    for name in ("msyhbd.ttc", "msyh.ttc", "arialbd.ttf", "segoeuib.ttf", "simhei.ttf"):
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return None


def main() -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 圆角蓝底
    draw.rounded_rectangle([6, 6, 250, 250], radius=54, fill=(22, 104, 220, 255))
    draw.rounded_rectangle([6, 6, 250, 250], radius=54, outline=(255, 255, 255, 90), width=3)

    # 白色“箱体 + 上传箭头”
    box = [48, 96, 208, 208]
    draw.rounded_rectangle(box, radius=10, outline=(255, 255, 255, 235), width=8)
    draw.line([48, 132, 208, 132], fill=(255, 255, 255, 235), width=8)
    draw.line([128, 60, 128, 118], fill=(255, 255, 255, 235), width=10)
    draw.polygon([(100, 86), (128, 54), (156, 86)], fill=(255, 255, 255, 235))

    font = find_font(40)
    if font is not None:
        draw.text((128, 170), "ELBP", font=font, fill=(255, 255, 255, 255), anchor="mm")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        OUT,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"[ok] 图标已生成：{OUT}")


if __name__ == "__main__":
    main()
