<div align="center">

# 老头乐 E5 · OpenWrt

**把 E5 变成随身 5G 路由器 · 内置存储安装 · Rust daed · 节点小宝 · GitHub Actions 构建**

[![Build](https://img.shields.io/github/actions/workflow/status/Quan-0505/e5-linux/e5-rust-daed-release.yml?branch=main&label=Build&style=flat-square)](https://github.com/Quan-0505/e5-linux/actions/workflows/e5-rust-daed-release.yml)
[![Release](https://img.shields.io/github/v/release/Quan-0505/e5-linux?style=flat-square&label=Release)](https://github.com/Quan-0505/e5-linux/releases/latest)
[![OpenWrt](https://img.shields.io/badge/OpenWrt-25.12.6-00b5e2?style=flat-square)](https://openwrt.org/)
[![Kernel](https://img.shields.io/badge/Linux-6.18_LTS-orange?style=flat-square)](https://github.com/sprd-linux-devs/linux/tree/e5-6.18)
[![Rust daed](https://img.shields.io/badge/Rust_daed-3.3.0-805ad5?style=flat-square)](https://github.com/Quan-0505/rust-daed)
[![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

**面向老头乐 E5（Unisoc UMS9621 / ARM64）的 OpenWrt 定制构建**

[📦 固件下载](#download) · [✨ 功能介绍](#features) · [🚀 安装与升级](#install) · [🔧 自行编译](#build) · [❤️ 开源致谢](#credits)

</div>

---

在 E5 原生 Linux 适配的基础上，整合 **OpenWrt、daed 管理控制台和节点小宝**，保留蜂窝上网、Wi-Fi 热点、USB 网络、信息屏以及短信等设备功能。

系统安装到内置 eMMC 的独立 `e5root` 分区，与 Android 双系统共存；也可安装到 TF 卡。日常升级走「更新 OpenWrt」入口，保留设置、daed 数据库与节点小宝绑定状态。

<a id="features"></a>
## ✨ 功能介绍

| 功能 | 说明 |
| --- | --- |
| **OpenWrt 系统** | OpenWrt 25.12.6，安装到独立 `e5root` 分区或 TF 卡，与 Android 共存 |
| **LuCI 管理后台** | 全新安装默认使用 [Vantage](https://github.com/anothaDev/luci-theme-vantage)，预装仪表盘及简体中文包；保配置升级保留已选主题 |
| **E5 原生内核** | Linux 6.18 LTS，保留 E5 充电、触屏、背光、音频和蜂窝硬件适配 |
| **daed 管理界面** | Rust daed 3.3.0，LuCI 状态菜单直达无侧栏内嵌控制台，提供总览、日志、配置、DNS、路由、群组、节点与订阅管理 |
| **eBPF 数据面** | 构建时核对 BTF、BPF、veth、TC/clsact 等能力及匹配的内核模块 |
| **节点小宝** | 预装官方 ARM64 客户端，提供 LuCI 服务入口，使用者自行登录绑定 |
| **蜂窝与热点** | ModemManager Unisoc 适配，提供 SIM/APN、蜂窝数据、Wi-Fi 热点和 USB 网络管理 |
| **eSIM 与设备管理** | 同步上游 eUICC 管理、短信过滤、流量 CSV 与 USB/OTG 改进；具体功能取决于设备硬件与组件 |
| **屏幕与短信** | 信息屏提供 DAED 开关、状态、重载和订阅更新；手机扫码配对登录，密码不落盘，令牌按 DAED 30 天有效期保存；设置里可给物理键盘 `0–9` 分配快捷目标 |
| **升级保留设置** | 保留 daed 数据库、CA 与节点小宝绑定状态；首次启动以非破坏性副本迁移旧 Go 版本的账号与配置 |
| **公开构建** | GitHub Actions 构建，Release 提供固件安装包及系统切换模块 |

本次源码同步包含 SIPA 接收缓冲资源管理、Wi-Fi 恢复、数据卡状态接管及符合条件时的 WAN 恢复，并改进 OTA 启动请求和内置屏幕应用保留。构建和安装包校验结果以对应 Release 为准；CI 通过不代表本版本已经完成移动网络、充电或长期运行实机验收。

daed 的 DNS、直连/代理策略和节点小宝的转发/回程路由需要按自己的网络配置。软件预装不代表已配置订阅或已获得第三方服务权限。

<a id="download"></a>
## 📦 固件下载

普通 E5 使用 `standard` 版本；E5-WPS 使用独立 `wps` 构建，不含节点小宝，仅供已有内置 `e5root` 的对应设备保配置更新，两种变体不可交叉使用。

前往 **[Releases](https://github.com/Quan-0505/e5-linux/releases)** 下载完整安装包，解压后先看包内 **`START-HERE.md`**；各资产的 SHA-256 可在 Release 资产信息中核对。

| 文件 | 用途 |
| --- | --- |
| `e5-openwrt-flash-*.zip` | 完整安装包，包含安装器、系统镜像、工具及详细指南 |
| `e5-openwrt-flash-*.tar.gz` | 电脑解压用完整安装包；不能作为 Magisk 模块安装 |
| `e5-linux-switch-*.zip` | 已 Root Android 上切回已安装 Linux 的 Magisk 模块，不是完整固件 |

固件不包含个人订阅、节点、DAED 账号、JWT、数据库、SSH 私钥或节点小宝组网身份。Wi-Fi、基带等设备运行文件由安装器从接收设备自身提取，不使用他人的 NV、校准或整机备份。

<a id="install"></a>
## 🚀 安装与升级

### 首次安装

1. 核对设备确为老头乐 E5，准备可恢复的原机备份、稳定供电及可靠数据线。
2. Android 侧准备好包内指南要求的 Root、ADB 和启动条件；Shell 超级用户请求需要在本机允许。
3. 解压完整安装包；Windows 运行 `launchers/start-installer.cmd`（需 Python 3.8+），Linux/macOS 运行 `launchers/start-installer.sh` 或 `python3 OpenWrt-Installer.py`。
4. 按安装器选择存储位置、容量与热点设置，以该包的 `START-HERE.md` 为操作依据。

| 方式 | 对存储的影响 |
| --- | --- |
| **内置独立分区** | 缩小 `userdata` 并创建 `e5root`；是否能保留 Android 用户数据取决于加密和文件系统检查结果 |
| **TF 卡** | 写入所选 TF 卡并清除安装目标上的原数据；使用包内对应入口 |
| **旧 userdata 镜像** | 兼容入口，受 data 加密及文件系统状态限制，按安装器检查结果操作 |

**安装到内置存储不等于删除全部 Android 分区。** 安装流程保留必要启动链及 Android 回退路径，不提供「一键擦除 Android 并回收全部空间」的承诺。加密 data 的内置安装可能要求恢复出厂；不要把首次安装、重装或缩容入口当作普通升级。

### 已有 OpenWrt 更新

设备运行 OpenWrt 时，通过 USB 网络或局域网连接电脑，打开新包安装器，选择 **更新 OpenWrt**。

- 电脑通过 SSH 主动上传，检查机型、现有布局、容量和载荷哈希。
- 重启进入 initramfs，将校验后的载荷复制到内存，卸载系统分区后更新内核与系统。
- 保持原分区容量，恢复设备自己的配置及运行文件，额外保留 daed 与节点小宝数据。
- 不重新缩容、不修改 GPT；自行安装的其他软件包和未列入保留清单的文件需要另外备份。

单根内置系统更新没有 TF 双系统分区的自动回退能力，写入期间应保持供电。详见[内置升级与恢复说明](docs/INTERNAL-UPGRADE-RESTORE.zh-CN.md)和[代理及节点小宝数据保留说明](docs/RUST-DAED-NODEBABY.zh-CN.md)。

### 登录与系统切换

| 入口 | 默认地址 / 使用方式 |
| --- | --- |
| LuCI | `http://192.168.9.1/`；首次登录默认账号/密码为 `root/root`，登录后立即修改密码 |
| daed（Rust） | `http://192.168.9.1:2023/`；首次创建管理员、导入自己的订阅 |
| 节点小宝 | `http://192.168.9.1:9118/`；使用自己的账号登录绑定 |
| LuCI 快捷入口 | **服务 → daed / 节点小宝**，随设备当前管理地址打开 |

上表为默认 LAN 地址，修改过网段后使用实际地址。DAED 首次管理员由使用者创建，节点小宝由使用者登录绑定；热点名称/密码按安装流程从目标设备导入或生成。

Linux 中可通过屏幕的系统切换入口，或 `e5-next-boot android && reboot` 返回 Android。Android 切回已安装的 OpenWrt，可使用电脑安装器的系统切换入口或独立切换模块；**不要反复刷完整固件来切换系统**。

<a id="build"></a>
## 🔧 自行编译

固件由 **Actions → Build and publish OpenWrt** 从 `main` 构建。要复现某次发布，请检出其发布说明记录的源码提交；Fork 后请核对工作流中的依赖与权限。

```sh
git clone --recurse-submodules --branch main https://github.com/Quan-0505/e5-linux.git
cd e5-linux
```

工作流构建 E5 内核、匹配模块、原生 ModemManager、信息屏、Rust daed、DaedNext 页面、公开 Geodata、节点小宝和完整安装包；校验软件来源、镜像元数据、模块能力及最终包哈希。Rust daed 与节点小宝来源见[软件锁定清单](openwrt/network-addons/lock.json)。

E5 信息屏上的 DAED 控制、扫码登录和实体数字 `0–9` 快捷按钮设置见[DAED 屏幕适配说明](docs/E5-DAED-INFOSCREEN.zh-CN.md)。

CI 成功表示构建及所列检查通过，不能代替特定设备上的蜂窝、通话、充电、Wi-Fi、代理或断电重启测试。

## 📚 更多资料

- [内置分区原理与安装流程](docs/INTERNAL-PARTITION-SYSTEM-20261012.zh-CN.md)
- [DAED 屏幕适配说明](docs/E5-DAED-INFOSCREEN.zh-CN.md)
- [Rust daed 与节点小宝集成](docs/RUST-DAED-NODEBABY.zh-CN.md)
- [上游技术说明（中文）](README.upstream.zh-CN.md) / [English](README.upstream.en.md)

<a id="credits"></a>
## ❤️ 开源致谢

感谢以下项目和作者提供的基础工作，让老头乐 E5 从 Android 设备走到可使用的 Linux / OpenWrt：

- **[sprd-linux-devs / Enceka](https://github.com/sprd-linux-devs/e5-linux)**：E5 Linux 基础适配、启动流程、内核与用户空间支持，以及持续的硬件研究。
- **[kanoqwq/e5-linux](https://github.com/kanoqwq/e5-linux)**：安装器、共享设备服务、信息屏、蜂窝与存储等改进；感谢作者长期维护和分享。
- **[dikeckaan/mu300-linux](https://github.com/dikeckaan/mu300-linux)**：随身 Wi-Fi Linux 项目及可复用的安装、管理和修复思路。
- **[OpenWrt](https://openwrt.org/)**、**[Linux](https://www.kernel.org/)**、**[ModemManager](https://modemmanager.org/)**：路由系统、内核和蜂窝连接管理基础。
- **[Enceka/infoscreen](https://github.com/Enceka/infoscreen)** 与 **[infoscreen-plugins](https://github.com/Enceka/infoscreen-plugins)**：设备信息屏和应用框架。
- **[daeuniverse](https://github.com/daeuniverse)**、**[ksong008/DaeNext](https://github.com/ksong008/DaeNext)**、**[ksong008/DaedNext](https://github.com/ksong008/DaedNext)**：eBPF 透明代理引擎和管理界面的基础工作；本仓库通过 [rust-daed](https://github.com/Quan-0505/rust-daed) 集成。
- 所有提交修复、文档、测试结果及问题反馈的贡献者。

本仓库脚本沿用 [MIT 许可](LICENSE)；Linux、Rust daed 及其他组件分别遵循各自原有许可，版权与致谢均予以保留。节点小宝采用[官方软件](https://iepose.com/)，按其官方授权与服务条款使用，不将其列为本仓库的开源组件。
