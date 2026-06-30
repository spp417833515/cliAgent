"""B4 _tasks TTL:`list_active_tasks` 顺手剔除超 TTL 无更新的幽灵 task(终态通知丢失防泄漏)。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.core.agent import Agent, _TASK_TTL_SEC  # noqa: E402


def test_stale_task_pruned_fresh_kept():
    a = Agent.__new__(Agent)              # 绕过 __init__(不连子进程),只测纯内存逻辑
    now = time.monotonic()
    a._tasks = {
        "ghost": {"task_id": "ghost", "status": "running", "ts": now - _TASK_TTL_SEC - 10},
        "alive": {"task_id": "alive", "status": "running", "ts": now},
    }
    active = a.list_active_tasks()
    assert [t["task_id"] for t in active] == ["alive"]
    assert "ghost" not in a._tasks        # 幽灵 task 已剔除(防 _tasks 无界泄漏)
    assert "alive" in a._tasks
