<div align="center">

<img src="static/icon.png" width="96" alt="icon">

# 售后仓库管理看板

**按期限保管的仓库：扫码入库、库位、超期提醒、标签打印，一个本地网页全搞定**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/guangjie2023-cell/aftersales-warehouse-board)](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Platform](https://img.shields.io/badge/Windows%20%7C%20macOS-lightgrey)

中文 | [English](README.en.md)

</div>

---

![首页](docs/images/home.png)

## 简介

需要按期限保管的物品（售后退回件、不良品、待检品、客户寄存品……）要入库、上架、到期后再延期、出库或处置。用纸和 Excel 管，容易找不到件、忘了到期、说不清谁动过。

这个看板把这些步骤集中到一个页面：扫码枪一扫就入库，大屏上一眼看到库存和超期情况。数据全部存在本机，不需要服务器，也不需要联网。**免费使用，MIT 许可。**

## 功能

| 模块 | 说明 |
|---|---|
| 扫码入库 | 扫标签二维码（`部门#LOT#部品#数量#唯一编号`，可追加字段）自动识别；同一批可沿用上一件的信息 |
| 库位管理 | 区-列-层库位（如 `A1-1-3`），上架、移库、扫码出库，库位标签批量打印 |
| 保管周期 | 每个类别单独设保管天数和预警天数，绿 / 黄 / 红显示；超期可延期、出库、处置、转库 |
| 大屏看板 | 问题优先：顶部提醒（超期、未上架、分析未登记）、类别卡片、超期待处理 TOP 5、按类别 / 按客户切换的在库趋势柱状图、产品别和库区概况；点类别卡片整页只看该类 |
| 标签打印 | 浏览器直接打印二维码标签，支持 40×60 / 40×80 热敏标签机和 A4 箱标签，可校准偏移、补打 |
| 分析跟踪 | 出库拆解分析后登记结果（良品 / 不良、不良内容、报告编号） |
| 超期邮件 | 按负责人分组、抄送主管；可接 SMTP 自动发送，也可一键生成 Outlook 邮件手动发送 |
| 多台电脑共用 | 一台主机 + 多台终端，通过共享文件夹同步，终端断网时先存本地 |
| 导出与日志 | 导出 Excel；所有操作记录谁、何时、做了什么 |
| 数据安全 | 数据和程序分开存放，每天自动备份，升级前自动备份 |

## 改成你自己的看板

不用改代码，都在【设置】里：

| 想改什么 | 在哪里改 |
|---|---|
| 看板标题、英文副标题、标语、logo | 【设置】→「看板外观」。标语里用【】括起来的字放大，{} 括起来的字放大并用金色 |
| 管理哪些类别（如 A类产品、B类产品、不良品、待检品……）及各自的保管天数 | 【设置】→「类别与保管周期」：可新增、改名、停用，每类单独设临期 / 超期天数 |
| 标签二维码里的部门代码和名称 | 【设置】→「看板外观」→ 部门代码 / 部门名称 |
| 库区、货架列数和层数 | 【库区管理】 |
| 负责人、邮箱、客户与负责人对应 | 【设置】 |
| 超期邮件（SMTP 自动发送，或用 Outlook 手动发送） | 【设置】→「邮件」 |

![设置](docs/images/settings.png)

## 快速开始

**方法一：下载完整包（推荐）**

1. **[下载最新完整包](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases/latest/download/aftersales-warehouse-board.zip)**（也可以在 [Releases](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases) 里挑版本），解压到固定位置。包里自带运行组件和截图，不需要联网安装。
2. 安装 [Python 3.10+](https://www.python.org/downloads/)（Windows 安装时勾选 "Add python.exe to PATH"）。
3. Windows：双击 `创建桌面图标.bat`，以后双击桌面图标打开。
   Mac：先双击 `Mac首次使用.command`，以后双击 `售后仓库管理看板.app`。
4. 第一次打开是空的，点首页的 **「载入示例数据」** 就能看到满屏效果；看完点顶部「示例数据 · 点此清除」，不影响之后登记的真实数据。

![第一次打开](docs/images/welcome.png)

**方法二：从源码运行**

```bash
git clone https://github.com/guangjie2023-cell/aftersales-warehouse-board.git
cd aftersales-warehouse-board
pip install -r requirements.txt
python app.py          # 浏览器打开 http://127.0.0.1:8765
```

环境变量：`PORT` 改端口；`WAREHOUSE_DATA` 改数据文件夹（默认是用户目录下的 `售后仓库管理看板数据`；v1.2.0 及以前的 `售后旧件仓库看板数据` 会继续使用）。

## 文档

- [使用说明](docs/使用说明.md)：安装、扫码枪、日常操作、标签机设置、多台电脑共用、备份
- [更新记录](docs/CHANGELOG.md)

## 文件说明

```
app.py                  后端（Flask + SQLite）
static/                 前端页面、图标、Chart.js、二维码库
docs/                   使用说明、更新记录
mac_viewer/             Mac 全屏看板窗口源码（Swift）
售后仓库管理看板.app      Mac 启动程序
启动.bat / launch.vbs    Windows 启动（启动.bat 会显示报错，排查问题用）
创建桌面图标.bat          Windows 创建桌面图标和开机启动
Mac首次使用.command      Mac 第一次使用时解除系统隔离
```

> 启动文件需要和 `app.py` 放在同一层，所以留在根目录。

## 反馈与交流

- 发现问题或想要新功能：[提交 Issue](https://github.com/guangjie2023-cell/aftersales-warehouse-board/issues/new/choose)
- 使用问题、经验分享：[讨论区](https://github.com/guangjie2023-cell/aftersales-warehouse-board/discussions)

## 许可

[MIT](LICENSE)：可以免费使用、修改和分发，商业用途也可以，只需保留版权声明。软件按「原样」提供，不提供任何担保。

第三方组件：Flask（BSD-3）、openpyxl（MIT）、Chart.js（MIT）、QR Code Generator（MIT），各自遵循原许可。
