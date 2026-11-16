#!/usr/bin/env python3
"""Add or replace labels in Generals string tables (generals.csf).

Usage:
    ./csf_add_labels.py csf_labels/mac_fullscreen_hint.json GO_Mac_Patch/*/Data/*/generals.csf

The labels file maps each label to its text per language. The language of a table is the
name of the folder that holds it (Data/<Language>/generals.csf); a language missing from
the labels file gets the English text. Untouched entries are copied byte for byte, so
running the script twice leaves the table unchanged.

The format mirrors GameTextManager::parseCSF and writeTable: a 24-byte header, then
'LBL ' entries with 'STR ' or 'STRW' strings stored as bitwise-inverted UTF-16LE.
"""

import json
import os
import struct
import sys

CSF_ID = b" FSC"
LABEL_ID = b" LBL"
STRING_ID = b" RTS"
STRING_WITH_WAVE_ID = b"WRTS"
HEADER = struct.Struct("<4s5i")
FALLBACK_LANGUAGE = "English"


class Entry:
    def __init__(self, label, raw):
        self.label = label
        self.raw = raw


class Table:
    def __init__(self, header, entries):
        self.header = header
        self.entries = entries

    @classmethod
    def read(cls, path):
        with open(path, "rb") as stream:
            data = stream.read()

        header = list(HEADER.unpack_from(data, 0))
        if header[0] != CSF_ID:
            raise ValueError(f"{path}: not a CSF table")

        entries = []
        offset = HEADER.size
        while offset < len(data):
            entry, offset = read_entry(data, offset, path)
            entries.append(entry)
        return cls(header, entries)

    def put(self, label, text):
        raw = encode_entry(label, text)
        for entry in self.entries:
            if entry.label.lower() == label.lower():
                changed = entry.raw != raw
                entry.raw = raw
                return "replaced" if changed else "unchanged"

        self.entries.append(Entry(label, raw))
        self.header[2] += 1
        self.header[3] += 1
        return "added"

    def write(self, path):
        with open(path, "wb") as stream:
            stream.write(HEADER.pack(*self.header))
            for entry in self.entries:
                stream.write(entry.raw)


def read_entry(data, offset, path):
    start = offset
    label_id, string_count, label_length = struct.unpack_from("<4sii", data, offset)
    if label_id != LABEL_ID:
        raise ValueError(f"{path}: expected a label at offset {offset}")

    offset += 12
    label = data[offset:offset + label_length].decode("latin-1")
    offset += label_length
    for _ in range(string_count):
        offset = skip_string(data, offset, path)
    return Entry(label, data[start:offset]), offset


def skip_string(data, offset, path):
    string_id, length = struct.unpack_from("<4si", data, offset)
    if string_id not in (STRING_ID, STRING_WITH_WAVE_ID):
        raise ValueError(f"{path}: expected a string at offset {offset}")

    offset += 8 + length * 2
    if string_id != STRING_WITH_WAVE_ID:
        return offset

    (wave_length,) = struct.unpack_from("<i", data, offset)
    return offset + 4 + wave_length


def encode_entry(label, text):
    label_bytes = label.encode("latin-1")
    encoded = text.encode("utf-16-le")
    units = struct.unpack(f"<{len(encoded) // 2}H", encoded)
    inverted = struct.pack(f"<{len(units)}H", *(~unit & 0xFFFF for unit in units))
    return (
        struct.pack("<4sii", LABEL_ID, 1, len(label_bytes))
        + label_bytes
        + struct.pack("<4si", STRING_ID, len(units))
        + inverted
    )


def language_of(path):
    return os.path.basename(os.path.dirname(os.path.abspath(path)))


def text_for(texts, language):
    return texts.get(language, texts[FALLBACK_LANGUAGE])


def apply_labels(labels, path):
    table = Table.read(path)
    language = language_of(path)
    results = [f"{label} {table.put(label, text_for(texts, language))}" for label, texts in labels.items()]
    table.write(path)
    print(f"{path} [{language}]: " + ", ".join(results))


def main(argv):
    if len(argv) < 3:
        print(__doc__.strip())
        return 1

    with open(argv[1], encoding="utf-8") as stream:
        labels = json.load(stream)

    for path in argv[2:]:
        apply_labels(labels, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
