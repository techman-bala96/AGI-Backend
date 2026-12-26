"""Write a real layered 16-bit PSD for one spread.

Slots are empty flat placeholders. Who belongs in each slot is stored in the
layer name and in an ``AGIb`` layer metadata block. Sample photographs are
never embedded here.

Pixel channels are ZIP/RLE-strategy compressed solid fills, so a 8400×4500
16-bit file stays small without inventing an 8-bit canvas.
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

from psd_tools.constants import BlendMode, ChannelID, ColorMode, Compression, Resource, Tag
from psd_tools.psd import PSD
from psd_tools.psd.color_mode_data import ColorModeData
from psd_tools.psd.header import FileHeader
from psd_tools.psd.image_data import ImageData
from psd_tools.psd.image_resources import ImageResource, ImageResources, ResoulutionInfo
from psd_tools.psd.layer_and_mask import (
    ChannelData,
    ChannelDataList,
    ChannelImageData,
    ChannelInfo,
    LayerAndMaskInformation,
    LayerInfo,
    LayerInfoBlock,
    LayerRecord,
    LayerRecords,
)
from psd_tools.psd.tagged_blocks import StringElement, TaggedBlock, TaggedBlocks

from app.template_library.print_spec import BIT_DEPTH, PRINT_DPI
from app.template_library.spread_library import SpreadTemplate

# 16-bit values with identical bytes so ZIP RLE can compress a solid channel.
# Empty frames only — sample photographs are not stored in the print PSD.
_PAPER = (0xE2E2, 0xD6D6, 0xC6C6)
_SLOT = (0xA6A6, 0x9E9E, 0x9696)
_ALPHA = 0xFFFF

_ZIP_CACHE: dict[tuple, bytes] = {}


def _s15(value: float) -> int:
    return int(round(value * 65536))


def _pad4(blob: bytes) -> bytes:
    extra = (-len(blob)) % 4
    return blob + (b"\x00" * extra)


def adobe_rgb_print_icc() -> bytes:
    """Minimal ICC v2 profile with Adobe RGB (1998) primaries and gamma.

    This is the print path description used inside generated PSDs. It is not
    Adobe's copyrighted profile binary.
    """

    def desc(text: str) -> bytes:
        ascii_bytes = text.encode("ascii") + b"\x00"
        uni = text.encode("utf-16-be") + b"\x00\x00"
        mac = text.encode("ascii")[:66] + b"\x00"
        mac = mac + b"\x00" * (67 - len(mac))
        body = b"desc" + b"\x00" * 4
        body += struct.pack(">I", len(ascii_bytes)) + ascii_bytes
        body += struct.pack(">II", 0, len(uni) // 2) + uni
        body += struct.pack(">HB", 0, min(len(text), 255)) + mac
        return body

    def xyz(x: float, y: float, z: float) -> bytes:
        return b"XYZ " + b"\x00" * 4 + struct.pack(">iii", _s15(x), _s15(y), _s15(z))

    def gamma(value: float) -> bytes:
        # Parametric curve, function type 0: Y = X^gamma.
        return b"para" + b"\x00" * 4 + struct.pack(">HHi", 0, 0, _s15(value))

    trc = gamma(2.19921875)
    chunks = [
        (b"desc", desc("Album Generation Intelligence Adobe RGB print")),
        (b"rXYZ", xyz(0.60974, 0.31111, 0.01947)),
        (b"gXYZ", xyz(0.20528, 0.62567, 0.06087)),
        (b"bXYZ", xyz(0.14919, 0.06322, 0.74457)),
        (b"wtpt", xyz(0.9642, 1.0, 0.8249)),
        (b"rTRC", trc),
        (b"gTRC", trc),
        (b"bTRC", trc),
    ]
    count = len(chunks)
    table = 128 + 4 + count * 12
    blob = bytearray()
    offsets: dict[bytes, int] = {}
    cursor = table
    # Share one TRC payload.
    trc_offset = None
    payload = bytearray()
    for key, data in chunks:
        padded = _pad4(data)
        if key in {b"rTRC", b"gTRC", b"bTRC"} and trc_offset is not None:
            offsets[key] = trc_offset
            continue
        offsets[key] = cursor
        if key == b"rTRC":
            trc_offset = cursor
        payload += padded
        cursor += len(padded)

    header = bytearray(128)
    struct.pack_into(">I", header, 0, 0)  # size patched later
    struct.pack_into(">I", header, 8, 0x02400000)
    header[12:16] = b"mntr"
    header[16:20] = b"RGB "
    header[20:24] = b"XYZ "
    header[36:40] = b"acsp"
    header[40:44] = b"APPL"
    struct.pack_into(">iii", header, 68, _s15(0.9642), _s15(1.0), _s15(0.8249))
    header[80:84] = b"AGI "

    tag_table = struct.pack(">I", count)
    for key, _data in chunks:
        tag_table += key + struct.pack(">II", offsets[key], len(trc if key.endswith(b"TRC") else _data))
    # Fix TRC size to the actual trc length (unpadded is fine; readers use size).
    # Rebuild tag sizes from the real chunk lengths.
    tag_table = struct.pack(">I", count)
    for key, data in chunks:
        size = len(trc) if key in {b"gTRC", b"bTRC", b"rTRC"} else len(data)
        tag_table += key + struct.pack(">II", offsets[key], size)

    profile = bytes(header) + tag_table + bytes(payload)
    return struct.pack(">I", len(profile)) + profile[4:]


def _solid_zip(width: int, height: int, samples: tuple[int, ...]) -> bytes:
    key = (width, height, samples)
    cached = _ZIP_CACHE.get(key)
    if cached is not None:
        return cached
    compressor = zlib.compressobj(1, zlib.DEFLATED, 15, 8, zlib.Z_RLE)
    parts: list[bytes] = []
    chunk_rows = 48
    for sample in samples:
        pair = bytes(((sample >> 8) & 255, sample & 255))
        row = pair * width
        block = row * chunk_rows
        full, remainder = divmod(height, chunk_rows)
        for _ in range(full):
            parts.append(compressor.compress(block))
        if remainder:
            parts.append(compressor.compress(row * remainder))
    parts.append(compressor.flush())
    blob = b"".join(parts)
    _ZIP_CACHE[key] = blob
    return blob


def _channel(width: int, height: int, sample: int) -> ChannelData:
    return ChannelData(compression=Compression.ZIP, data=_solid_zip(width, height, (sample,)))


def _layer(
    name: str,
    left: int,
    top: int,
    width: int,
    height: int,
    color: tuple[int, int, int],
    metadata: dict | None,
) -> tuple[LayerRecord, ChannelDataList]:
    channels = ChannelDataList()
    info: list[ChannelInfo] = []
    for channel_id, sample in (
        (ChannelID.TRANSPARENCY_MASK, _ALPHA),
        (ChannelID.CHANNEL_0, color[0]),
        (ChannelID.CHANNEL_1, color[1]),
        (ChannelID.CHANNEL_2, color[2]),
    ):
        data = _channel(width, height, sample)
        channels.append(data)
        info.append(ChannelInfo(id=channel_id, length=data._length))
    blocks = TaggedBlocks()
    blocks[Tag.UNICODE_LAYER_NAME] = TaggedBlock(
        key=Tag.UNICODE_LAYER_NAME,
        data=StringElement(value=name),
    )
    if metadata is not None:
        raw = json.dumps(metadata, separators=(",", ":")).encode("utf-8")
        blocks[b"AGIb"] = TaggedBlock(key=b"AGIb", data=raw)
    record = LayerRecord(
        top=top,
        left=left,
        bottom=top + height,
        right=left + width,
        channel_info=info,
        blend_mode=BlendMode.NORMAL,
        opacity=255,
        name=name if len(name) <= 255 else name[:255],
        tagged_blocks=blocks,
    )
    return record, channels


def build_psd(template: SpreadTemplate) -> PSD:
    header = FileHeader(
        channels=3,
        height=template.height,
        width=template.width,
        depth=BIT_DEPTH,
        color_mode=ColorMode.RGB,
    )
    resolution = ResoulutionInfo(
        horizontal=PRINT_DPI << 16,
        horizontal_unit=1,
        width_unit=1,
        vertical=PRINT_DPI << 16,
        vertical_unit=1,
        height_unit=1,
    )
    resources = ImageResources(
        [
            (
                Resource.RESOLUTION_INFO,
                ImageResource(key=Resource.RESOLUTION_INFO, data=resolution),
            ),
            (
                Resource.ICC_PROFILE,
                ImageResource(key=Resource.ICC_PROFILE, data=adobe_rgb_print_icc()),
            ),
        ]
    )
    records = LayerRecords()
    channel_data = ChannelImageData()
    background, background_channels = _layer(
        "Background",
        0,
        0,
        template.width,
        template.height,
        _PAPER,
        None,
    )
    records.append(background)
    channel_data.append(background_channels)
    for slot in template.slots:
        record, channels = _layer(
            slot.layer_name,
            slot.x,
            slot.y,
            slot.w,
            slot.h,
            _SLOT,
            slot.metadata,
        )
        records.append(record)
        channel_data.append(channels)
    layer_block = LayerInfoBlock(
        layer_count=len(records),
        layer_records=records,
        channel_image_data=channel_data,
    )
    tagged = TaggedBlocks()
    tagged[Tag.LAYER_16] = TaggedBlock(key=Tag.LAYER_16, data=layer_block)
    layers = LayerAndMaskInformation(
        layer_info=LayerInfo(),
        global_layer_mask_info=None,
        tagged_blocks=tagged,
    )
    image = ImageData(
        compression=Compression.ZIP,
        data=_solid_zip(template.width, template.height, _PAPER),
    )
    return PSD(
        header=header,
        color_mode_data=ColorModeData(),
        image_resources=resources,
        layer_and_mask_information=layers,
        image_data=image,
    )


def write_spread_psd(template: SpreadTemplate, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = build_psd(template)
    with path.open("wb") as handle:
        psd.write(handle)
    return path
