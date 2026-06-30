"""e2e 测试共享小工具:带令牌的请求头。

默认强制鉴权(P0-1)后,所有改动型 /api 请求必须带 X-Cliagent-Token。run_e2e.py 起后端时
生成令牌并经环境变量 CLIAGENT_TOKEN 同时传给后端与各测试子进程;此处据它产出请求头。
单跑某个测试时,先 `set CLIAGENT_TOKEN=<启动日志里的令牌>` 再运行即可。
"""
import os


def auth_headers() -> dict:
    tok = os.environ.get("CLIAGENT_TOKEN")
    return {"X-Cliagent-Token": tok} if tok else {}


# 模块级常量:导入即定;给 httpx.Client(..., headers=H) 用。
H = auth_headers()
