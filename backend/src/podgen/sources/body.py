"""Bounded decoding of a captured body, independent of HTTP and extraction."""

import zlib


class ByteLimitExceeded(ValueError):
    pass


def decoded_body(document, maximum):
    encoding = document.headers.get("content-encoding", "identity").lower()
    raw = document.body
    if encoding in ("identity", ""):
        if len(raw) > maximum:
            raise ByteLimitExceeded("source_decoded_byte_limit")
        return raw
    if encoding not in ("gzip", "deflate"):
        raise ValueError("source_unsupported_content_encoding:" + encoding)
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS)
    result = decoder.decompress(raw, maximum + 1)
    if len(result) > maximum or decoder.unconsumed_tail:
        raise ByteLimitExceeded("source_decoded_byte_limit")
    if not decoder.eof or decoder.unused_data:
        raise ValueError("source_invalid_or_multiple_compressed_streams")
    return result
