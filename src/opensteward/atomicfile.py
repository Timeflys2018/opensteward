"""原子写文件：要么旧内容，要么新内容，不会留下半个文件。

两处必须原子：用户凭据与产品配置。它们都是"进程被杀在半路，文件就废了"的类型，
而配置坏掉的后果是服务起不来。

`credentials.py` 里原本有一份实现，这里抽出来共用——三份各自实现的话，
迟早有一份会漏掉 fsync 或漏掉临时文件清理。
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def atomic_write_text(path: Path, text: str, *, mode: int | None = None) -> None:
    """把 ``text`` 原子地写到 ``path``。

    步骤：同目录建临时文件 → 写入并 fsync → （可选）收紧权限 → `os.replace` 替换。

    - 临时文件必须与目标**同目录**，否则 `os.replace` 会跨文件系统，退化成复制+删除，
      那一刻就不是原子的了。
    - 先 fsync 再 replace：只保证 rename 原子而不保证内容落盘，断电后可能得到一个
      空文件。这条是 `credentials.py` 里已经踩过的。
    - `mode` 在 replace **之前**设：替换后再 chmod 会有一个窗口期文件是可读的，
      密钥文件不能有这个窗口。

    OSError 由调用方转换成它自己的错误类型——这一层只负责机制，不知道"凭据"或"配置"的语义。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        fd, temp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=f".{path.name}-", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temp_path, mode)
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                logger.debug("临时文件清理失败: %s", temp_path, exc_info=True)
