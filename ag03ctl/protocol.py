"""Рамка на Yamaha AG SysEx през USB-MIDI (AG03/AG06 1-во поколение и MK2).

Кадър:  F0 43 <dev> 3E 1C 78 00 | seqL seqH | cmdL cmdH | данни (7-битово пакетирани) | F7

* dev  = 0x10 за команди за промяна (cmd & 0x1000), 0x30 за заявки; отговорът е с другата стойност.
* seq  = брояч в две 7-битови половини; отговорът го повтаря.
* cmd  = 16-битова команда, младшият байт първи. Отговорът е cmd | 0x4000.
* данните са 8-битови байтове, пакетирани в 7-битови, младшият бит първи.

Рамката е описана от linux-agctl (MIT) за MK2 и е потвърдена на AG03 MK1 (USB 0499:170d),
който отговаря на същата заявка за модел с „AG03“.
"""

from __future__ import annotations

from dataclasses import dataclass

HEADER_TAIL = bytes((0x3E, 0x1C, 0x78, 0x00))

# Команди
CMD_DSP_WRITE = 0x1000      # адрес:u16 LE, n-1:u16 LE, думи:u16 LE[n]
CMD_SET_HASH = 0x1006       # payload: 32-byte scene hash
CMD_SWITCH = 0x1030         # payload: idx, on
CMD_METERS = 0x1040         # payload: 1 = start, 0 = stop
CMD_FOOTSWITCH = 0x1050     # payload: 0x10, fn
CMD_GET_HASH = 0x2006       # reply: 32-byte hash
CMD_INFO = 0x2F00           # payload: id:u16 LE, 0, 0
EVT_STATUS = 0x6041         # непоискан кадър с нивата и бутоните

REPLY_BIT = 0x4000


def pack7(data: bytes) -> bytes:
    out = bytearray()
    acc = 0
    nbits = 0
    for b in data:
        acc |= b << nbits
        nbits += 8
        while nbits >= 7:
            out.append(acc & 0x7F)
            acc >>= 7
            nbits -= 7
    if nbits:
        out.append(acc & 0x7F)
    return bytes(out)


def unpack7(data: bytes) -> bytes:
    out = bytearray()
    acc = 0
    nbits = 0
    for b in data:
        acc |= (b & 0x7F) << nbits
        nbits += 7
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
    return bytes(out)


@dataclass
class Frame:
    dev: int
    seq: int
    cmd: int
    data: bytes

    @property
    def is_reply(self) -> bool:
        return bool(self.cmd & REPLY_BIT)


def build(cmd: int, payload: bytes = b"", seq: int = 0) -> bytes:
    dev = 0x10 if cmd & 0x1000 else 0x30
    out = bytearray((0xF0, 0x43, dev))
    out += HEADER_TAIL
    out += bytes((seq & 0x7F, (seq >> 7) & 0x7F, cmd & 0xFF, (cmd >> 8) & 0xFF))
    out += pack7(payload)
    out.append(0xF7)
    return bytes(out)


def parse(raw: bytes) -> Frame | None:
    if len(raw) < 12 or raw[0] != 0xF0 or raw[1] != 0x43 or raw[-1] != 0xF7:
        return None
    if raw[3:7] != HEADER_TAIL:
        return None
    seq = raw[7] | (raw[8] << 7)
    cmd = raw[9] | (raw[10] << 8)
    return Frame(dev=raw[2], seq=seq, cmd=cmd, data=unpack7(raw[11:-1]))


def info_payload(info_id: int) -> bytes:
    return bytes((info_id & 0xFF, (info_id >> 8) & 0xFF, 0, 0))


def dsp_write_payload(addr: int, words: list[int]) -> bytes:
    out = bytearray(addr.to_bytes(2, "little"))
    out += (len(words) - 1).to_bytes(2, "little")
    for w in words:
        out += (w & 0xFFFF).to_bytes(2, "little")
    return bytes(out)
