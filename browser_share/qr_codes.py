"""Generate QR bytes without writing runtime images beside the EXE."""

from io import BytesIO
import qrcode


def png_bytes(url):
    buffer = BytesIO()
    qrcode.make(url).save(buffer, format="PNG")
    return buffer.getvalue()
