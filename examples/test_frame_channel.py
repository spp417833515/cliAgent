"""FrameChannel 单元测试(确定性,不连后端/不烧模型)——证明卡住根治的三不变量。

跑:.venv\\Scripts\\python.exe examples\\test_frame_channel.py
判据:全部断言通过 → 打印 ALL_PASS = True。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving._frame_channel import FrameChannel  # noqa: E402

# 测试用降级判定:kind=="d" 是增量(可丢);其余为结构帧(不可丢)。
def is_droppable(kind, payload):
    return kind == "d"


def drain_sync(ch):
    """把当前已缓冲的帧全取出(close 后无等待),返回列表。"""
    async def _go():
        out = []
        while True:
            item = await ch.get()
            if item is None:
                break
            out.append(item)
        return out
    return asyncio.run(_go())


results = {}

# I2 + 内存界:狂灌增量,缓冲恒 <= CAP;put 同步返回(永不阻塞/抛)。
ch = FrameChannel(cap=512, is_droppable=is_droppable)
for i in range(5000):
    ch.put("d", i)            # 若会阻塞,这里早就卡死了
assert len(ch._buf) <= 512, len(ch._buf)
results["I2 增量灌满:缓冲有界且 put 不阻塞"] = True

# I1 终帧必达(增量饱和场景):缓冲塞满增量后放结构 done → 排空后必能取到 done。
ch = FrameChannel(cap=512, is_droppable=is_droppable)
for i in range(2000):
    ch.put("d", i)
ch.put("done", None)
ch.close()
frames = drain_sync(ch)
assert ("done", None) in frames, "终帧 done 丢失!"
results["I1 增量饱和下 done 必达"] = ("done", None) in frames

# I1 终帧必达(病态结构洪泛):缓冲全是结构帧仍要塞下最新 done → done 必在,且为最后一帧。
ch = FrameChannel(cap=8, is_droppable=is_droppable)
for i in range(8):
    ch.put("tool", i)         # 填满全结构帧
ch.put("done", "LAST")        # 无增量可挤 → 挤掉最旧结构帧,done 入列
ch.close()
frames = drain_sync(ch)
assert frames[-1] == ("done", "LAST"), frames
assert len(frames) <= 8, frames
results["I1 结构洪泛下 done 仍必达(挤旧不挤新)"] = frames[-1] == ("done", "LAST")

# 结构帧不被增量挤压:混入增量与结构,结构帧一条不少。
ch = FrameChannel(cap=4, is_droppable=is_droppable)
ch.put("s", "A"); ch.put("d", 1); ch.put("s", "B"); ch.put("d", 2)
ch.put("s", "C"); ch.put("s", "D")     # 触发腾位:应挤掉增量,保留 A B C D
ch.close()
frames = drain_sync(ch)
structs = [p for (k, p) in frames if k == "s"]
assert structs == ["A", "B", "C", "D"], structs
results["结构帧不可丢(挤的是增量)"] = structs == ["A", "B", "C", "D"]

# I3 + 顺序:close 后排空返回 None;close 后 put 是黑洞。
ch = FrameChannel(cap=16, is_droppable=is_droppable)
ch.put("s", "x"); ch.put("s", "y")
ch.close()
ch.put("s", "z")                       # 黑洞:不应出现
frames = drain_sync(ch)
assert frames == [("s", "x"), ("s", "y")], frames
results["I3 close 后排空→None;close 后 put 黑洞"] = frames == [("s", "x"), ("s", "y")]

# 消费者先等待、生产者后投递:get 阻塞 → put 唤醒(无忙等/无计时器)。
async def wakeup_case():
    ch = FrameChannel(cap=8, is_droppable=is_droppable)
    async def producer():
        await asyncio.sleep(0.02)
        ch.put("s", "hello")
        ch.put("done", None)
        ch.close()
    got = []
    task = asyncio.create_task(producer())
    while True:
        item = await ch.get()          # 第一次会真 await(缓冲空)
        if item is None:
            break
        got.append(item)
    await task
    return got

got = asyncio.run(wakeup_case())
assert got == [("s", "hello"), ("done", None)], got
results["消费者等待被 put 唤醒(无忙等)"] = got == [("s", "hello"), ("done", None)]

print("=== FrameChannel 不变量 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
