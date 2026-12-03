# SPDX-License-Identifier: EUPL-1.2
"""The static files for the assets image, stored compressed too:

    precompress.py STATIC OUT

copies STATIC to OUT/plain, with a gzip copy (``x.css.gz``) beside every
text file that compresses, for nginx's ``gzip_static``, and puts the zstd
copy of each such file under the same name in OUT/zstd (nginx has no zstd
module; ``container/nginx.conf`` serves from that tree when the client
accepts zstd)."""

import gzip
import pathlib
import shutil
import sys
from compression import zstd

#: What is worth compressing; images and fonts are compressed already.
SUFFIXES = {".css", ".js", ".mjs", ".map", ".json", ".svg", ".txt", ".html", ".xml"}


def main(static, out):
    plain, packed = out / "plain", out / "zstd"
    shutil.copytree(static, plain)
    for path in sorted(plain.rglob("*")):
        if path.suffix not in SUFFIXES or not path.is_file():
            continue
        data = path.read_bytes()
        zipped = gzip.compress(data, compresslevel=9, mtime=0)
        if len(zipped) < len(data):
            path.with_name(path.name + ".gz").write_bytes(zipped)
        squeezed = zstd.compress(data, level=19)
        if len(squeezed) < len(data):
            target = packed / path.relative_to(plain)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(squeezed)
    packed.mkdir(exist_ok=True)


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
