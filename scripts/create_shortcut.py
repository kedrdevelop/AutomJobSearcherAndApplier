"""Generate a crisp app icon (`app/web/icon.ico`) and create a Windows Desktop 1-click shortcut."""

from __future__ import annotations

from pathlib import Path
import struct
import subprocess
import sys
import zlib

ROOT_DIR = Path(__file__).resolve().parent.parent
ICON_PATH = ROOT_DIR / "app" / "web" / "icon.ico"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)


def _render_icon_png(size: int) -> bytes:
    """Render a Material-style rounded square badge with a white magnifying glass in pure Python."""
    rows: list[bytes] = []
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    radius = size * 0.22
    glass_cx = size * 0.44
    glass_cy = size * 0.44
    glass_r_outer = size * 0.21
    glass_r_inner = size * 0.135

    for y in range(size):
        row = bytearray([0])  # PNG filter type 0
        for x in range(size):
            # Rounded square mask
            dx = max(0.0, abs(x - cx) - (size / 2.0 - radius))
            dy = max(0.0, abs(y - cy) - (size / 2.0 - radius))
            in_badge = (dx * dx + dy * dy) <= (radius * radius)
            if not in_badge:
                row.extend((0, 0, 0, 0))
                continue

            # Subtle diagonal indigo-to-blue MD3 gradient
            t = (x + y) / (2.0 * size)
            r = int(42 + t * 38)
            g = int(66 + t * 54)
            b = int(162 + t * 72)
            a = 255

            # Magnifying glass ring
            gd = ((x - glass_cx) ** 2 + (y - glass_cy) ** 2) ** 0.5
            in_ring = glass_r_inner <= gd <= glass_r_outer

            # Magnifying glass handle (45 deg bottom-right)
            hx = x - glass_cx
            hy = y - glass_cy
            proj = (hx + hy) / 1.4142
            perp = abs(hx - hy) / 1.4142
            in_handle = (glass_r_inner * 0.9 <= proj <= size * 0.34) and (perp <= size * 0.042)

            if in_ring or in_handle:
                r, g, b = 236, 242, 255

            row.extend((r, g, b, a))
        rows.append(bytes(row))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def write_ico(icon_path: Path) -> Path:
    """Write a multi-resolution Windows `.ico` containing PNG-encoded 16, 32, 48, and 64px icons."""
    sizes = (16, 32, 48, 64)
    png_blobs = [_render_icon_png(sz) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = []
    for sz, blob in zip(sizes, png_blobs):
        dim = 0 if sz >= 256 else sz
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)

    icon_path.parent.mkdir(parents=True, exist_ok=True)
    icon_path.write_bytes(header + b"".join(entries) + b"".join(png_blobs))
    return icon_path


def create_windows_desktop_shortcut(icon_path: Path) -> Path:
    """Create `AutomJobSearcher.lnk` on the current user's Desktop pointing to `.venv` python + `scripts/launch.py`."""
    desktop_dir = Path.home() / "Desktop"
    if not desktop_dir.is_dir():
        desktop_dir.mkdir(parents=True, exist_ok=True)
    shortcut_path = desktop_dir / "AutomJobSearcher.lnk"
    target_exe = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if not target_exe.is_file():
        target_exe = Path(sys.executable)

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{str(shortcut_path).replace(chr(39), chr(39)*2)}'); "
        f"$sc.TargetPath = '{str(target_exe).replace(chr(39), chr(39)*2)}'; "
        "$sc.Arguments = 'scripts\\launch.py'; "
        f"$sc.WorkingDirectory = '{str(ROOT_DIR).replace(chr(39), chr(39)*2)}'; "
        f"$sc.IconLocation = '{str(icon_path).replace(chr(39), chr(39)*2)},0'; "
        "$sc.Description = 'AutomJobSearcher — Fast Fresh-Job Discovery'; "
        "$sc.Save()"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Failed to create Windows shortcut.")
    return shortcut_path


def main() -> int:
    icon = write_ico(ICON_PATH)
    print(f"Icon created: {icon}")
    if sys.platform == "win32":
        lnk = create_windows_desktop_shortcut(icon)
        print(f"Desktop shortcut created: {lnk}")
        print("Tip: Right-click the shortcut on your Desktop -> 'Pin to taskbar' to add it to your taskbar.")
    else:
        print("Desktop shortcut creation is Windows-only; icon.ico generated cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
