"""打包入口：用绝对导入启动桌面界面，避免把包内 __main__ 当脚本执行。"""

import sys

from relay.__main__ import main
from relay.providers import RelayError

if __name__ == "__main__":
    try:
        main()
    except (ValueError, RelayError) as error:
        sys.exit(str(error))
