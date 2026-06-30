"""命令行 / 打包入口:`python -m cliagent` 或打包后的 exe。

单进程同源:一个 uvicorn 同时托管前端(web/dist)+ API(:8000),无需 Vite。
令牌沿用 app 的 _TOKEN(默认强制鉴权);打开带令牌的本机链接。
环境变量:CLIAGENT_HOST / CLIAGENT_PORT / CLIAGENT_NO_BROWSER=1(不自动开浏览器)。
"""
from __future__ import annotations

import os
import webbrowser


def main() -> None:
    import uvicorn

    from cliagent.serving.app import app, _TOKEN   # 绝对导入:供 `python -m cliagent` 与 PyInstaller 顶层入口都可用

    host = os.environ.get("CLIAGENT_HOST", "127.0.0.1")
    port = int(os.environ.get("CLIAGENT_PORT", "8000"))
    url = f"http://{host}:{port}/?token={_TOKEN}"
    print(f"[cliagent] 单进程已就绪,打开:{url}", flush=True)
    if os.environ.get("CLIAGENT_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except Exception:
            pass
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
