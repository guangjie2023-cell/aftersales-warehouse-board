<div align="center">

<img src="static/icon.png" width="96" alt="icon">

# After-Sales Warehouse Board

**Scan-in, bin locations, overdue alerts and label printing for any warehouse that keeps items for a set period, in one local web page**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/guangjie2023-cell/aftersales-warehouse-board)](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Platform](https://img.shields.io/badge/Windows%20%7C%20macOS-lightgrey)

[中文](README.md) | English

</div>

---

![Home](docs/images/home.png)

## About

Items that must be kept for a set period (after-sales returns, defective parts, items awaiting inspection, customer-held stock...) have to be received, shelved and kept, then extended, shipped out or scrapped. With paper and Excel, parts get lost, deadlines slip, and nobody knows who moved what.

This board brings those steps into one page: scan a label to receive a part, and see stock and overdue status on a wall screen at a glance. All data stays on the local PC. It needs no server and no internet. **Free to use under the MIT License.**

> The UI and the user manual are in Chinese. The code is small and easy to translate.

## Features

| Module | What it does |
|---|---|
| Scan-in | Parses QR labels (`dept#LOT#part#qty#uid`, extensible); a batch can reuse the previous item's details |
| Bin locations | Zone-rack-level codes (such as `A1-1-3`), shelving, moving, scan-out, batch location labels |
| Retention | Retention and warning days per category, shown as green, yellow or red; overdue parts can be extended, shipped out, scrapped or transferred |
| Wall screen | Problems first: alerts (overdue, unshelved, analysis not recorded), category cards, top-5 overdue list, stock trend bars by category or customer, product and zone overview; click a category card to filter the whole page |
| Labels | Browser-printed QR labels for 40×60 / 40×80 thermal printers and A4 box labels, with offset calibration and reprint |
| Analysis | Record teardown results after ship-out (OK or NG, defect, report number) |
| Overdue emails | One email per owner, manager in CC; sent over SMTP or created as Outlook drafts |
| Multi-PC | One host plus any number of terminals, synced through a shared folder; terminals queue work offline |
| Export and log | Excel export; every action logged with who, when and what |
| Data safety | Data kept apart from the program; daily backups and a backup before each upgrade |

## Make it your own

No code changes needed. Everything is in Settings (设置):

| What | Where |
|---|---|
| Board title, subtitle, slogan, logo | Settings → 看板外观 (Appearance). In the slogan, text in 【】 is enlarged and text in {} is enlarged and gold |
| Which categories you manage (e.g. Class A, Class B, defective, pending inspection) and their retention days | Settings → 类别与保管周期: add, rename or disable categories, each with its own warning and overdue days |
| Department code and name written into QR labels | Settings → 看板外观 → 部门代码 / 部门名称 |
| Zones, racks and levels | 库区管理 (Zones) |
| Owners, emails and customer-owner mapping | Settings |
| Overdue emails (SMTP, or Outlook drafts) | Settings → 邮件 (Mail) |

## Quick start

**Option 1: full package (recommended)**

1. **[Download the latest full package](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases/latest/download/aftersales-warehouse-board.zip)** (or pick a version under [Releases](https://github.com/guangjie2023-cell/aftersales-warehouse-board/releases)) and unzip it to a fixed folder. It bundles the dependencies and screenshots; no internet install needed.
2. Install [Python 3.10+](https://www.python.org/downloads/) (on Windows, tick "Add python.exe to PATH").
3. Windows: run `创建桌面图标.bat` once, then use the desktop icon.
   Mac: run `Mac首次使用.command` once, then open `售后仓库管理看板.app`.
4. The board starts empty. Click **「载入示例数据」 (Load sample data)** on the home page to see it full; when done, click 「示例数据 · 点此清除」 at the top to remove it. Your real data is not affected.

**Option 2: from source**

```bash
git clone https://github.com/guangjie2023-cell/aftersales-warehouse-board.git
cd aftersales-warehouse-board
pip install -r requirements.txt
python app.py          # then open http://127.0.0.1:8765
```

Environment variables: `PORT` sets the port; `WAREHOUSE_DATA` sets the data folder (default `~/售后仓库管理看板数据`; the older `~/售后旧件仓库看板数据` keeps being used if it exists).

## Docs

- [User manual (Chinese)](docs/使用说明.md)
- [Changelog](docs/CHANGELOG.md)

## Feedback

- Bugs and feature requests: [open an issue](https://github.com/guangjie2023-cell/aftersales-warehouse-board/issues/new/choose)
- Questions and tips: [Discussions](https://github.com/guangjie2023-cell/aftersales-warehouse-board/discussions)

## License

[MIT](LICENSE). Free to use, modify and distribute, including for commercial use. Keep the copyright notice. The software comes with no warranty.

Third-party: Flask (BSD-3), openpyxl (MIT), Chart.js (MIT), QR Code Generator (MIT), each under its own license.
