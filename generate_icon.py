import os
import struct
import zlib


def generate_app_icon(output_path: str):
    """
    Generates a crisp 256x256 multi-layer modern blue/cyan drive cleaner .ico file
    using pure Python (embeds a 256x256 RGBA PNG inside a standard Windows ICO container).
    """
    w, h = 256, 256
    raw_rows = bytearray()

    for y in range(h):
        raw_rows.append(0)  # PNG filter type 0 (None)
        for x in range(w):
            # Rounded square mask (radius 52)
            dx = max(0, abs(x - 127.5) - (128 - 52))
            dy = max(0, abs(y - 127.5) - (128 - 52))
            dist_corner = (dx * dx + dy * dy) ** 0.5

            if dist_corner > 52.5:
                raw_rows.extend((0, 0, 0, 0))
                continue

            # Anti-aliased outer edge
            alpha = 255
            if dist_corner > 51.0:
                alpha = int(max(0, min(255, (52.5 - dist_corner) / 1.5 * 255)))

            # Background gradient (Deep Navy #0b132b -> Electric Blue #2563eb -> Cyan #06b6d4)
            t = (x * 0.45 + y * 0.55) / 256.0
            r = int(15 + t * 22)
            g = int(32 + t * 115)
            b = int(75 + t * 165)

            # Subtle inner border glow
            if 48.0 < dist_corner <= 51.0:
                r = min(255, r + 45)
                g = min(255, g + 75)
                b = min(255, b + 95)

            # Draw 3 stacked cylinder platters (Database / Hard Drive icon in white/emerald)
            cx = (x - 128.0) / 72.0
            in_glyph = False
            is_accent = False

            for cy_center in (78.0, 128.0, 178.0):
                cy = (y - cy_center) / 22.0
                # Top ellipse of platter or body band
                ellipse_d = cx * cx + cy * cy
                if ellipse_d <= 1.0:
                    if ellipse_d >= 0.72:
                        in_glyph = True
                    elif cy_center == 178.0 and ((x - 165) ** 2 + (y - 178) ** 2) <= 64:
                        # Emerald green status LED dot on bottom drive platter
                        in_glyph = True
                        is_accent = True

                # Vertical side walls of cylinder platters
                if abs(cx) <= 1.0 and abs(cx) >= 0.84 and 0 <= (y - cy_center) <= 24:
                    in_glyph = True

            if in_glyph:
                if is_accent:
                    r, g, b = 16, 235, 145
                else:
                    r, g, b = 245, 250, 255

            raw_rows.extend((r, g, b, alpha))

    def make_png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    png_data = bytearray(b"\x89PNG\r\n\x1a\n")
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png_data.extend(make_png_chunk(b"IHDR", ihdr))
    compressed = zlib.compress(bytes(raw_rows), level=9)
    png_data.extend(make_png_chunk(b"IDAT", compressed))
    png_data.extend(make_png_chunk(b"IEND", b""))

    # ICO header (1 image, 256x256 stored as 0,0)
    ico_header = struct.pack("<HHH", 0, 1, 1)
    ico_entry = struct.pack(
        "<BBBBHHII",
        0,  # width 256
        0,  # height 256
        0,  # palette
        0,  # reserved
        1,  # color planes
        32,  # bits per pixel
        len(png_data),
        6 + 16,  # offset to PNG data
    )

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(ico_header)
        f.write(ico_entry)
        f.write(png_data)


if __name__ == "__main__":
    root = os.path.dirname(os.path.abspath(__file__))
    ico_file = os.path.join(root, "static", "icon.ico")
    generate_app_icon(ico_file)
    print(f"Generated icon: {ico_file} ({os.path.getsize(ico_file)} bytes)")
