"""cliagent serving 层。

启动: uvicorn cliagent.serving.app:app --port 8000
(注意: 不在此 __init__ 重新导出 `app`, 以免遮蔽同名子模块 serving.app)
"""
