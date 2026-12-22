"""Reading XML from presentations, which may come from anyone.

lxml before 5.0 loads external entities by default (a crafted file could pull local files into what the
helper returns), so every presentation part is read with entities, DTDs and network access off,
whatever lxml version is installed. Parts are size-checked before they are unzipped.
"""

from __future__ import annotations

import zipfile

from lxml import etree

PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
MAX_PART = 64 * 1024 * 1024  # bytes, unzipped: far more than any slide or theme needs


def parse(data: bytes):
    return etree.fromstring(data, PARSER)


def read_part(z: zipfile.ZipFile, name: str) -> bytes:
    if z.getinfo(name).file_size > MAX_PART:
        raise ValueError(f"{name} is too large")
    return z.read(name)


def parse_part(z: zipfile.ZipFile, name: str):
    return parse(read_part(z, name))
