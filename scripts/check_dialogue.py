"""用真实的离线语音识别和模拟的无线网卡，验证无停顿唤醒、追问和重启后记忆。"""

import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.assistant import Assistant
from backend.audio.voice import Decoder, Voice
from backend.integrations import wifi
from backend.storage import Store
from scripts.check_voice import decode, sample


async def check(directory: Path) -> None:
    store = Store(directory)
    engine = Decoder(store.config)
    start = decode(engine, sample("小鹏小鹏帮我打开热点"))
    answer = decode(engine, sample("打开热点A"))
    options = [wifi.Network(name, name) for name in ("热点A", "热点B", "热点C")]
    with (
        patch.object(wifi, "scan", return_value=options),
        patch.object(wifi, "connect", return_value=True) as connect,
        patch.object(Voice, "enable"),
        patch.object(Voice, "speak") as play,
    ):
        bot = Assistant(store)
        bot.update({"listen": True})
        bot.heard(start)
        async with asyncio.timeout(4):
            while not bot.question:
                await asyncio.sleep(0.02)
        print("连续指令", start)
        print("语音追问", play.call_args.args[0])
        assert bot.question["options"][:3] == [n.name for n in options]
        connect.assert_not_called()
        bot.heard(answer)
        await asyncio.wait_for(bot.job, timeout=3)
        print("免唤醒回答", answer)
        assert store.get("hotspot") == "热点A"
        store.close()
        second = Store(directory)
        again = Assistant(second)
        again.heard(start)
        await asyncio.wait_for(again.job, timeout=3)
        assert [call.args[0].name for call in connect.call_args_list] == ["热点A", "热点A"]
        assert again.question is None
        second.close()
        print("重启验证通过，第二次直接复用热点A。未操作真实网卡。")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        asyncio.run(check(Path(tmp)))
