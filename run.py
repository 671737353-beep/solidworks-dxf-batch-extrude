#!/usr/bin/env python3
"""入口脚本，等价于 python -m swdxf.cli。"""

import sys

from swdxf.cli import main

if __name__ == "__main__":
    sys.exit(main())
