"""Atomic local writes and actionable capacity failures."""
import errno
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

MIN_FREE_BYTES = 32 * 1024 * 1024
STORAGE_ERRORS = (OSError, sqlite3.Error)
FULL_MESSAGE = '磁盘可用空间不足，本次操作未完成保存。请释放空间后重试；已有记录不会被本次失败覆盖。'


def is_capacity_error(error):
    code = getattr(error, 'sqlite_errorcode', None)
    return (getattr(error, 'errno', None) in (errno.ENOSPC, errno.EDQUOT)
            or getattr(error, 'winerror', None) in (39, 112)
            or code is not None and code & 0xff == sqlite3.SQLITE_FULL
            or isinstance(error, sqlite3.Error) and 'database or disk is full' in str(error).lower())


def storage_message(error):
    return FULL_MESSAGE if is_capacity_error(error) else '本地文件或档案数据库读写失败，请检查磁盘和文件权限后重试。'


def capacity(path):
    root = Path(path).resolve()
    while not root.exists():
        root = root.parent
    free = shutil.disk_usage(root).free
    return dict(free_bytes=free, minimum_free_bytes=MIN_FREE_BYTES, low_space=free < MIN_FREE_BYTES)


def require_space(path, size=0):
    info = capacity(path)
    if info['free_bytes'] < MIN_FREE_BYTES + size:
        raise OSError(errno.ENOSPC, FULL_MESSAGE, str(path))


def atomic_write(path, data):
    """Never replace a valid record until the complete new bytes are flushed."""
    path = Path(path)
    require_space(path.parent, len(data))
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', prefix=path.stem+'.', suffix='.tmp',
                                         dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
