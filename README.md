# SP AI View Tools

面向 Windows 版 Adobe Substance 3D Painter 11 的中文扩展。在 Painter 内选择相机、添加参考图，调用外部绘图接口，预览后将结果作为独立填充图层投回模型。

基于 [AI View To Paint 1.13](https://github.com/tianyuxingfan/SP_plugin_NanoBanana/tree/d2d88e755d1e478187cc5cb2b0dd335b6c7462c6) 的界面和图层流程。**当前为实验版本。** 已完成 Python 与离线 Qt 测试，尚未在真实付费接口或 Painter 宿主中完成全流程验收。建议先用测试模型。

## 安装

1. 关闭 Painter，安装 Python 3.11 或更高版本，确保终端能够执行 `python`。
2. 下载 [源码 ZIP](https://github.com/tangdogdaihuman/sp-ai-view-tools/archive/refs/heads/main.zip)，解压后打开 `Install.cmd`。脚本将安装在当前用户文档目录的 `Adobe\Adobe Substance 3D Painter\python\plugins\sp_ai_view_tools`。
3. 启动 Painter，在 Python 菜单里勾选 `sp_ai_view_tools`。不要同时启用上游插件，以免混淆面板。
4. 更新前关闭 Painter，把原来的 `sp_ai_view_tools` 整个移出 plugins，再运行安装器。卸载时也只需移出该文件夹。安装器拒绝覆盖现有文件夹。

使用自定义目录时，可从项目根执行以下命令。离线安装时额外传入 `--source` 和已下载的上游固定版本目录。

```powershell
python install.py --plugins "D:\PainterAI\plugins"
```

如选择独立目录，可通过 Adobe 的 [SUBSTANCE_PAINTER_PLUGINS_PATH](https://experienceleague.adobe.com/en/docs/substance-3d-dev/painter-python/api/writing-plugins/substance-painter-plugins) 指向其父目录，例如 `D:\PainterAI`。避免在标准目录和独立目录重复安装。

## 画一张贴图

1. 打开有 UV 的模型，选中目标 Texture Set。建议使用正交视图，保持视口无遮挡，隐藏辅助线和投射框。
2. 打开 **API 设置**，选协议，填写对应服务的 API Key。地址须包含版本路径，模型下拉框可直接输入自定义 ID。不同服务的密钥不可通用。
3. 选择单视角模式，点击截图，先检查预览。若自动采集失败，在截图按钮上点右键导入与当前镜头构图、比例相同的完整视口图片。保留原相机位置。
4. 根据需要添加参考图。示例提示词为“保留第一张图的轮廓和接缝位置，参考第二张图的刺绣配色，输出无光照的固有色”。点击生成，检查预览后选择结果并点击应用。双击缩略图用于恢复相机。
5. 切换 Texture Set 或工程前请先完成应用。平面投射不等同于按深度逐像素回投，透视、侧面和遮挡处需手动检查。若补偿方向不符合模型坐标，可在设置中关闭正交平移补偿。

| 协议 | 默认地址 | 适用模型或说明 |
|---|---|---|
| APIMart | https://api.apimart.ai/v1 | GPT Image 2、Nano Banana Pro。异步查询，单次生成请求不自动重提 |
| OpenAI | https://api.openai.com/v1 | Images edits / generations，固定 1024 × 1024 |
| Gemini | https://generativelanguage.googleapis.com/v1beta | generateContent，按模型能力提供分辨率 |
| GRSAI | https://grsaiapi.com | 保留上游图像客户端和质量选项 |

自定义中转站需要和所选协议的路径、参数、认证和结果格式一致。新增客户端默认按正方形画布工作。包含截图在内，最多 14 张输入，实际数量和大小还受服务端约束。多视角模式会按视角提交多个请求，可能分别计费。停止本地等待无法撤回已经提交的任务。

## 数据与兼容性

- 图像密钥在面板会话内使用。切换服务可复用本次会话中已填写的设置。关闭插件后需要重新输入。偏好文件仅保留上次协议、地址、模型、图片目录、尺寸和补偿选项。不要把密钥放入 URL 或模型名。
- 截图失败时不会改抓整个窗口。屏幕区域采集仍可能包含遮挡视口的其他内容，发送之前务必检查。图片、提示词、参考图路径与相机信息可能留在本地图库中。仅向可信服务提交有权上传的素材。
- 沿用上游单视角、多视角、UV、参考图与图库。精简了设置界面，隐藏原有云端提示词改写，避免把绘图密钥交给其他模型。保留手动提示词。没有加入多视角自动无缝融合。
- 通过队列把工作线程日志交给 Qt 主线程，停止计时器、取消待处理任务并避免重复删除控件。不能据此确认宿主退出时的所有异常已消除。

## 上游与验证

本仓库只发布扩展、校验清单和安装器。安装器下载固定提交的 Python 文件，校验逐文件 SHA-256，转换为私有包的相对导入，再组装到本地。上游代码归原作者所有，本仓库没有为上游授予再分发许可。

```powershell
python -m unittest discover -s tests -t . -v
python tests/check_ui.py "D:\software\Adobe Substance 3D Painter" "D:\staging\plugins"
```

第二条需使用已组装的**测试目录**和与 Painter SDK 匹配的 Python 3.11。它用独立进程运行离屏 Qt、模拟宿主和 HTTP 响应，不启动 Painter。测试不会验证 GPU 截图、生产图层或服务商账号。
