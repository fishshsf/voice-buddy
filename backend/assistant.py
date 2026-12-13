import asyncio
import secrets
from collections import deque
from time import monotonic

from .agent.mcp import TaskError
from .agent.runtime import run_agent
from .audio.voice import Voice, wake_command
from .config import LOG
from .storage import Store


class Assistant:
    def __init__(self, store: Store):
        self.store = store
        self.prefs = store.settings()
        self.configured = bool(store.key())
        self.mic = "off"
        self.messages = deque(maxlen=40)
        self.job = None
        self.follow = None
        self.question = None
        self.listening_until = 0
        self.step = ""
        self.loop = asyncio.get_running_loop()
        self.voice = Voice(
            lambda t: self.loop.call_soon_threadsafe(self.heard, t),
            lambda m: self.loop.call_soon_threadsafe(self.set_mic, m),
            store.config,
        )
        self.update({})

    def update(self, patch: dict) -> None:
        self.store.save_settings(patch)
        self.prefs.update(patch)
        self.voice.tts = self.prefs["speak"]
        self.voice.enable(self.prefs["listen"])
        if not self.prefs["listen"]:
            self.listening_until = 0
            self.mic = "off"
        LOG.info("settings.updated listen=%s", self.prefs["listen"])

    def set_mic(self, mic):
        if self.prefs["listen"]:
            self.mic = mic

    def snapshot(self) -> dict:
        return dict(
            **self.prefs,
            mic=self.mic,
            configured=self.configured,
            model=self.store.config.deepseek_model,
            messages=list(self.messages),
            pending=self.question,
            step=self.step,
            busy=self.job is not None,
            awake=monotonic() < self.listening_until,
            speaking=self.voice.mute.is_set(),
            preference=self.store.get("hotspot"),
        )

    def add(self, role, text):
        self.messages.append(dict(id=secrets.token_hex(6), role=role, text=text))

    def heard(self, text: str) -> None:
        if not self.prefs["listen"] or self.voice.mute.is_set():
            return
        command = wake_command(text, self.prefs["wake"])
        if command is None:
            if monotonic() >= self.listening_until:
                return
            command = text.strip()
        else:
            LOG.info("voice.wake")
        if not command:
            # 单独唤醒时静默点亮，不播放提示音盖住紧接着的命令。
            self.listening_until = monotonic() + self.store.config.wake_timeout_seconds
            return
        if self.question and self.question["confirm"]:
            return
        self.submit(command, "voice")

    def submit(self, text: str, source: str = "keyboard", approval: str | None = None) -> bool:
        text = text.strip()
        if not text:
            return False
        if self.follow and not self.follow.done():
            if self.question["confirm"] and approval != self.question["id"]:
                return False
            if text in {"取消", "停止", "算了", "不用了", "结束"}:
                self.cancel()
                return True
            self.add("user", text)
            self.listening_until = 0
            self.follow.set_result(text)
            return True
        if self.job or approval:
            return False
        self.add("user", text)
        self.listening_until = 0
        self.voice.busy = True
        self.step = "准备执行"
        self.job = asyncio.create_task(self.execute(text, source))
        self.job.add_done_callback(self.release)
        return True

    def release(self, job):
        # 在协程首次调度前取消时，内部 finally 不会运行。
        if self.job is job:
            self.job = None
            self.voice.busy = False
            self.step = ""

    def progress(self, message):
        self.step = message

    async def ask(self, text: str, options: list[str], confirm: bool = False) -> str:
        self.add("assistant", text)
        self.question = {"id": secrets.token_hex(12), "options": options, "confirm": confirm}
        self.follow = self.loop.create_future()
        self.voice.busy = False
        self.step = ""
        if confirm:
            self.voice.speak("请在小鹏窗口核对并确认操作。")
        else:
            self.voice.speak(text)
            # 只在有明确问题的短时间内接收无唤醒词的回答，超时可重新唤醒或打字。
            self.listening_until = (
                monotonic()
                + self.store.config.followup_seconds
                + min(35, len(text) / 4 if self.voice.tts else 0)
            )
        LOG.info("task.wait confirmation=%s", confirm)
        try:
            return await asyncio.wait_for(self.follow, self.store.config.question_timeout_seconds)
        except TimeoutError as e:
            raise TaskError("等待回复超时，任务已停止。") from e
        finally:
            self.listening_until = 0
            self.voice.busy = True
            self.follow = None
            self.question = None

    def cancel(self):
        if self.job:
            self.job.cancel()
        self.listening_until = 0

    async def execute(self, text, source):
        LOG.info("task.start source=%s", source)
        try:
            answer = await run_agent(text, self.store, self.ask, self.progress)
            self.add("assistant", answer)
            self.voice.speak(answer)
            LOG.info("task.complete")
        except asyncio.CancelledError:
            self.add("assistant", "已停止后续操作。")
            LOG.info("task.cancel")
        except TaskError as e:
            self.add("error", str(e))
            self.voice.speak(str(e))
            LOG.warning("task.failed type=%s", type(e).__name__)
        except Exception as e:
            LOG.error("task.error type=%s", type(e).__name__)
            self.add("error", "未能完成任务。请检查目标应用是否已登录、窗口是否可用。")
            self.voice.speak("操作没有完成，请查看小鹏窗口。")
        finally:
            self.job = None
            self.voice.busy = False
            self.step = ""
