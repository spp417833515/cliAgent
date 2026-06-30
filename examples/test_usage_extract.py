"""token 计量抽取单元测试(确定性,不连后端/不烧模型)。

证明 R-T 遥测单源底层契约:
  ① map_message:SDK StreamEvent/ResultMessage → UsageSnapshot/TurnEnd 的四项【独立】抽取 + total(账本总量,非上下文占用)。
  ② event_to_dict:UsageSnapshot/TurnEnd → 前端 JSON 形状(四项独立 + total + memory_id)。
  ③ _is_droppable:UsageSnapshot 是可降级增量,TurnEnd 是不可丢结构帧。

跑:.venv\\Scripts\\python.exe examples\\test_usage_extract.py
判据:全部断言通过 → 打印 ALL_PASS = True。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.events import UsageSnapshot, TurnEnd, TextDelta, map_message  # noqa: E402
from cliagent.serving.runtime import event_to_dict, _is_droppable           # noqa: E402


# ---- 伪 SDK 消息:map_message 只看 type(msg).__name__ 与少数属性 ----
class StreamEvent:
    def __init__(self, event):
        self.event = event


class ResultMessage:
    def __init__(self, usage=None, cost=None):
        self.usage = usage
        self.subtype = "success"
        self.is_error = False
        self.result = "ok"
        self.num_turns = 1
        self.duration_ms = 12
        self.total_cost_usd = cost


def only(msg):
    """map_message 是生成器;取唯一一个事件(本测试用例均产 0/1 个)。"""
    evs = list(map_message(msg))
    return evs[0] if evs else None


results = {}

# ① 轮首 message_start:四项【独立】不再合并;total=四项算术和。
ev = only(StreamEvent({"type": "message_start", "message": {"usage": {
    "input_tokens": 100, "cache_read_input_tokens": 50,
    "cache_creation_input_tokens": 10, "output_tokens": 5}}}))
ok = (isinstance(ev, UsageSnapshot) and ev.input_tokens == 100 and ev.cache_read_tokens == 50
      and ev.cache_creation_tokens == 10 and ev.output_tokens == 5 and ev.total_tokens == 165)
results["message_start → UsageSnapshot 四项独立(input=100 不再=160)+ total=165"] = ok

# ② 途中 message_delta:缺失字段当 0,不崩;total 随之。
ev = only(StreamEvent({"type": "message_delta", "usage": {"output_tokens": 42}}))
ok = (isinstance(ev, UsageSnapshot) and ev.input_tokens == 0 and ev.cache_read_tokens == 0
      and ev.output_tokens == 42 and ev.total_tokens == 42)
results["message_delta → UsageSnapshot(input缺省=0, output=42, total=42)"] = ok

# ③ content_block_delta 文本增量不受影响(仍出 TextDelta,不夹带 usage)。
ev = only(StreamEvent({"type": "content_block_delta",
                       "delta": {"type": "text_delta", "text": "hi"}}))
results["content_block_delta 仍出 TextDelta(不污染)"] = isinstance(ev, TextDelta) and ev.text == "hi"

# ④ usage 块缺省/为 None:_usage_fields 兜底 0,不抛(空 message_start)。
ev = only(StreamEvent({"type": "message_start", "message": {}}))
results["message_start 无 usage → UsageSnapshot(0...) 不崩"] = (
    isinstance(ev, UsageSnapshot) and ev.input_tokens == 0 and ev.total_tokens == 0)

# ⑤ ResultMessage → TurnEnd 携带四项独立终值 + total(同一 _usage_fields)。
ev = only(ResultMessage(usage={"input_tokens": 200, "cache_read_input_tokens": 1000,
                               "output_tokens": 80}, cost=0.01))
ok = (isinstance(ev, TurnEnd) and ev.input_tokens == 200 and ev.cache_read_tokens == 1000
      and ev.output_tokens == 80 and ev.total_tokens == 1280 and ev.total_cost_usd == 0.01)
results["ResultMessage → TurnEnd(四项独立, total=1280, cost=0.01)"] = ok

# ⑥ event_to_dict(UsageSnapshot) → 前端 usage_snapshot 帧(四项独立 + total + memory_id)。
d = event_to_dict(UsageSnapshot(memory_id="m1", input_tokens=100, cache_read_tokens=50,
                                cache_creation_tokens=10, output_tokens=5, total_tokens=165))
results["event_to_dict(UsageSnapshot)=四项独立+total+memory_id"] = (
    d == {"type": "usage_snapshot", "memory_id": "m1", "input": 100, "cache_read": 50,
          "cache_creation": 10, "output": 5, "total": 165})

# ⑦ event_to_dict(TurnEnd) → turn_end 帧带四项 + total + cost_usd。
d = event_to_dict(TurnEnd(input_tokens=200, output_tokens=80, cache_read_tokens=1000,
                          cache_creation_tokens=0, total_tokens=1280, total_cost_usd=0.01, result="ok"))
ok = (d["type"] == "turn_end" and d["input"] == 200 and d["output"] == 80
      and d["cache_read"] == 1000 and d["total"] == 1280 and d["cost_usd"] == 0.01)
results["event_to_dict(TurnEnd) 带四项+total+cost_usd"] = ok

# ⑧ 降级判定:UsageSnapshot 可丢(高频增量),TurnEnd 不可丢(结构帧)。
drop_usage = _is_droppable("event", UsageSnapshot(input_tokens=1, output_tokens=1))
keep_turn = not _is_droppable("event", TurnEnd(result="x"))
results["_is_droppable:UsageSnapshot 可丢 / TurnEnd 不可丢"] = drop_usage and keep_turn

print("=== token 计量抽取契约(R-T 四项独立)===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
