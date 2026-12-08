"""Reader for Cante ``.mk1`` karaoke files.

Cante (i.Tech Brasil) is the Brazilian counterpart to RealOrche; where RealOrche
stores songs as ``.st3`` (see :mod:`st3`), Cante stores them as ``.mk1``. The
format has no public documentation; it was worked out from sample files and a
static reading of the Cante loader.

An ``.mk1`` file is a ZIP archive with a private local-header signature
(``87 0A D6 30`` in place of ``PK\\x03\\x04``). It holds a single entry: a
standard Soft Karaoke ``.kar`` MIDI file, stored with method 8 (deflate) and
protected with traditional PKWARE (ZipCrypto) encryption under a fixed password.
Decoding is pure interoperability: parse the header, ZipCrypto-decrypt the body,
inflate it, and hand the embedded MIDI to the ordinary ``.kar`` path.
"""

from __future__ import annotations

from i18n import tr

import struct
import zlib

# Private signature replacing the ZIP local-file-header magic "PK\x03\x04".
MK1_SIGNATURE = b"\x87\x0a\xd6\x30"

# Fixed password Cante uses to initialise the ZipCrypto keys, recovered from the
# loader. The payload is one of the user's own karaoke files, so decrypting it is
# interoperability, not circumvention of content protection.
MK1_PASSWORD = b"bqN,Sepc;MqD,PAmnC!"

# Traditional PKWARE stream-cipher constants.
_KEY0, _KEY1, _KEY2 = 0x12345678, 0x23456789, 0x34567890
_MULT = 0x08088405
_MASK = 0xFFFFFFFF

# ZipCrypto prefixes every stream with a 12-byte random encryption header whose
# last byte must match the high byte of the file's CRC-32 (general-purpose bit 3
# is clear in these files, so the modification time is not used instead).
_ENCRYPTION_HEADER_LEN = 12


class Mk1Error(ValueError):
    """The file is not a valid ``.mk1`` archive; the message is user-facing."""


def _crc32_table() -> list[int]:
    table = []
    for index in range(256):
        value = index
        for _ in range(8):
            value = (value >> 1) ^ 0xEDB88320 if value & 1 else value >> 1
        table.append(value)
    return table


_CRC_TABLE = _crc32_table()


class _ZipCrypto:
    """The three-key PKWARE stream cipher used by classic ZIP encryption."""

    def __init__(self, password: bytes) -> None:
        self._keys = [_KEY0, _KEY1, _KEY2]
        for byte in password:
            self._update(byte)

    def _update(self, byte: int) -> None:
        key0, key1, key2 = self._keys
        key0 = (key0 >> 8) ^ _CRC_TABLE[(key0 ^ byte) & 0xFF]
        key1 = (key1 + (key0 & 0xFF)) & _MASK
        key1 = (key1 * _MULT + 1) & _MASK
        key2 = (key2 >> 8) ^ _CRC_TABLE[(key2 ^ (key1 >> 24)) & 0xFF]
        self._keys = [key0, key1, key2]

    def decrypt(self, data: bytes) -> bytes:
        out = bytearray(len(data))
        for position, cipher in enumerate(data):
            temp = (self._keys[2] | 2) & 0xFFFF
            plain = cipher ^ (((temp * (temp ^ 1)) >> 8) & 0xFF)
            self._update(plain)
            out[position] = plain
        return bytes(out)


def decode_mk1(data: bytes) -> bytes:
    """Return the standard MIDI (Soft Karaoke) bytes embedded in an ``.mk1`` file."""
    if len(data) < 0x1E or data[:4] != MK1_SIGNATURE:
        raise Mk1Error(tr("Não é um arquivo .mk1 válido."))

    method = struct.unpack_from("<H", data, 0x08)[0]
    flags = struct.unpack_from("<H", data, 0x06)[0]
    crc = struct.unpack_from("<I", data, 0x0E)[0]
    comp_size = struct.unpack_from("<I", data, 0x12)[0]
    uncomp_size = struct.unpack_from("<I", data, 0x16)[0]
    name_len = struct.unpack_from("<H", data, 0x1A)[0]
    extra_len = struct.unpack_from("<H", data, 0x1C)[0]

    if not flags & 0x1:
        raise Mk1Error(tr("Formato .mk1 inesperado (sem criptografia)."))
    if method != 8:
        raise Mk1Error(tr("Compressão .mk1 não suportada: {0}").format(method))

    body_start = 0x1E + name_len + extra_len
    body = data[body_start : body_start + comp_size] if comp_size else data[body_start:]
    if len(body) <= _ENCRYPTION_HEADER_LEN:
        raise Mk1Error(tr("Arquivo .mk1 truncado."))

    plain = _ZipCrypto(MK1_PASSWORD).decrypt(body)
    if plain[_ENCRYPTION_HEADER_LEN - 1] != (crc >> 24) & 0xFF:
        raise Mk1Error(tr("Senha .mk1 incorreta ou arquivo corrompido."))

    try:
        midi = zlib.decompress(plain[_ENCRYPTION_HEADER_LEN:], -15)
    except zlib.error as exc:
        raise Mk1Error(tr("Não consegui descomprimir o .mk1: {0}").format(exc)) from exc

    if uncomp_size and len(midi) != uncomp_size:
        raise Mk1Error(tr("Tamanho do .mk1 descomprimido inesperado."))
    if zlib.crc32(midi) & _MASK != crc:
        raise Mk1Error(tr("Verificação de integridade do .mk1 falhou."))
    return midi
