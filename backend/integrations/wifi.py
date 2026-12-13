"""Windows 原生 WLAN 接口。只用系统已有的配置文件，不采集密码。"""

import asyncio
import ctypes as c
import os
import re
import time
from contextlib import contextmanager
from ctypes.wintypes import DWORD, HANDLE, WCHAR
from dataclasses import dataclass

from ..config import LOG
from .windows import tether

api = c.WinDLL("wlanapi")
ptr = c.c_void_p
guid = c.c_ubyte * 16
name_type = WCHAR * 256


class Interface(c.Structure):
    _fields_ = [("id", guid), ("description", name_type), ("state", DWORD)]


class SSID(c.Structure):
    _fields_ = [("length", DWORD), ("data", c.c_ubyte * 32)]


class Available(c.Structure):
    _fields_ = [
        ("profile", name_type),
        ("ssid", SSID),
        ("bss", DWORD),
        ("count", DWORD),
        ("connectable", DWORD),
        ("reason", DWORD),
        ("phy_count", DWORD),
        ("phys", DWORD * 8),
        ("more", DWORD),
        ("signal", DWORD),
        ("secure", DWORD),
        ("auth", DWORD),
        ("cipher", DWORD),
        ("flags", DWORD),
        ("reserved", DWORD),
    ]


class Profile(c.Structure):
    _fields_ = [("name", name_type), ("flags", DWORD)]


class Connection(c.Structure):
    _fields_ = [
        ("mode", DWORD),
        ("profile", c.c_wchar_p),
        ("ssid", ptr),
        ("bssid", ptr),
        ("bss", DWORD),
        ("flags", DWORD),
    ]


def check(code):
    if code:
        raise c.WinError(code)


@contextmanager
def session():
    handle = HANDLE()
    version = DWORD()
    check(api.WlanOpenHandle(2, None, c.byref(version), c.byref(handle)))
    try:
        yield handle
    finally:
        api.WlanCloseHandle(handle, None)


def items(func, kind, *args):
    # WLAN 列表均以两个 DWORD 开头。先复制结构，再释放系统内存。
    data = ptr()
    check(func(*args, None, c.byref(data)))
    try:
        size = DWORD.from_address(data.value).value
        return [
            kind.from_buffer_copy(c.string_at(data.value + 8 + i * c.sizeof(kind), c.sizeof(kind)))
            for i in range(size)
        ]
    finally:
        api.WlanFreeMemory(data)


@dataclass(frozen=True)
class Network:
    name: str
    profile: str = ""
    interface: bytes = b""
    active: bool = False
    strength: int = 0
    visible: bool = True


def scan() -> list[Network]:
    found = {}
    with session() as handle:
        for card in items(api.WlanEnumInterfaces, Interface, handle):
            if card.state == 0:
                continue
            try:
                for n in items(api.WlanGetAvailableNetworkList, Available, handle, card.id, 0):
                    title = (
                        bytes(n.ssid.data[: n.ssid.length]).decode("utf-8", "replace") or n.profile
                    )
                    if not title:
                        continue
                    entry = Network(
                        title, n.profile, bytes(card.id), bool(n.flags & 1), int(n.signal)
                    )
                    if (
                        title not in found
                        or entry.active
                        or (entry.profile and not found[title].profile)
                    ):
                        found[title] = entry
            except OSError as e:
                if e.winerror != 5:
                    raise
                # Windows 11 可能限制位置权限。仅提供系统保存的配置，不推断其当前可用。
                for p in items(api.WlanGetProfileList, Profile, handle, card.id):
                    found.setdefault(p.name, Network(p.name, p.name, bytes(card.id), visible=False))
    return sorted(found.values(), key=lambda n: (not bool(n.profile), -n.strength))


def connect(network: Network) -> bool:
    if network.active:
        return True
    if not network.profile:
        return False
    adapter = guid.from_buffer_copy(network.interface)
    with session() as handle:
        config = Connection(0, network.profile, None, None, 3, 0)
        check(api.WlanConnect(handle, adapter, c.byref(config), None))
        for _ in range(20):
            time.sleep(0.6)
            state = ptr()
            size = DWORD()
            result = api.WlanQueryInterface(
                handle, adapter, 7, None, c.byref(size), c.byref(state), None
            )
            if result == 0:
                try:
                    # WLAN_CONNECTION_ATTRIBUTES 的第 3 个字段为当前配置名。
                    if (
                        DWORD.from_address(state.value).value == 1
                        and name_type.from_address(state.value + 8).value == network.profile
                    ):
                        return True
                finally:
                    api.WlanFreeMemory(state)
    return False


LOCAL = "本机移动热点"
KEYWORD = r"(?:热[点典]|wi[\s-]*fi|无线网(?:络)?)"


def intent(text: str) -> bool:
    return bool(
        re.search(KEYWORD, text, re.I)
        and re.search(
            r"连接|连上|切换|连一下|打开|开启|关掉|关闭|接入|换到|连个|帮我连|^连|^热点|^wi.?fi",
            text,
            re.I,
        )
        and not re.search("发给|发消息|告诉|微信|搜索|问一下|怎么|如何|为什么|不要|别连", text)
    )


def normalize(text):
    return re.sub(r"[\s\-_.，。！？、!？?「」“”]", "", text).casefold()


def resolve(text: str, choices: list[str]) -> str | None:
    direct = [s for s in choices if s == text]
    if direct:
        return direct[0]
    norm = normalize(text)
    order = re.fullmatch(r"(?:打开|选|连接|我要|就选)?第?([一二三四五六七八九1-9])(?:个|项)?", norm)
    if order:
        val = order[1]
        idx = int(val) - 1 if val.isdigit() else "一二三四五六七八九".index(val)
        if idx < len(choices):
            return choices[idx]
    target = re.sub(
        r"^(?:(?:请|帮我|给我|我要|我想|选|就|打开|切换到|切换|连接|连上|连|一下|接入|开启|一个|那个|名为|叫|的))+",
        "",
        norm,
    )
    if (
        re.fullmatch("(?:本机|本机的|电脑|电脑的|这台电脑的|移动)(?:移动)?热点|本机", target)
        and LOCAL in choices
    ):
        return LOCAL
    variants = {target, re.sub("^" + KEYWORD, "", target), re.sub(KEYWORD + "$", "", target)}
    matches = [s for s in choices if normalize(s) in variants and normalize(s)]
    if len(matches) == 1:
        return matches[0]
    return None


async def network_task(text, store, ask, progress):
    # “打开热点”可能是共享本机网络，也可能是接入附近的热点。明确指令优先。
    if re.search("关闭|关掉", text):
        if not re.search("热点", text):
            return "我只能关闭本机移动热点，未更改无线网络。"
        return await share(False)
    if re.search(r"(?:本机|电脑|移动|共享|这台机器)(?:的)?(?:移动)?热点", text):
        result = await share(True)
        if result.startswith("已"):
            store.put("hotspot", LOCAL)
        return result
    generic = bool(
        re.fullmatch(
            r"(?:请|小鹏|帮我|给我|我要|我想|打开|连接|开启|连上|连|一下|个|切换到|接入|把|的|默认|常用)*"
            + KEYWORD
            + r"(?:吧|打开|一下|。|！)*",
            normalize(text),
        )
    )
    hotspot = "热点" in text or "热典" in text
    preference = "hotspot" if hotspot else "wifi"
    saved = store.get(preference)
    if generic and saved == LOCAL and hotspot:
        return await share(True)
    progress("正在查看可用网络")
    try:
        networks = await asyncio.to_thread(scan)
    except OSError:
        networks = []
        LOG.warning("wifi.scan_failed")
    names = [n.name for n in networks]
    if hotspot:
        names.append(LOCAL)
    if not names:
        os.startfile("ms-settings:network-wifi")
        return "没有读到可用网络，已打开 Wi-Fi 设置。请检查无线网卡和 Windows 位置权限。"
    selected = resolve(text, names) if not generic else None
    if generic and any(n.name == saved and n.visible and n.profile for n in networks):
        selected = saved
    while not selected:
        shown = names[:5]
        if hotspot and LOCAL not in shown:
            shown = shown[:4] + [LOCAL]
        options = shown + [s for s in names if s not in shown]
        question = "你想打开哪个热点？" if hotspot else "想连接哪个 Wi-Fi？"
        if not generic:
            question = "没找到明确匹配的网络。" + question
        if networks and not any(n.visible for n in networks):
            question += "目前只能查看已保存的网络。"
        answer = await ask(question + "、".join(shown) + "。也可以说第几个。", options)
        selected = resolve(answer, options)
        generic = False
    if selected == LOCAL:
        result = await share(True)
        if result.startswith("已"):
            store.put(preference, LOCAL)
        return result
    entry = next(n for n in networks if n.name == selected)
    if not entry.profile:
        os.startfile("ms-availablenetworks:")
        return f"首次连接「{selected}」请在 Windows 网络面板完成验证。密码不用告诉我。"
    progress("正在连接并核对网络")
    try:
        ok = await asyncio.to_thread(connect, entry)
    except OSError:
        ok = False
    LOG.info("wifi.result verified=%s", ok)
    if ok:
        store.put(preference, entry.name)
        return f"已连接「{selected}」，下次我会优先选它。"
    return "未能确认连接成功，之前的偏好已保留。请检查网络和 Windows 位置权限。"


async def share(start):
    try:
        ok = await asyncio.to_thread(tether, start)
    except Exception as exc:
        LOG.warning("hotspot.failed %s", type(exc).__name__)
        ok = False
    if ok:
        return "已打开本机移动热点。" if start else "已关闭本机移动热点。"
    os.startfile("ms-settings:network-mobilehotspot")
    return "系统未能完成操作，已为你打开移动热点设置，请检查当前的网络共享条件。"
