小鹏桌面助手使用 Electron、React、Lucide、FastAPI、PyInstaller、Cua Driver（TryCua，MIT）、NumPy、python-sounddevice / PortAudio、sherpa-onnx、ONNX Runtime 等开源组件。生产依赖的许可文件随资源目录提供。

语音活动检测来自 Silero VAD（MIT）。中英识别模型采用 sherpa-onnx 发布的 Paraformer 中文小模型，模型原始权利及许可归其权利人所有。此构建用于本机个人使用，再分发前请复核模型授权。

https://github.com/trycua/cua/tree/main/libs/cua-driver
https://github.com/snakers4/silero-vad
https://github.com/k2-fsa/sherpa-onnx
https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09

中文女声使用 hexgrad 的 Kokoro-82M-v1.1-zh 及 sherpa-onnx 发布的量化版本，采用 Apache License 2.0。随包提供的模型目录保留 LICENSE，选取了中英文词典和中文数字、日期及电话读法规则。

https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh
https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models
