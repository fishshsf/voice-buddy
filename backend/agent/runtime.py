"""DeepSeek Anthropic 消息协议及单步工具调用循环。"""

import re
import ssl

import httpx

from ..config import LOG, ROOT, Settings
from ..integrations.wifi import intent, network_task
from ..integrations.windows import lock_workstation
from ..storage import Store
from .desktop import Desktop
from .mcp import TaskError

SKILL = (ROOT / "skills/computer-use/SKILL.md").read_text(encoding="utf-8")
ACTIONS = {
    "open_app": "启动应用",
    "windows": "查找窗口",
    "observe": "读取窗口",
    "click": "点击控件",
    "type_text": "输入内容",
    "press_key": "按键",
    "ask": "等待补充",
    "network": "查看网络",
}


def schema(name, description, required, **params):
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": {k: {"type": v} for k, v in params.items()},
            "required": required.split(),
            "additionalProperties": False,
        },
    }


COMMON = dict(window="integer", reason="string", foreground="boolean", sensitive="boolean")
TOOLS = [
    schema("open_app", "按 Windows 开始菜单的应用名打开并列出匹配窗口。", "app", app="string"),
    schema("windows", "按应用名或标题关键词搜索已打开的窗口。", "app", app="string"),
    schema(
        "observe",
        "读取指定窗口的可访问控件。仅必要时用 image=true 附上目标窗口截图。",
        "window",
        window="integer",
        image="boolean",
    ),
    schema(
        "click",
        "点击最新快照中 [N] 的 index，或者截图中的 x,y。double 表示双击。",
        "window reason",
        index="integer",
        x="integer",
        y="integer",
        double="boolean",
        **COMMON,
    ),
    schema(
        "type_text",
        "输入单行文本，可指定编辑框 index，否则输入到焦点。",
        "window reason text",
        index="integer",
        text="string",
        **COMMON,
    ),
    schema(
        "press_key",
        "按键 return,tab,escape,up,down,left,right,space,ctrl+f,ctrl+a,ctrl+return",
        "window reason key",
        key="string",
        **COMMON,
    ),
    schema("ask", "用中文向用户追问一个问题，等待回复。", "question", question="string"),
    schema(
        "network",
        "处理本次用户的 Wi-Fi 或热点请求。",
        "",
    ),
]


async def message(
    client: httpx.AsyncClient, key: str, history: list, config: Settings
) -> list[dict]:
    try:
        res = await client.post(
            config.endpoint,
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            json={
                "model": config.deepseek_model,
                "max_tokens": config.model_max_tokens,
                "system": SKILL,
                "messages": history,
                "tools": TOOLS,
                "thinking": {"type": "disabled"},
            },
        )
    except httpx.HTTPError as e:
        raise TaskError("暂时连不上 DeepSeek，请检查网络后重试。") from e
    if res.status_code != 200:
        LOG.warning("model.http status=%d", res.status_code)
        raise TaskError(
            {
                401: "密钥无效，请到设置中更新。",
                402: "DeepSeek 账户余额不足。",
                429: "模型服务繁忙，请稍后再试。",
            }.get(res.status_code, f"模型请求失败（{res.status_code}），请稍后再试。")
        )
    return res.json()["content"]


def is_lock_command(text: str) -> bool:
    # 只匹配整句，避免把否定、咨询或待发送的消息当作本机指令。
    command = re.sub(r"\s+", "", text).rstrip("。.!！")
    return bool(
        re.fullmatch(
            r"(?:请|麻烦)?(?:帮我|给我)?"
            r"(?:关机|锁屏|(?:关掉?|关闭|锁定|锁住?)(?:一下)?(?:我的)?电脑"
            r"|(?:把|将)?(?:我的)?电脑(?:关掉?|关闭|关机|锁上|锁定|锁住?)"
            r"|锁定屏幕|把屏幕锁上)"
            r"(?:一下|了)?[吧啊呀]?",
            command,
        )
    )


async def run_agent(text: str, store: Store, ask, progress) -> str:
    if is_lock_command(text):
        progress("正在锁屏")
        if not lock_workstation():
            raise TaskError("锁屏请求失败，请按 Win + L 手动锁屏。")
        return "已请求锁屏，电脑会继续运行。"
    config = store.config
    if intent(text):
        return await network_task(text, store, ask, progress)
    key = store.key()
    if not key:
        raise TaskError("请在设置中填写 DeepSeek API 密钥，再使用桌面任务。")
    desktop = Desktop(text, ask, config)
    history = [{"role": "user", "content": text}]
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                config.model_timeout_seconds, connect=min(9, config.model_timeout_seconds)
            ),
            trust_env=False,
            transport=httpx.AsyncHTTPTransport(
                verify=ssl.create_default_context(), retries=1, trust_env=False
            ),
        ) as client:
            for step in range(config.max_agent_steps):
                progress("正在理解指令" if step == 0 else "正在核对结果")
                blocks = await message(client, key, history, config)
                history.append({"role": "assistant", "content": blocks})
                calls = [b for b in blocks if b["type"] == "tool_use"]
                if not calls:
                    reply = "".join(b["text"] for b in blocks if b["type"] == "text").strip()
                    if not reply:
                        raise TaskError("没有得到明确的执行结果。")
                    if reply.endswith(("？", "?")):
                        response = await ask(reply, [])
                        history.append({"role": "user", "content": response})
                        desktop.goal += " " + response
                        continue
                    return reply
                results = []
                for n, block in enumerate(calls):
                    name, a = block["name"], block["input"]
                    if n or name not in ACTIONS:
                        result = "一次只能执行一个已声明的操作。请根据新结果继续。"
                    else:
                        progress(ACTIONS[name])
                        LOG.info("agent.step index=%d tool=%s", step, name)
                        try:
                            if name == "ask":
                                result = await ask(a["question"], [])
                                desktop.goal += " " + result
                            elif name == "network":
                                if not intent(text):
                                    result = "请询问具体网络需求，请用户另行下达连接命令。"
                                else:
                                    return await network_task(text, store, ask, progress)
                            else:
                                result = await desktop.execute(name, a)
                        except (KeyError, TypeError, ValueError) as exc:
                            LOG.warning("tool.arguments %s", type(exc).__name__)
                            result = "工具参数不完整，请重新检查参数和窗口快照。"
                    results.append(
                        {"type": "tool_result", "tool_use_id": block["id"], "content": result}
                    )
                history.append({"role": "user", "content": results})
                # 仅保留最近一个回合的截图，避免反复上传旧窗口。
                for row in history[:-1]:
                    if row["role"] == "user" and isinstance(row["content"], list):
                        for b in row["content"]:
                            if isinstance(b.get("content"), list):
                                b["content"] = [
                                    v for v in b["content"] if v["type"] != "image"
                                ] or [{"type": "text", "text": "旧截图已移除"}]
            raise TaskError("任务步骤较多，已暂停。请把目标拆成更短的指令。")
    finally:
        await desktop.driver.close()
