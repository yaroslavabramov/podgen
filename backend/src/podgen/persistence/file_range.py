"""A seekable slice shared by multipart uploads and local audio reads."""

import io


class FileRange(io.RawIOBase):
    """Neither seek probes nor reads can cross the selected half-open byte interval."""

    def __init__(self, path, start, length):
        if start < 0 or length < 0:
            raise ValueError("invalid_file_range")
        self.source = path.open("rb")
        self.start, self.length, self.position = start, length, 0
        try:
            self.source.seek(start)
        except BaseException:
            self.close()
            raise

    def fileno(self):
        return self.source.fileno()

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        position = offset if whence == 0 else self.position + offset if whence == 1 else self.length + offset
        if whence not in (0, 1, 2) or not 0 <= position <= self.length:
            raise ValueError("invalid_part_seek")
        self.source.seek(self.start + position)
        self.position = position
        return position

    def read(self, size=-1):
        remaining = self.length - self.position
        data = self.source.read(remaining if size is None or size < 0 else min(size, remaining))
        self.position += len(data)
        return data

    def close(self):
        if hasattr(self, "source"):
            self.source.close()
        super().close()
