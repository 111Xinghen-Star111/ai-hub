# AI Hub

AI Hub 是 Windows 本地知识库与能力工作台。安装后从空白资料库开始，你可以导入自己的文档、代码和网页，也可以查看本机 Agent 的 Skill 和 Codex 的 MCP 配置。知识库、Agent 配置和备份各有自己的存储范围。

**[下载 Windows x64 安装包](https://github.com/111Xinghen-Star111/ai-hub/releases/latest)**。发布页同时提供 MIT 源码 ZIP 和 SHA-256 校验清单。

## 安装与首次使用

1. 在 Windows 10 或 11 x64 上下载并运行 `AIHub-0.1.3-Windows-x64-Setup.exe`。默认程序目录是 `%LOCALAPPDATA%\Programs\AI Hub`，安装时也可选择其他目录。
2. 在安装目录打开 `AIHubDesk.exe`。首次运行可以选择数据目录，默认是 `%LOCALAPPDATA%\AIHub\Data`。打开桌面工作台需要 Microsoft Edge WebView2 Runtime。[下载 WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)
3. 在概览打开「导入资源」，或者进入「知识库 → 导入资源」。可以导入文件、文件夹、ZIP 或手动录入。导入后按关键词搜索，点开条目查看正文。HTML 可在隔离窗中预览。
4. 在「Skills」查看本机扫描到的 Skill。在「MCP → 客户端管理」切换到「当前用户 Codex」，可以发现这个配置环境的 MCP。还可以登记自己的配置或项目目录。日常 Codex 配置初始以只读方式发现，受管写入需要单独授权。

基础导入、浏览和关键词检索可离线使用。Codex、本地模型和浏览器自动化用于对应的可选能力。

下载后可在 PowerShell 中运行 `Get-FileHash .\AIHub-0.1.3-Windows-x64-Setup.exe -Algorithm SHA256`，与发布页的 `SHA256SUMS.txt` 核对。

## 从源码构建 Windows 安装包

克隆本仓库或解压发布页中的源码 ZIP，在包含 `launcher.py` 的目录中打开 PowerShell。需要 Python 3.11 x64、PowerShell 和可解包 7z 的 Windows `tar.exe` 或 7-Zip。引导脚本会安装锁定的 Python 依赖，下载并核验 NSIS。构建和测试文件写入项目的 `.venv`、`.work`、`dist` 和 `artifacts`。

```powershell
.\scripts\bootstrap.ps1 -WithInstaller
$testDir = Join-Path '.work' ('p' + [guid]::NewGuid().ToString('N').Substring(0, 6))
& '.\.venv\Scripts\python.exe' -B -m pytest -q --basetemp $testDir
& '.\.venv\Scripts\python.exe' -B scripts\build_windows.py
```

安装包和 SHA-256 清单位于 `artifacts`。如果已安装 NSIS，可以给构建脚本指定 `--nsis` 和 `makensis.exe` 的路径。源码和安装包来自同一目录时，运行下面的命令可生成两者的校验清单。

```powershell
& '.\.venv\Scripts\python.exe' -B scripts\release_sources.py
```

可在 Windows 上用 `scripts/public_acceptance.py --setup <安装包路径>` 检查安装后的空库、导入、只读发现和卸载保留。脚本使用 `.work` 下的临时安装和配置目录，并写入验收回执。

可用独立目录启动源码版进行开发。

```powershell
& '.\.venv\Scripts\python.exe' -B launcher.py gui --data (Join-Path (Get-Location) '.work\dev-data')
```

## 制作自己的版本

- 在 `aihub/__init__.py` 修改 `PRODUCT_NAME` 和 `__version__`。名称会用于桌面窗口、命令行版本和安装器。要调整工作台内的品牌文案，请编辑 `showcase/AIHub.html`。
- 用一个 Windows `.ico` 替换 `packaging/AIHub.ico`。替换后按前面的命令重新构建。
- 工作台页面在 `showcase/AIHub.html`，交互脚本在 `aihub/web/`。设置默认值在 `aihub/core.py`，通用场景在 `aihub/presets.py`，客户端适配器入口在 `aihub/adapters.py`。
- 测试自定义构建时，使用单独的 `--data` 目录。要改变该版本的默认数据目录，请调整 `aihub/desktop.py` 的 `app_directory()`。

## 许可证

AI Hub 自有源码、界面和图标使用 [MIT 许可证](LICENSE)。安装包的 `licenses` 目录内附依赖声明和相应许可证。导入的资料保留其来源与许可信息，由资料各自的权利人决定再分发条件。
