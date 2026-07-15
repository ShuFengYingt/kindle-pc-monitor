# Kindle PC Monitor

把闲置 Kindle 变成低功耗、横屏、可触控的电脑性能监控屏。核心监控链路不依赖显卡、主板或灯光外设厂商的软件。

![Kindle PC Monitor overview](docs/overview.png)

Windows 端只采集并提供约 750 B 的 JSON；布局、曲线、文字和 PNG 编码全部在 Kindle 本地完成。电脑关机或网络断开后，Kindle 自动切换为离线时钟，电脑恢复后自动回到监控页面。

> 本项目不会越狱 Kindle，也不包含任何越狱包、固件、KUAL/MRPI、AIDA64 或外设厂商文件。请自行确认设备、软件许可和操作风险。

## 功能

- CPU：温度、封装功耗、利用率、频率和 60 秒曲线。
- GPU：温度、功耗、利用率、核心频率、显存占用和 60 秒曲线。
- 内存：占用率、已用容量和总容量。
- 磁盘：第一块磁盘的实时读取/写入速度。
- 网络：上下行速率、网关延迟和 60 秒曲线。
- Kindle 触控：CPU/GPU/网络详情、刷新频率、全刷周期、亮度和退出。
- 离线模式：电脑不可用时显示本地时钟，在线后自动恢复。
- 可选扩展：厂商灯光适配器默认关闭；仓库目前仅附带七彩虹 iGame Center / 自在星球适配器。
- 静默自启：AIDA64 在非交互 S4U 会话运行，不弹窗口或终端。

## 前置条件

- Windows 10/11 x64。
- 已安装并持有有效许可的 AIDA64；已在“外部应用程序”中允许注册表输出也可以，安装器会重新配置所需项目。
- 已越狱并安装 KUAL 的 Kindle。实机测试环境为 Kindle Paperwhite 2、固件 `5.12.2.2`。
- 电脑与 Kindle 位于同一个可信局域网。

安装器会自动创建 Python 虚拟环境；如果系统没有 Python 3.11+，且存在 `winget`，会自动安装 Python 3.13。

## 一键部署

1. 下载并解压本仓库，连接 Kindle USB。
2. 双击 `Install.cmd`，批准一次 UAC。
3. 打开 KUAL，选择 `PC Monitor -> Start Landscape Left` 或 `Start Landscape Right`。

也可以在 PowerShell 中运行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\Install.ps1
```

默认安装只部署性能监控，不检测、不安装也不调用任何厂商灯光软件。若电脑已安装七彩虹 iGame Center / 自在星球，并且确实需要从 Kindle 切换其“常量/沉浸”模式，可显式启用附带适配器：

```powershell
.\Install.ps1 -EnableColorfulLighting
```

该适配器仅支持默认目录 `C:\Program Files\iGameCenter` 下的七彩虹软件，不兼容 OpenRGB、SignalRGB、华硕 Armoury Crate 或其他品牌灯控程序。其他用户无需启用。

若自动定位不到 AIDA64：

```powershell
.\Install.ps1 -Aida64Path 'D:\Tools\AIDA64\aida64.exe'
```

Kindle 没有在安装时连接也不影响电脑端部署。之后连接 USB，再执行：

```powershell
.\Install.ps1 -KindleOnly
```

安装器会完成以下操作：

1. 创建 `.venv` 并安装 `Pillow`、`psutil`。
2. 备份并优化 AIDA64 INI，只输出页面使用的 18 项传感器。
3. 删除/禁用 AIDA 自带的重复开机任务，注册 `KindleMonitor-AIDA64` S4U 静默任务。
4. 注册 `KindleMonitor-Server` 和仅限本地子网的防火墙规则；只有显式启用适配器时才创建厂商灯光任务。
5. 检测电脑局域网 IPv4，写入 Kindle 的 `server_url.txt`。
6. 只同步发布清单中的 KUAL 扩展、ARM 客户端、模板和字体，不覆盖 Kindle 已有的显示设置。

卸载电脑端任务与防火墙：

```powershell
.\Uninstall.ps1
```

需要同时恢复安装前的 AIDA64 INI：

```powershell
.\Uninstall.ps1 -RestoreAidaConfig
```

## 需求分析

| 需求 | 约束 | 设计决策 |
| --- | --- | --- |
| 游戏中有一定即时性 | Kindle 墨水屏不适合高帧率 | 局刷默认 2 秒；按周期起点调度，把抓取/绘制耗时计入 2 秒 |
| 不影响 CPU 单核性能 | PNG 生成和传输会产生周期峰值 | PC 只发送 JSON；Kindle ARMv7 本地合成与编码 |
| 长时间稳定运行 | Wi-Fi、电脑关机、AIDA 卡死均可能发生 | PC 端 AIDA 看门狗；Kindle supervisor；离线时钟与自动恢复 |
| 不出现残影 | 高频全刷会闪烁 | 局部刷新 + 可配置 2.5/5/10 分钟全刷 |
| 可直接触控设置 | Kindle 原主页会抢占触摸事件 | 原生进程独占触摸设备，坐标按横屏方向转换 |
| 开机完全静默 | AIDA GUI 会短暂弹窗 | S4U Session 0 任务与桌面 Session 隔离 |
| 厂商功能不能污染通用部署 | 不同品牌灯控 API 完全不同 | 核心默认禁用灯光；厂商能力放进显式启用的独立适配器 |
| 可公开分发 | 厂商 DLL、AIDA、微软雅黑均不可再分发 | 厂商组件不入库、现场引用；使用 OFL 的 Noto 字体子集 |

## 技术路线

```mermaid
flowchart LR
    A["AIDA64 硬件传感器"] -->|"注册表 / 2 s"| B["Python 采样器"]
    W["psutil / Windows 计数器"] --> B
    B -->|"HTTP JSON ~750 B"| K["Kindle ARMv7 原生客户端"]
    K --> R["本地模板 + 字体 + 曲线合成"]
    R --> E["eips 局刷 / 定时全刷"]
    T["触摸设备"] --> K
    K -.->|"可选模式请求"| B
    B -.->|"仅显式启用时"| P["可选厂商适配器"]
    P -.-> L["七彩虹 iGame / 自在星球"]
    X["PC 离线"] --> C["Kindle 本地时钟"]
    C -->|"轮询恢复"| K
```

### Windows 端

- `monitor_server_native.py` 提供 `/api/v1/state` 和 `/health`。
- `monitor_server.py` 负责 AIDA 注册表、psutil、网卡/磁盘计数和 AIDA 心跳看门狗。
- 服务使用 `ThreadingHTTPServer`，请求不会触发 PNG 渲染。
- AIDA 外部输出周期为 2 秒；内部关键传感器仍维持 1 秒采样，避免页面出现 4–6 秒陈旧值。
- AIDA 以 `BelowNormal` 优先级和 S4U Session 0 运行，不与游戏前台线程争抢优先级，也无法在用户桌面弹窗。

### Kindle 端

- Go 静态编译为 Linux ARMv7，目标为 Paperwhite 2。
- 五张灰度 PNG 保存静态框架；动态数字、状态、曲线由 `golang.org/x/image/font` 本地绘制。
- 网络、渲染、PNG 编码与 `eips` 时间都计入刷新周期；设置 2 秒即接近真实的 2 秒起点间隔。
- supervisor 在原生进程异常退出时 2 秒后重启；主动退出会写停止标记并返回 Kindle 首页。
- 连续三次无法连接电脑后进入本地时钟，每分钟更新；后台继续探测 API，恢复后立即全刷监控页。

### 可选厂商适配器

- 核心安装不需要任何灯光软件，API 会返回 `lighting.available=false`，Kindle 设置页显示“未启用厂商适配器”且不会响应灯光按钮。
- 当前仓库只附带 `integrations/colorful-igame/`，它明确限定七彩虹 iGame Center / 自在星球，不代表通用 RGB 控制能力。
- 使用 `-EnableColorfulLighting` 后，安装器才会用系统 .NET Framework C# 编译器引用用户现有的 iGame Center 程序集。
- 高权限厂商调用封装为两个固定、短生命周期计划任务；HTTP 服务不能传入任意命令。未来可按相同边界添加其他厂商适配器。

## 实现思路

传统方案是在电脑上每两秒生成整张 1024×758 PNG，再传给 Kindle。它简单，但把字体排版、曲线绘制、PNG 压缩和 40–70 KB 网络传输全部压在游戏电脑上。

本项目把页面拆成“静态模板 + 动态数据”：

1. 构建阶段使用 OFL 字体生成像素稳定的静态模板，并对子集字体只保留运行时可能出现的字符。
2. Windows 每秒采样轻量系统计数器，AIDA 每两秒发布温度/功耗等低层传感器。
3. Kindle 每个刷新周期只获取 JSON，更新 60 秒环形历史并在本地绘制动态区域。
4. 全刷采用真实时间间隔，局刷采用用户选择的 2/3/5 秒周期。
5. PC 不可用时不依赖网络图片，Kindle 自己生成时钟，因此电脑关机不会留下错误页。

## 性能审查

以下数据来自 16 逻辑处理器 Windows 测试机，采用 500 ms 采样、20 秒窗口；不同硬件与驱动会有差异。

| 组件/指标 | 优化前 | 当前实现 | 变化 |
| --- | ---: | ---: | ---: |
| AIDA64 整机平均 CPU | 0.294% | 0.091% | -69% |
| AIDA64 500 ms CPU 峰值 | 1.163% | 0.569% | -51% |
| AIDA64 私有内存 | 302 MB | 约 288 MB | -5% |
| Python 服务整机平均 CPU | 约 0.05% | 约 0.03% | -40% |
| Python 服务私有内存 | 28.8 MB | 20.6 MB | -28% |
| 单次网络负载 | 40–70 KB PNG | 约 0.75 KB JSON | 约 -99% |

审查结论：

- 游戏电脑的主要常驻开销仍来自 AIDA64 驱动/传感器引擎，而不是 HTTP 服务。
- 页面渲染迁移到 Kindle 后，电脑侧不再出现周期性的 Pillow 绘图和 PNG 压缩峰值。
- `BelowNormal` 只改变调度优先级，不会伪造更低的 CPU 统计；它的目的在于保护前台游戏线程。
- 2 秒 AIDA 发布 + 2 秒 Kindle 请求存在相位差，最坏情况下显示值可能接近 4 秒旧，这是低开销与即时性的明确折中。
- AIDA64 约 288 MB 私有内存是进一步自研采集器最可能节省的部分；若改用 LibreHardwareMonitor/自有内核驱动，可以降低内存，但会显著增加 Ryzen/GPU 传感器兼容维护成本。

## 网络与安全

- API 无身份验证，只应运行在可信局域网。
- 安装器创建的防火墙规则限制为 `LocalSubnet`，不会主动建立公网服务。
- 不要在路由器上映射端口 `8765`。
- `/api/v1/state` 仅返回硬件指标和局域网地址。默认不接受灯光操作；显式启用七彩虹适配器后也只能选择 `constant`/`immersive` 两个固定任务。
- 任务名称和安装路径写入本机 `config.local.json`，该文件已被 `.gitignore` 排除。

## 开发与构建

Python 检查：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m py_compile monitor_server.py monitor_server_fontfix.py monitor_server_lighting.py monitor_server_lighting_tasks.py monitor_server_native.py monitor_server_refresh10.py
```

Go 测试与 ARMv7 构建：

```powershell
cd native-monitor
go test ./...
$env:GOOS='linux'; $env:GOARCH='arm'; $env:GOARM='7'; $env:CGO_ENABLED='0'
go build -trimpath -ldflags='-s -w' -o ..\kindle-extension\pcmonitor\bin\pcmonitor-native .
```

离线时钟：

```powershell
cd clock-render
$env:GOOS='linux'; $env:GOARCH='arm'; $env:GOARM='7'; $env:CGO_ENABLED='0'
go build -trimpath -ldflags='-s -w' -o ..\kindle-extension\pcmonitor\bin\clock-render .
```

重新生成模板/字体需要从 Noto 官方仓库取得 `NotoSansCJKsc-Regular.otf` 和 `NotoSansCJKsc-Bold.otf`，放入 `.cache-fonts/`，然后执行：

```powershell
.\.venv\Scripts\python.exe build_native_assets.py
```

## 项目结构

```text
Install.ps1 / Install.cmd       一键安装入口
monitor_server_native.py        JSON API
monitor_server*.py              采样、兼容渲染与可选扩展接口
native-monitor/                 Kindle 原生渲染器源码与测试
clock-render/                   PC 离线时钟源码
kindle-extension/pcmonitor/     可直接同步的 KUAL 扩展
integrations/colorful-igame/    可选七彩虹 iGame / 自在星球适配器
```

## 许可证

项目代码采用 [MIT License](LICENSE)。Noto 字体子集继续适用 [SIL Open Font License 1.1](kindle-extension/pcmonitor/assets/fonts/OFL.txt)。第三方说明见 [NOTICE.md](NOTICE.md)。
