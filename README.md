# 售后仓库管理看板 · After-Sales Warehouse Board

[中文](#中文) | [English](#english)

一个给售后旧件（退回件、不良返回品）仓库用的轻量看板：扫码入库、库位管理、超期提醒、标签打印、分析跟踪，一台电脑就能跑，也能几台电脑一起用。
A lightweight board for after-sales returned-parts warehouses: scan-in, bin locations, overdue alerts, label printing and analysis tracking. It runs on one PC, or on several PCs together.

免费使用，MIT 许可。 Free to use under the MIT License.

---

## 中文

### 它解决什么问题

售后退回的旧件要入库、上架、按期限保管，到期后再延期、出库或处置。用纸和 Excel 管，容易找不到件、忘了到期、说不清谁动过。这个看板把这些步骤集中到一个页面，在大屏上一眼就能看到库存和超期情况。

### 功能

- **扫码入库**：用扫码枪扫标签二维码（格式 `部门#LOT#部品#数量#唯一编号`，后面可以追加字段），自动识别各字段。同一批件可以沿用上一件的补录信息。
- **库位管理**：库区、货架、层、格（如 `A1-1-3`），支持上架、移库、扫码出库，也可以给整箱打箱标签。
- **类别与保管周期**：每个旧件类别单独设置保管天数和预警天数。看板用绿 / 黄 / 红显示状态，超期件可以延期（需填批准人）、出库、处置或转库。
- **大屏看板**：库存总览、超期清单、按客户 / 车型 / 担当统计、月度趋势图。侧边栏不用时自动收起。
- **标签打印**：浏览器直接打印二维码标签，适配常见的 40×60 / 40×80 热敏标签机，可以微调打印偏移，也可以补打。
- **分析跟踪**：出库后登记拆解分析结果（良品 / 不良、不良内容、报告编号）。
- **超期邮件**：按担当分组，生成超期清单邮件并抄送主管。可以接 SMTP 自动发送；没有邮件服务器时，一键在本机 Outlook 里生成待发送邮件，手动点发送。
- **多台电脑共用**（v1.2）：一台当主机，其他电脑当现场终端，通过共享文件夹交换数据，不需要开端口，也不需要服务器。终端离线时操作先存在本地，恢复后自动提交。
- **导出与日志**：导出 Excel，所有操作都有日志（谁、何时、做了什么）。
- **数据安全**：数据和程序分开存放，升级不会丢数据。每天自动备份，升级前也会自动备份。
- **本地运行**：所有数据保存在本机的 SQLite 数据库里，不需要联网，也不连任何外部服务。

### 运行环境

- Python 3.10 或以上
- Windows 10/11 或 macOS
- 浏览器：Chrome / Edge / Safari

### 快速开始

```bash
git clone https://github.com/guangjie2023-cell/aftersales-warehouse-board.git
cd aftersales-warehouse-board
pip install -r requirements.txt        # 或：pip install -r requirements.txt --target lib
python app.py                          # 浏览器打开 http://127.0.0.1:8765
```

- 端口可以用环境变量 `PORT` 修改。
- 数据默认放在用户目录下的 `售后旧件仓库看板数据` 文件夹，可以用环境变量 `WAREHOUSE_DATA` 指定其他位置。
- Windows：双击 `创建桌面图标.bat` 生成桌面图标，平时双击图标打开。排查问题时用 `启动.bat`，可以看到报错。
- Mac：第一次运行先双击 `Mac首次使用.command`，以后双击 `售后旧件仓库看板.app`。
- 不想装依赖的话，可以在 [Releases](../../releases) 下载打包好的版本，`lib` 文件夹里已经带好运行组件。

详细操作见 [使用说明.md](使用说明.md)。

### 自定义

- 左上角的 logo：【设置】→「公司 logo」，上传你自己的 PNG。
- 旧件类别、保管周期、部门代码、担当与邮箱、库区，都在【设置】里配置。

### 目录结构

```
app.py               后端（Flask + SQLite）
static/index.html    前端页面（单文件）
static/*.js          Chart.js、二维码库
mac_viewer/          Mac 全屏查看器源码（Swift）
*.bat / *.vbs / *.ps1  Windows 启动和创建桌面图标
使用说明.md           中文使用手册
```

### 反馈与交流

- 发现问题或想要新功能：[提交 Issue](../../issues/new/choose)
- 使用问题、经验分享：[讨论区 Discussions](../../discussions)

### 许可

[MIT](LICENSE)：可以免费使用、修改和分发，商业用途也可以，只需保留版权声明。软件按「原样」提供，不提供任何担保。

---

## English

### What it is for

After-sales returned parts have to be received, shelved and kept for a set period, then extended, shipped out or scrapped. With paper and Excel, parts get lost, deadlines slip, and nobody knows who moved what. This board brings those steps into one page and shows stock and overdue status on a wall screen at a glance.

> The UI and the user manual are in Chinese. The code is small and easy to translate.

### Features

- **Scan-in**: scan the QR label with a barcode scanner (format `dept#LOT#part#qty#uid`, extensible); fields are parsed automatically. A batch can reuse the previous item's details.
- **Bin locations**: zones, racks, levels and slots (such as `A1-1-3`), with shelving, moving, scan-out and box labels.
- **Categories and retention**: each category has its own retention and warning days. Status shows as green, yellow or red. Overdue parts can be extended (approver required), shipped out, scrapped or transferred.
- **Wall-screen dashboard**: stock overview, overdue list, breakdowns by customer, vehicle and owner, and monthly trend charts.
- **Label printing**: QR labels printed from the browser for 40×60 / 40×80 thermal label printers, with offset tuning and reprint.
- **Analysis tracking**: record teardown results after a part ships out (OK or NG, defect, report number).
- **Overdue emails**: one email per owner with the manager in CC. Sent automatically over SMTP, or created as ready-to-send Outlook drafts when there is no mail server.
- **Multi-PC mode** (v1.2): one host PC and any number of terminal PCs share data through a network shared folder. No open ports or server needed. Terminals queue work offline and submit it when the connection returns.
- **Export and audit log**: Excel export, and every action is logged (who, when, what).
- **Safe upgrades**: data is stored apart from the program, with daily backups and a backup before each upgrade.
- **Local only**: all data stays in a local SQLite database. It needs no internet and calls no external services.

### Requirements

- Python 3.10+
- Windows 10/11 or macOS
- A modern browser (Chrome, Edge or Safari)

### Quick start

```bash
git clone https://github.com/guangjie2023-cell/aftersales-warehouse-board.git
cd aftersales-warehouse-board
pip install -r requirements.txt        # or: pip install -r requirements.txt --target lib
python app.py                          # then open http://127.0.0.1:8765
```

- Change the port with the `PORT` environment variable.
- Data lives in `~/售后旧件仓库看板数据` by default; set `WAREHOUSE_DATA` to use another folder.
- Prebuilt packages with dependencies included are on the [Releases](../../releases) page.

### Feedback

- Bugs and feature requests: [open an issue](../../issues/new/choose)
- Questions and tips: [Discussions](../../discussions)

### License

[MIT](LICENSE). Free to use, modify and distribute, including for commercial use. Keep the copyright notice. The software comes with no warranty.

Third-party: [Flask](https://flask.palletsprojects.com/) (BSD-3), [openpyxl](https://openpyxl.readthedocs.io/) (MIT), [Chart.js](https://www.chartjs.org/) (MIT) and a QR code library (MIT), each under its own license.
