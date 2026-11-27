"""Minimal NBT writer and Sponge Schematic v2 (.schem) export,
compatible with WorldEdit, FastAsyncWorldEdit and Litematica."""

import gzip
import struct
import time

import numpy as np

TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG = 0, 1, 2, 3, 4
TAG_BYTE_ARRAY, TAG_STRING, TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY = 7, 8, 9, 10, 11

# DataVersion of Minecraft 1.21: every block in the palette exists since 1.20.
DATA_VERSION = 3953


class Tag:
    __slots__ = ("type", "value")

    def __init__(self, tag_type, value):
        self.type = tag_type
        self.value = value


def Byte(v): return Tag(TAG_BYTE, v)
def Short(v): return Tag(TAG_SHORT, v)
def Int(v): return Tag(TAG_INT, v)
def Long(v): return Tag(TAG_LONG, v)
def ByteArray(v): return Tag(TAG_BYTE_ARRAY, bytes(v))
def IntArray(v): return Tag(TAG_INT_ARRAY, list(v))
def String(v): return Tag(TAG_STRING, v)
def Compound(v): return Tag(TAG_COMPOUND, dict(v))
def List(elem_type, items): return Tag(TAG_LIST, (elem_type, list(items)))


def _str(s):
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _payload(tag, out):
    t, v = tag.type, tag.value
    if t == TAG_BYTE:
        out.append(struct.pack(">b", v))
    elif t == TAG_SHORT:
        out.append(struct.pack(">h", v))
    elif t == TAG_INT:
        out.append(struct.pack(">i", v))
    elif t == TAG_LONG:
        out.append(struct.pack(">q", v))
    elif t == TAG_BYTE_ARRAY:
        out.append(struct.pack(">i", len(v)))
        out.append(v)
    elif t == TAG_STRING:
        out.append(_str(v))
    elif t == TAG_LIST:
        elem_type, items = v
        out.append(struct.pack(">bi", elem_type if items else TAG_END, len(items)))
        for item in items:
            _payload(item, out)
    elif t == TAG_COMPOUND:
        for name, child in v.items():
            out.append(bytes((child.type,)))
            out.append(_str(name))
            _payload(child, out)
        out.append(b"\x00")
    elif t == TAG_INT_ARRAY:
        out.append(struct.pack(">i", len(v)))
        out.append(struct.pack(f">{len(v)}i", *v))
    else:
        raise ValueError(f"Unsupported NBT type: {t}")


def write_nbt(path, root_name, root):
    out = [bytes((TAG_COMPOUND,)), _str(root_name)]
    _payload(root, out)
    with gzip.open(path, "wb") as f:
        f.write(b"".join(out))


def encode_varints(values):
    """Encode an array of integers (< 16384) as varints, vectorized."""
    v = np.asarray(values, dtype=np.uint32).ravel()
    if len(v) == 0:
        return b""
    if v.max() < 128:
        return v.astype(np.uint8).tobytes()
    big = v >= 128
    lens = 1 + big.astype(np.int64)
    ends = np.cumsum(lens)
    starts = ends - lens
    out = np.empty(int(ends[-1]), dtype=np.uint8)
    out[starts] = np.where(big, (v & 0x7F) | 0x80, v).astype(np.uint8)
    out[starts[big] + 1] = (v[big] >> 7).astype(np.uint8)
    return out.tobytes()


def write_sponge_schematic(path, block_grid, palette, name="", author=""):
    """block_grid: (Y, Z, X) array of indices into `palette`
    ("minecraft:..." strings); index 0 must be "minecraft:air"."""
    height, length, width = block_grid.shape
    if max(height, length, width) > 65535:
        raise ValueError("Schematic too large")
    root = Compound({
        "Version": Int(2),
        "DataVersion": Int(DATA_VERSION),
        "Metadata": Compound({
            "Name": String(name),
            "Author": String(author),
            "Date": Long(int(time.time() * 1000)),
        }),
        "Width": Short(width),
        "Height": Short(height),
        "Length": Short(length),
        "Offset": IntArray([0, 0, 0]),
        "PaletteMax": Int(len(palette)),
        "Palette": Compound({b: Int(i) for i, b in enumerate(palette)}),
        # Order: index = x + z * Width + y * Width * Length
        "BlockData": ByteArray(encode_varints(block_grid.ravel(order="C"))),
        "BlockEntities": List(TAG_COMPOUND, []),
    })
    write_nbt(path, "Schematic", root)
