# 七彩虹 iGame / 自在星球可选适配器

这是 Kindle PC Monitor 的厂商专用扩展，不属于核心监控的必需组件，也不是通用 RGB 控制方案。

适用条件：

- Windows 已安装七彩虹 iGame Center / 自在星球。
- 安装目录为 `C:\Program Files\iGameCenter`。
- 需要在 Kindle 设置页切换“常量”和“沉浸”模式。

显式启用：

```powershell
.\Install.ps1 -EnableColorfulLighting
```

也可以双击本目录的 `Install-Adapter.cmd`。

安装器会在本机编译 `bridge.cs`，引用用户已有的 iGame Center 程序集，并注册两个参数固定的短生命周期计划任务。仓库不分发七彩虹 DLL、程序或配置文件。

未传入该参数时，安装器不会检测或调用 iGame Center；Kindle 设置页会显示“未启用厂商适配器”，灯光区域不可操作。

OpenRGB、SignalRGB、Armoury Crate 以及其他品牌灯控程序目前不受支持。如需增加其他提供方，应单独实现适配器，并保持核心 API 的 `available/provider` 能力协商和固定动作白名单。
