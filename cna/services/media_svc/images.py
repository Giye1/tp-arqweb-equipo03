from io import BytesIO
import warnings
from PIL import Image,ImageOps,UnidentifiedImageError

MAX_BYTES=10*1024*1024
MAX_PIXELS=20_000_000
MIME={'PNG':'image/png','JPEG':'image/jpeg','WEBP':'image/webp'}
Image.MAX_IMAGE_PIXELS=MAX_PIXELS


class InvalidMedia(Exception):
    def __init__(self,status,code):
        self.status,self.code=status,code
        super().__init__(code)


def process(data,declared):
    if not data or len(data)>MAX_BYTES:
        raise InvalidMedia(413 if data else 400,'invalid_size')
    if declared not in MIME.values():
        raise InvalidMedia(415,'unsupported_media_type')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            check=Image.open(BytesIO(data))
        with check:
            fmt=check.format
            if fmt not in MIME or MIME[fmt]!=declared:
                raise InvalidMedia(415,'signature_mismatch')
            if check.width*check.height>MAX_PIXELS:
                raise InvalidMedia(413,'too_many_pixels')
            check.verify()
        with Image.open(BytesIO(data)) as original:
            oriented=ImageOps.exif_transpose(original)
            width,height=oriented.size
            oriented.thumbnail((320,320),Image.Resampling.LANCZOS)
            thumbnail=oriented.convert('RGBA' if 'A' in oriented.getbands() else 'RGB')
            buffer=BytesIO()
            thumbnail.save(buffer,format='PNG')
            return dict(width=width,height=height,thumbnail=buffer.getvalue(),
                thumb_width=thumbnail.width,thumb_height=thumbnail.height,content_type=MIME[fmt],
                extension={'PNG':'png','JPEG':'jpg','WEBP':'webp'}[fmt])
    except InvalidMedia:
        raise
    except (Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise InvalidMedia(413,'too_many_pixels') from None
    except (UnidentifiedImageError,OSError,SyntaxError,ValueError):
        raise InvalidMedia(415,'invalid_image') from None

