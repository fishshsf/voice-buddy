"""固定的 Windows 系统操作。用户文本从标准输入传入，不拼进命令。"""

import ctypes
import os
import subprocess
from pathlib import Path

POWERSHELL = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
BASE = """
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
"""
WINRT = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
function Wait-WinRT($op, $type) {
    $asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $job=$asTask.MakeGenericMethod($type).Invoke($null,@($op))
    if(-not $job.Wait(15000)) {throw 'timeout'}
    $job.Result
}
"""


def lock_workstation() -> bool:
    """请求锁定当前会话。Windows 异步锁屏，返回值只表示请求是否已发起。"""
    return bool(ctypes.windll.user32.LockWorkStation())


def run(script, data="", timeout=25):
    result = subprocess.run(
        [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", BASE + script],
        input=data.encode("utf8"),
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=timeout,
        check=True,
    )
    return result.stdout


def synthesize(text):
    # 仅返回内存中的 WAV，避免把朗读内容留在磁盘或进程命令行里。
    return run(
        "$phrase=[Console]::In.ReadToEnd()\n"
        + WINRT
        + """
$s=[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]::new()
$voice=[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq 'zh-CN' -and $_.Gender.ToString() -eq 'Female' } | Select-Object -First 1
if($voice){$s.Voice=$voice}
$type=[Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$r=Wait-WinRT ($s.SynthesizeTextToStreamAsync($phrase)) $type
[IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($r).CopyTo([Console]::OpenStandardOutput())
$s.Dispose()
""",
        text,
    )


def tether(start):
    # 仅用 Windows 现有共享配置，不读取热点密码。
    operation = "StartTetheringAsync" if start else "StopTetheringAsync"
    expected = "On" if start else "Off"
    return (
        run(
            WINRT
            + """
$p=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if(-not $p){throw 'no network'}
$m=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($p)
$t=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
"""
            + f"""
if ($m.TetheringOperationalState.ToString() -ne '{expected}') {{
    $result=Wait-WinRT ($m.{operation}()) $t
    if ($result.Status.ToString() -ne 'Success') {{throw 'failed'}}
}}
$m.TetheringOperationalState.ToString()
"""
        )
        .decode()
        .strip()
        == expected
    )
