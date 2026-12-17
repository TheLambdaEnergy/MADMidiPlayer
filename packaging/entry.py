"""PyInstaller 的入口脚本。

打包工具需要一个真正带 ``__main__`` 的脚本文件，不能直接对着 ``-m midivis``
打包。这里只做一件事：把控制权交给 :func:`midivis.__main__.main`。
"""

from midivis.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
