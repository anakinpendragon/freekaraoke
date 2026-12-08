import io
import struct
import sys
import zlib
from pathlib import Path

import mido
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mk1 import (  # noqa: E402
    MK1_PASSWORD,
    MK1_SIGNATURE,
    Mk1Error,
    _CRC_TABLE,
    _ZipCrypto,
    decode_mk1,
)


def _tiny_midi() -> bytes:
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    midi.tracks.append(track)
    track.append(mido.MetaMessage("track_name", name="Canção", time=0))
    track.append(mido.Message("note_on", note=60, velocity=64, time=0))
    track.append(mido.Message("note_off", note=60, velocity=64, time=480))
    stream = io.BytesIO()
    midi.save(file=stream)
    return stream.getvalue()


def _zipcrypto_encrypt(password: bytes, plain: bytes) -> bytes:
    keys = [0x12345678, 0x23456789, 0x34567890]

    def update(byte: int) -> None:
        keys[0] = (keys[0] >> 8) ^ _CRC_TABLE[(keys[0] ^ byte) & 0xFF]
        keys[1] = (keys[1] + (keys[0] & 0xFF)) & 0xFFFFFFFF
        keys[1] = (keys[1] * 0x08088405 + 1) & 0xFFFFFFFF
        keys[2] = (keys[2] >> 8) ^ _CRC_TABLE[(keys[2] ^ (keys[1] >> 24)) & 0xFF]

    for byte in password:
        update(byte)
    out = bytearray()
    for byte in plain:
        temp = (keys[2] | 2) & 0xFFFF
        out.append(byte ^ (((temp * (temp ^ 1)) >> 8) & 0xFF))
        update(byte)
    return bytes(out)


def _build_mk1(midi: bytes, name: str = "song.kar") -> bytes:
    crc = zlib.crc32(midi) & 0xFFFFFFFF
    deflate = zlib.compressobj(9, zlib.DEFLATED, -15)
    compressed = deflate.compress(midi) + deflate.flush()
    # 12-byte ZipCrypto header; its final byte must equal the CRC high byte.
    header = bytes(range(11)) + bytes([(crc >> 24) & 0xFF])
    body = _zipcrypto_encrypt(MK1_PASSWORD, header + compressed)
    name_bytes = name.encode("cp1252")
    out = bytearray(MK1_SIGNATURE)
    out += struct.pack("<H", 20)            # version needed
    out += struct.pack("<H", 0x0001)        # flags: encrypted
    out += struct.pack("<H", 8)             # method: deflate
    out += struct.pack("<H", 0) * 2         # mod time / date
    out += struct.pack("<I", crc)
    out += struct.pack("<I", len(body))     # compressed size (incl. crypto header)
    out += struct.pack("<I", len(midi))     # uncompressed size
    out += struct.pack("<H", len(name_bytes))
    out += struct.pack("<H", 0)             # extra length
    out += name_bytes
    out += body
    return bytes(out)


def test_round_trip_recovers_midi():
    midi = _tiny_midi()
    recovered = decode_mk1(_build_mk1(midi))
    assert recovered == midi
    assert recovered[:4] == b"MThd"


def test_rejects_wrong_signature():
    blob = bytearray(_build_mk1(_tiny_midi()))
    blob[0] ^= 0xFF
    with pytest.raises(Mk1Error):
        decode_mk1(bytes(blob))


def test_rejects_corrupted_body():
    blob = bytearray(_build_mk1(_tiny_midi()))
    blob[-1] ^= 0xFF  # flip a ciphertext byte
    with pytest.raises(Mk1Error):
        decode_mk1(bytes(blob))


def test_zipcrypto_is_symmetric():
    cipher = _zipcrypto_encrypt(MK1_PASSWORD, b"hello world, karaoke")
    assert _ZipCrypto(MK1_PASSWORD).decrypt(cipher) == b"hello world, karaoke"
