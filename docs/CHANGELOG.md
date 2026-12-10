# 更新记录 / Changelog

## v1.2.1（2026-12）
- 首页改版，问题优先：顶部提醒（未上架、拆解分析超过 7 天未登记）、类别卡片（点击整页只看该类）、超期待处理 TOP 5、产品按超期优先排序、有超期的类别和库区带红点。
- 在库趋势改为柱状图，可按类别 / 按客户切换，点图例只看一项；数据不足 3 个月时按天显示。
- 第 4 个指标改为「本月入库 / 出库」。
- 新增「看板外观」设置：标题、英文副标题、标语、部门代码 / 名称可自定义，配合 logo 上传，换成自己单位的看板。
- 默认类别改为示例「A类产品 / B类产品」，可在设置里改名、新增。
- Redesigned home page (problems first), stacked bar trend by category or customer, customizable title / slogan / department code, generic default categories.

## v1.2.0（2026-12）
- 新增「多台电脑共用」：一台主机 + 多台现场终端，通过共享文件夹同步。终端可以扫码入库、上架、出库、打印标签、登记分析，断网时先存在本地，恢复后自动提交。
- 顶部标题栏重新设计，更醒目。
- Multi-PC mode (host + terminals over a shared folder, offline queue). Redesigned header.

## v1.1.7
- 没有邮件服务器时，可以一键在本机 Outlook 里生成超期邮件（每位担当一封，已填好收件人、抄送和明细），检查后手动发送。
- Overdue emails can be created as ready-to-send Outlook drafts when no SMTP server is available.

## v1.1.6
- 数据和程序分开存放，升级不会碰到数据；升级前自动备份。
- 旧件类别：每个类别单独设置保管天数和预警天数。
- 60×40 小标签排版优化，新增打印偏移校准和对位测试。
- Data stored apart from the program; per-category retention; label calibration.

## v1.1.5
- 支持单条删除（需填操作人和原因，日志保留被删内容）。
- Single-record delete with reason, kept in the audit log.

## v1.1.4
- 库位码（如 `A1-1-3`）和产品码严格区分，扫到未登记的库位可以直接加入库区管理。
- Location codes are never registered as products.

## v1.1.3 及以前 / Earlier
- 包装箱用 A4 横版大标签；启动时自动替换后台在跑的旧版本；Mac 全屏看板窗口。
- 扫码入库 / 出库、库位管理、超期提醒、大屏看板、标签打印、分析跟踪、Excel 导出、操作日志。
- A4 box labels, automatic replacement of an older running version, native Mac viewer, and the core features.
