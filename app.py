# -*- coding: utf-8 -*-
"""售后仓库管理看板平台（单机版）

运行：python app.py  然后浏览器打开 http://127.0.0.1:8765
数据：和程序分开，放在用户目录下的「售后仓库管理看板数据」文件夹（warehouse.db、config.json、logo、备份）。
     这样升级时不管覆盖解压还是解压到新文件夹，都不会动到数据。v1.1.5 及以前数据在程序文件夹的 data 里，
     第一次运行新版时自动复制过来（只复制，不删除原来的）。
"""
import datetime as dt
import html as htmlmod
import io
import json
import os
import re
import smtplib
import sqlite3
import threading
import time
import unicodedata
from email.message import EmailMessage

import sys

BASE = os.path.dirname(os.path.abspath(__file__))
VERSION = "1.2.2"
sys.path.insert(0, os.path.join(BASE, "lib"))   # 运行组件已打包在 lib 文件夹，不需要另外安装

from flask import Flask, g, jsonify, request, send_file, send_from_directory

def _data_dir():
    env = os.environ.get("WAREHOUSE_DATA")      # 测试或特殊部署时可指定数据文件夹
    if env:
        return os.path.abspath(env)
    home = os.path.expanduser("~")
    new, old = os.path.join(home, "售后仓库管理看板数据"), os.path.join(home, "售后旧件仓库看板数据")
    return old if os.path.isdir(old) and not os.path.isdir(new) else new   # v1.2.0 及以前的数据文件夹照常使用


DATA = _data_dir()
OLD_DATA = os.path.join(BASE, "data")           # v1.1.5 及以前：数据在程序文件夹里
OUTBOX = os.path.join(DATA, "outbox")
DB_PATH = os.path.join(DATA, "warehouse.db")
CFG_PATH = os.path.join(DATA, "config.json")
SYNC = os.path.join(DATA, "sync")               # v1.2 多台电脑共用：操作单、主机数据副本
HOST_CFG = os.path.join(SYNC, "host_cfg.json")  # 现场终端：主机的设置（类别、负责人等）
os.makedirs(OUTBOX, exist_ok=True)

DEFAULT_CFG = {
    "retention_days": 30,      # 满 30 天红色
    "yellow_days": 25,         # 满 25 天黄色
    "mail_time": "08:30",      # 每天检查并发邮件的时间
    "mail_enabled": True,
    "smtp_host": "", "smtp_port": 25, "smtp_user": "", "smtp_password": "",
    "smtp_from": "", "smtp_tls": False,
    "last_mail_date": "",
    "mail_sent_date": "",     # 手动用 Outlook 发完超期邮件的日期
    "start_month": "2026-12",  # 看板起始月份：月度图从这个月开始，最多显示最近 12 个月
    "default_category": "A类产品",
    "label_dx": 0, "label_dy": 0,   # 60×40 标签打印校准：向右 / 向下偏移（mm）
    "data_version": "",            # 数据最后一次被哪个版本打开过（换版本时先自动备份）
    "role": "",          # 多台电脑共用：""=单机，"host"=主机，"terminal"=现场终端
    "share_dir": "",     # 公司文件服务器上的共享文件夹
    "terminal_id": "",   # 现场终端的名称（默认电脑名）
    # 看板外观：标题、标语等，在【设置】→「看板外观」里修改（别的单位拿去用时改成自己的）
    "board_title": "售后仓库管理看板",
    "board_subtitle": "AS WAREHOUSE MANAGEMENT",
    "slogan": "",   # 【】里的字放大显示，{} 里的字放大并用金色
    "slogan2": "",              # {} 里的字用金色；留空则不显示
    "dept_code": "QA",     # 本部门在标签二维码里的代码
    "dept_name": "质量部",   # 部门代码对应的中文名（扫码时显示）
}
# 只属于这台电脑的设置（现场终端不跟主机同步）
LOCAL_KEYS = ("role", "share_dir", "terminal_id", "label_dx", "label_dy", "data_version",
              "smtp_password", "last_mail_date", "mail_sent_date")
# 类别：每个类别单独设保管周期。保存在 config.json 的 categories 里
DEFAULT_CATEGORY = "A类产品"


def _default_categories(yellow=25, red=30):
    return [{"name": "A类产品", "yellow_days": yellow, "retention_days": red, "active": True},
            {"name": "B类产品", "yellow_days": yellow, "retention_days": red, "active": True}]

# 库位码：区-列-层。库区代码字母开头，后面可跟字母或数字，最多 4 位（A、AB、A1、B12）；列、层 1～2 位数字
LOC_RE = re.compile(r"^[A-Z][A-Z0-9]{0,3}-\d{1,2}-\d{1,2}$")
# 看起来像库位码（区-数字开头），但可能不完整，例如标签破损只读出 A1-1。这种码一律不能当产品入库
LOC_LIKE_RE = re.compile(r"^[A-Z][A-Z0-9]{0,3}-\d")
BAD_STATUS = "误登记"   # 库位码被当成产品登记的旧记录：保留但不算库存、不进统计

# 字段：数据库列名 -> 中文名（导出、日志用）
FIELDS = [
    ("uid", "唯一编号"), ("raw_code", "条码原文"), ("dept", "部门"), ("lot", "LOT"),
    ("part", "部品"), ("qty", "数量"), ("category", "类别"), ("customer", "客户"), ("vehicle", "车型"),
    ("complaint", "抱怨内容"), ("prod_date", "生产日期"), ("repair_date", "维修日期"),
    ("in_date", "入库日期"), ("oem_owner", "负责人"), ("location", "库位"),
    ("status", "状态"), ("extended_until", "延期至"), ("out_date", "出库日期"),
    ("out_reason", "出库原因"), ("parent_uid", "原标签编号"), ("note", "备注"),
]
FIELD_CN = dict(FIELDS)
EDITABLE = ["customer", "vehicle", "complaint", "prod_date", "repair_date",
            "in_date", "oem_owner", "note", "lot", "part", "dept", "category"]

app = Flask(__name__, static_folder="static")
app.json.ensure_ascii = False


# ---------------------------------------------------------------- 基础
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    if cfg.get("role") == "terminal" and os.path.exists(HOST_CFG):
        try:
            with open(HOST_CFG, encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if k not in LOCAL_KEYS})
        except (OSError, ValueError):
            pass
    if not isinstance(cfg.get("categories"), list) or not cfg["categories"]:
        # 旧版只有一个保管周期：沿用原来的天数生成默认类别
        cfg["categories"] = _default_categories(int(cfg["yellow_days"]), int(cfg["retention_days"]))
    names = [c["name"] for c in cfg["categories"] if c.get("active", True)]
    if cfg.get("default_category") not in names:
        cfg["default_category"] = names[0] if names else cfg["categories"][0]["name"]
    return cfg


def cat_rule(cfg, name):
    """类别 -> (满几天变黄, 满几天变红)。没有类别或类别已不存在时按默认类别。"""
    cats = {c["name"]: c for c in cfg["categories"]}
    c = cats.get(name) or cats.get(cfg["default_category"]) or cfg["categories"][0]
    return int(c["yellow_days"]), int(c["retention_days"])


def cat_cfg(cfg):
    return {"categories": cfg["categories"], "default_category": cfg["default_category"]}


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def connect():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def _close(_):
    con = g.pop("db", None)
    if con:
        con.close()


def init_db():
    con = connect()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS items(
        uid TEXT PRIMARY KEY, raw_code TEXT, dept TEXT, lot TEXT, part TEXT,
        qty INTEGER, customer TEXT, vehicle TEXT, complaint TEXT,
        prod_date TEXT, repair_date TEXT, in_date TEXT, oem_owner TEXT,
        location TEXT, status TEXT DEFAULT '在库', extended_until TEXT,
        out_date TEXT, out_reason TEXT, parent_uid TEXT, note TEXT,
        created_at TEXT, updated_at TEXT, category TEXT);
    CREATE TABLE IF NOT EXISTS logs(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, operator TEXT,
        action TEXT, uid TEXT, loc_from TEXT, loc_to TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS locations(code TEXT PRIMARY KEY, zone TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS owners(name TEXT PRIMARY KEY, email TEXT, manager TEXT, manager_email TEXT);
    CREATE TABLE IF NOT EXISTS customer_owner(customer TEXT PRIMARY KEY, owner TEXT);
    CREATE INDEX IF NOT EXISTS ix_items_status ON items(status);
    CREATE INDEX IF NOT EXISTS ix_logs_uid ON logs(uid);
    CREATE TABLE IF NOT EXISTS zones(code TEXT PRIMARY KEY, name TEXT, cols INTEGER, levels INTEGER);
    CREATE TABLE IF NOT EXISTS labels(uid TEXT PRIMARY KEY, code TEXT, data TEXT, operator TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS applied_ops(id TEXT PRIMARY KEY, terminal TEXT, op_time TEXT, method TEXT, path TEXT,
        operator TEXT, status TEXT, msg TEXT, applied_at TEXT);
    CREATE TABLE IF NOT EXISTS analysis(uid TEXT PRIMARY KEY, status TEXT, result TEXT, problem TEXT, report_no TEXT,
        analyst TEXT, start_date TEXT, done_date TEXT, note TEXT, out_qty INTEGER, created_at TEXT, updated_at TEXT);
    """)
    # v1.1.6 加了「类别」：旧库补上这一列，已有记录归为默认类别
    if "category" not in {r[1] for r in con.execute("PRAGMA table_info(items)")}:
        con.execute("ALTER TABLE items ADD COLUMN category TEXT")
    con.execute("UPDATE items SET category=? WHERE IFNULL(category,'')=''", (load_cfg()["default_category"],))
    # 旧版本没有库区表：按已登记的库位和在库件的库位，自动建出各区的列数、层数
    known = {r[0] for r in con.execute("SELECT code FROM zones")}
    dims = {}
    codes = [r[0] for r in con.execute("SELECT code FROM locations")]
    codes += [r[0] for r in con.execute("SELECT DISTINCT location FROM items WHERE IFNULL(location,'')<>''")]
    for code in codes:
        p = split_loc(code)
        if p and p[0] not in known:
            d = dims.setdefault(p[0], [0, 0])
            d[0], d[1] = max(d[0], p[1]), max(d[1], p[2])
    for z, (c, l) in dims.items():
        con.execute("INSERT INTO zones(code,name,cols,levels) VALUES(?,?,?,?)", (z, "", c, l))
        fill_zone(con, z, c, l)
    con.commit()
    con.close()


# ---------------------------------------------------------------- 库区 / 库位
def split_loc(code):
    """'A1-3-2' -> ('A1', 3, 2)；格式不对返回 None。"""
    code = (code or "").strip().upper()
    if not LOC_RE.match(code):
        return None
    z, c, l = code.split("-")
    return z, int(c), int(l)


def norm_loc(code):
    """统一库位码写法：大写，去掉列、层前面的 0（A1-03-1 -> A1-3-1）。"""
    code = clean_code(code)
    p = split_loc(code)
    return f"{p[0]}-{p[1]}-{p[2]}" if p else code.upper()


def fill_zone(con, zone, cols, levels):
    """按列数、层数补齐该区的全部库位。"""
    con.executemany("INSERT OR IGNORE INTO locations(code,zone) VALUES(?,?)",
                    [(f"{zone}-{c}-{l}", zone) for c in range(1, cols + 1) for l in range(1, levels + 1)])


def check_location(con, code):
    """库位必须在已登记的库区里，且不超出该区的列数、层数。返回错误提示，没问题返回 None。"""
    p = split_loc(code)
    if not p:
        return f"库位码格式不对：{code}（应为 区-列-层，如 A1-1-3）"
    z = con.execute("SELECT * FROM zones WHERE code=?", (p[0],)).fetchone()
    if not z:
        return f"库位 {code} 不存在：没有 {p[0]} 区。请先在【库区管理】里添加该区。"
    if p[1] < 1 or p[2] < 1 or p[1] > z["cols"] or p[2] > z["levels"]:
        return (f"库位 {code} 不存在：{p[0]} 区只有 {z['cols']} 列、{z['levels']} 层。"
                f"如需增加，请在【库区管理】里修改。")
    return None


def loc_missing_info(con, code):
    """库位格式正确但还没登记（没有该区，或超出该区列数、层数）时，给出一键添加需要的信息。"""
    p = split_loc(code)
    if not p:
        return None
    z = con.execute("SELECT * FROM zones WHERE code=?", (p[0],)).fetchone()
    if z:
        return {"code": f"{p[0]}-{p[1]}-{p[2]}", "zone": p[0], "exists": True, "name": z["name"] or "",
                "cur_cols": z["cols"], "cur_levels": z["levels"],
                "cols": max(z["cols"], p[1]), "levels": max(z["levels"], p[2])}
    return {"code": f"{p[0]}-{p[1]}-{p[2]}", "zone": p[0], "exists": False, "cols": p[1], "levels": p[2]}


def zone_names(con):
    return {r["code"]: r["name"] or "" for r in con.execute("SELECT code,name FROM zones")}


OPCTX = threading.local()   # 执行终端操作单时：time=扫码时间，uids=终端分配的编号；记录时：record=本次分配的编号


def _now():
    return getattr(OPCTX, "time", None) or dt.datetime.now()


def today():
    return _now().date()


def now_str():
    return _now().strftime("%Y-%m-%d %H:%M:%S")


def to_date(s):
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def log(con, operator, action, uid=None, loc_from=None, loc_to=None, detail=None):
    con.execute("INSERT INTO logs(ts,operator,action,uid,loc_from,loc_to,detail) VALUES(?,?,?,?,?,?,?)",
                (now_str(), operator or "未填写", action, uid, loc_from, loc_to,
                 json.dumps(detail, ensure_ascii=False) if detail else None))


def ensure_location(con, code):
    con.execute("INSERT OR IGNORE INTO locations(code,zone) VALUES(?,?)", (code, code.split("-")[0]))


# ---------------------------------------------------------------- 条码解析
DEPT_NAMES = {"QA": "质量部"}   # 标签部门代码 -> 中文名（扫码时显示用）


def clean_code(code):
    """扫码枪在中文输入法 / 全角状态下会打出全角字符（＃、Ｂ、－、。），统一转成半角。"""
    s = unicodedata.normalize("NFKC", code or "")
    s = s.replace("。", ".").replace("—", "-").replace("–", "-")
    return "".join(ch for ch in s if ch.isprintable()).strip()


def parse_code(code):
    """识别扫到的是库位码还是产品码。

    产品码现行格式（APP v1，5 段）：部门#LOT#部品#数量#唯一编号
      例：QA#26.12.31#E/B#6#261203085016755
    APP 升级后可在后面追加：#客户#车型#抱怨内容#生产日期#维修日期#负责人
    其他格式：整串当作唯一编号，信息在平台补录。
    """
    code = clean_code(code)
    if LOC_RE.match(code.upper()):
        return {"type": "location", "code": code.upper()}
    if LOC_LIKE_RE.match(code.upper()):
        return {"type": "item", "parsed": {"uid": code, "qty": 1}, "format": "other", "loc_like": True, "code": code}
    if "#" in code:
        seg = [s.strip() for s in code.split("#")]
        if len(seg) >= 5:
            p = {"dept": seg[0], "lot": seg[1], "part": seg[2],
                 "qty": int(seg[3]) if seg[3].isdigit() else 1, "uid": seg[4]}
            ext = ["customer", "vehicle", "complaint", "prod_date", "repair_date", "oem_owner"]
            for k, v in zip(ext, seg[5:]):
                if v:
                    p[k] = v
            # 唯一编号前 12 位是打印时间 yyMMddHHmmss，取日期作为入库日期默认值
            m = re.match(r"^(\d{2})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?", p["uid"])
            if m:
                try:
                    p["label_date"] = dt.date(2000 + int(m[1]), int(m[2]), int(m[3])).isoformat()
                    if m[6]:
                        p["label_time"] = dt.datetime(2000 + int(m[1]), int(m[2]), int(m[3]),
                                                      int(m[4]), int(m[5]), int(m[6])).strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass
            cfg_ = load_cfg()
            names = {**DEPT_NAMES, str(cfg_.get("dept_code") or "").upper(): cfg_.get("dept_name") or ""}
            if names.get(p["dept"].upper()):
                p["dept_name"] = names[p["dept"].upper()]
            return {"type": "item", "parsed": p, "format": "v1", "code": code}
    # 不是标准格式：可能是输入法吞掉了字母和 #（只剩数字），提醒前台确认
    suspect = bool(re.fullmatch(r"[\d.\s/]+", code)) or len(code) < 6
    return {"type": "item", "parsed": {"uid": code, "qty": 1}, "format": "other", "suspect": suspect, "code": code}


# ---------------------------------------------------------------- 保管期计算
def enrich(row, cfg=None, ref=None):
    cfg = cfg or load_cfg()
    d = dict(row)
    ref = ref or today()
    ind = to_date(d.get("in_date"))
    d["days"] = (ref - ind).days if ind else None
    d["category"] = d.get("category") or cfg["default_category"]
    if d.get("status") != "在库" or ind is None:
        d["level"] = "none"
        return d
    yd, rd = cat_rule(cfg, d["category"])
    due = to_date(d.get("extended_until")) or (ind + dt.timedelta(days=rd))
    warn = due - dt.timedelta(days=rd - yd)
    d["due_date"] = due.isoformat()
    d["days_left"] = (due - ref).days
    d["level"] = "red" if ref >= due else ("yellow" if ref >= warn else "green")
    return d


LEVEL_CN = {"red": "超期", "yellow": "临期", "green": "正常", "none": "-"}


def get_item(con, uid):
    r = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    return enrich(r) if r else None


# ---------------------------------------------------------------- 页面
@app.get("/")
def index():
    return send_from_directory(os.path.join(BASE, "static"), "index.html")


# ---------------------------------------------------------------- 扫码
@app.post("/api/scan")
def api_scan():
    code = request.json.get("code", "")
    res = parse_code(code)
    if res["type"] == "location":
        con = db()
        res["code"] = norm_loc(res["code"])
        err = check_location(con, res["code"])
        if err:
            return jsonify(error=err, loc_missing=loc_missing_info(con, res["code"])), 400
        exists = con.execute("SELECT 1 FROM locations WHERE code=?", (res["code"],)).fetchone()
        res["known"] = bool(exists)
        res["items"] = [enrich(r) for r in con.execute(
            "SELECT * FROM items WHERE location=? AND status='在库' ORDER BY in_date", (res["code"],))]
        return jsonify(res)
    uid = res["parsed"]["uid"]
    item = get_item(db(), uid)
    res["item"] = item
    if not item:  # 新件：本平台打印的标签带出打印时填的信息；再按客户带出负责人
        p = res["parsed"]
        lab = db().execute("SELECT data FROM labels WHERE uid=?", (uid,)).fetchone()
        if lab:
            for k, v in json.loads(lab["data"]).items():
                if v not in (None, "") and not p.get(k):
                    p[k] = v
            res["printed"] = True
        if p.get("customer") and not p.get("oem_owner"):
            r = db().execute("SELECT owner FROM customer_owner WHERE customer=?", (p["customer"],)).fetchone()
            if r:
                p["oem_owner"] = r["owner"]
    return jsonify(res)


# ---------------------------------------------------------------- 入库 / 编辑
@app.post("/api/items")
def api_create():
    b = request.json
    op = b.get("operator")
    uid = (b.get("uid") or "").strip()
    if not uid:
        return jsonify(error="缺少唯一编号"), 400
    if LOC_LIKE_RE.match(clean_code(uid).upper()):
        return jsonify(error=f"「{uid}」是库位码，不能作为产品入库。库位在【库区管理】里管理，扫库位码用于上架。"), 400
    con = db()
    if con.execute("SELECT 1 FROM items WHERE uid=?", (uid,)).fetchone():
        return jsonify(error="该条码已登记，请勿重复入库"), 400
    loc = norm_loc(b.get("location")) or None
    if loc and check_location(con, loc):
        return jsonify(error=check_location(con, loc)), 400
    rec = {k: b.get(k) for k, _ in FIELDS if k in b}
    rec.update(uid=uid, status="在库", location=loc, created_at=now_str(), updated_at=now_str())
    rec["qty"] = int(rec.get("qty") or 1)
    rec["in_date"] = rec.get("in_date") or today().isoformat()
    rec["category"] = (rec.get("category") or "").strip() or load_cfg()["default_category"]
    cols = ",".join(rec)
    con.execute(f"INSERT INTO items({cols}) VALUES({','.join('?' * len(rec))})", list(rec.values()))
    log(con, op, "入库", uid, None, None, {FIELD_CN[k]: rec[k] for k in rec
                                         if k not in ("created_at", "updated_at", "uid", "raw_code", "status", "location") and rec[k] not in (None, "")})
    if loc:
        ensure_location(con, loc)
        log(con, op, "上架", uid, None, loc)
    if rec.get("customer") and rec.get("oem_owner"):
        con.execute("INSERT OR IGNORE INTO customer_owner(customer,owner) VALUES(?,?)",
                    (rec["customer"], rec["oem_owner"]))
    con.commit()
    return jsonify(item=get_item(con, uid))


@app.put("/api/items/<path:uid>")
def api_update(uid):
    b = request.json
    con = db()
    old = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not old:
        return jsonify(error="未找到"), 404
    changes = {}
    for k in EDITABLE:
        if k in b and (b[k] or None) != (old[k] or None):
            changes[k] = {"前": old[k], "后": b[k]}
    if not changes:
        return jsonify(item=get_item(con, uid))
    sets = ",".join(f"{k}=?" for k in changes)
    con.execute(f"UPDATE items SET {sets},updated_at=? WHERE uid=?",
                [b[k] for k in changes] + [now_str(), uid])
    log(con, b.get("operator"), "修改信息", uid, detail={FIELD_CN[k]: v for k, v in changes.items()})
    con.commit()
    return jsonify(item=get_item(con, uid))


# ---------------------------------------------------------------- 上架 / 移库
@app.post("/api/items/<path:uid>/move")
def api_move(uid):
    b = request.json
    loc = norm_loc(b.get("location"))
    con = db()
    err = check_location(con, loc)
    if err:
        return jsonify(error=err, loc_missing=loc_missing_info(con, loc)), 400
    it = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not it:
        return jsonify(error="该条码未入库，请先在【扫码入库】登记"), 404
    if it["status"] != "在库":
        return jsonify(error=f"该件状态为【{it['status']}】，不能上架"), 400
    if it["location"] == loc:
        return jsonify(item=get_item(con, uid), msg="已在该库位")
    ensure_location(con, loc)
    con.execute("UPDATE items SET location=?,updated_at=? WHERE uid=?", (loc, now_str(), uid))
    log(con, b.get("operator"), "移库" if it["location"] else "上架", uid, it["location"], loc,
        {"原因": b.get("reason")} if b.get("reason") else None)
    con.commit()
    return jsonify(item=get_item(con, uid))


# ---------------------------------------------------------------- 出库 / 处置
@app.post("/api/items/<path:uid>/out")
def api_out(uid):
    b = request.json
    con = db()
    it = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not it or it["status"] != "在库":
        return jsonify(error="该件不在库"), 400
    take = int(b.get("qty") or it["qty"])
    reason = b.get("reason") or ""
    kind = b.get("kind") or "出库"   # 出库 / 处置
    if take <= 0 or take > it["qty"]:
        return jsonify(error=f"数量应在 1–{it['qty']} 之间"), 400
    if take == it["qty"]:
        con.execute("UPDATE items SET status='已出库',out_date=?,out_reason=?,updated_at=? WHERE uid=?",
                    (today().isoformat(), f"{kind}：{reason}", now_str(), uid))
        log(con, b.get("operator"), kind, uid, it["location"], None, {"数量": take, "原因": reason})
        partial = False
    else:
        con.execute("UPDATE items SET qty=?,updated_at=? WHERE uid=?", (it["qty"] - take, now_str(), uid))
        log(con, b.get("operator"), f"部分{kind}", uid, it["location"], None,
            {"取走": take, "剩余": it["qty"] - take, "原因": reason})
        partial = True
    tracked = kind == "出库" and any(k in reason for k in ANALYSIS_REASONS)
    if tracked:   # 拆解分析类出库：自动进入「分析跟踪」待分析
        con.execute("INSERT OR IGNORE INTO analysis(uid,status,out_qty,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (uid, "待分析", take, now_str(), now_str()))
    con.commit()
    return jsonify(item=get_item(con, uid), partial=partial, remain=it["qty"] - take if partial else 0, tracked=tracked)


@app.post("/api/items/<path:uid>/relabel")
def api_relabel(uid):
    """部分出库后，APP 重打标签：新标签接替原记录，入库日期不变（保管期连续计算）。"""
    b = request.json
    con = db()
    old = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not old or old["status"] != "在库":
        return jsonify(error="原标签不在库"), 400
    res = parse_code(b.get("new_code", ""))
    if res["type"] != "item":
        return jsonify(error="扫到的是库位码，请扫新的产品标签"), 400
    p = res["parsed"]
    if p["uid"] == uid:
        return jsonify(error="扫到的还是原标签"), 400
    if con.execute("SELECT 1 FROM items WHERE uid=?", (p["uid"],)).fetchone():
        return jsonify(error="新标签已登记过"), 400
    rec = dict(old)
    rec.update({k: v for k, v in p.items() if k in FIELD_CN})
    rec.update(uid=p["uid"], raw_code=b.get("new_code"), parent_uid=uid,
               created_at=now_str(), updated_at=now_str(), status="在库")
    if int(rec["qty"]) != int(old["qty"]):
        rec["note"] = ((old["note"] or "") + f" 新标签数量{rec['qty']}与剩余{old['qty']}不一致").strip()
    con.execute(f"INSERT INTO items({','.join(rec)}) VALUES({','.join('?' * len(rec))})", list(rec.values()))
    con.execute("UPDATE items SET status='已换标',out_date=?,out_reason=?,updated_at=? WHERE uid=?",
                (today().isoformat(), f"换标签→{p['uid']}", now_str(), uid))
    log(con, b.get("operator"), "换标签", p["uid"], None, None,
        {"原标签": uid, "新标签": p["uid"], "数量": rec["qty"]})
    con.commit()
    return jsonify(item=get_item(con, p["uid"]))


# ---------------------------------------------------------------- 延期
@app.post("/api/items/<path:uid>/extend")
def api_extend(uid):
    b = request.json
    con = db()
    it = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not it or it["status"] != "在库":
        return jsonify(error="该件不在库"), 400
    until = to_date(b.get("until"))
    if not until or until <= today():
        return jsonify(error="延期日期要晚于今天"), 400
    if not b.get("approver"):
        return jsonify(error="请填写批准主管"), 400
    con.execute("UPDATE items SET extended_until=?,updated_at=? WHERE uid=?", (until.isoformat(), now_str(), uid))
    log(con, b.get("operator"), "延期", uid, detail={"原到期": enrich(it)["due_date"], "延期至": until.isoformat(),
                                                    "批准": b.get("approver"), "原因": b.get("reason")})
    con.commit()
    return jsonify(item=get_item(con, uid))


# ---------------------------------------------------------------- 查询
def query_items(args):
    con = db()
    sql, par = "SELECT * FROM items WHERE 1=1", []
    st = args.get("status", "在库")
    if st and st != "全部":
        sql += " AND status=?"
        par.append(st)
    for k in ("customer", "vehicle", "oem_owner", "part", "category"):
        if args.get(k):
            sql += f" AND {k}=?"
            par.append(args[k])
    if args.get("zone"):
        sql += " AND location LIKE ?"
        par.append(args["zone"] + "-%")
    if args.get("location"):
        sql += " AND location=?"
        par.append(args["location"])
    if args.get("date_from"):
        sql += " AND in_date>=?"
        par.append(args["date_from"])
    if args.get("date_to"):
        sql += " AND in_date<=?"
        par.append(args["date_to"])
    q = (args.get("q") or "").strip()
    if q:
        cols = [k for k, _ in FIELDS if k not in ("qty",)]
        for word in q.split():
            sql += " AND (" + " OR ".join(f"IFNULL({c},'') LIKE ?" for c in cols) + ")"
            par += [f"%{word}%"] * len(cols)
    sql += " ORDER BY in_date, uid"
    cfg = load_cfg()
    rows = [enrich(r, cfg) for r in con.execute(sql, par)]
    lv = args.get("level")
    if lv:
        lvs = lv.split(",")
        rows = [r for r in rows if r["level"] in lvs]
    return rows


@app.get("/api/items")
def api_items():
    return jsonify(items=query_items(request.args))


@app.delete("/api/items/<path:uid>")
def api_item_delete(uid):
    """删除一件产品（用于清理测试数据、误登记）。分析记录一起删；操作日志保留，
    并新增一条「删除」日志，把被删记录的全部内容存进去，删错了可以照着恢复。"""
    b = request.json or {}
    op = (b.get("operator") or "").strip()
    if not op:
        return jsonify(error="请先在右上角填写操作人"), 400
    reason = (b.get("reason") or "").strip() or "未填写"
    con = db()
    it = con.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
    if not it:
        return jsonify(error="未找到该记录，可能已经被删除"), 404
    ana = con.execute("SELECT * FROM analysis WHERE uid=?", (uid,)).fetchone()
    skip = ("created_at", "updated_at", "uid")
    detail = {"删除原因": reason, "被删记录": {FIELD_CN.get(k, k): v for k, v in dict(it).items()
                                           if v not in (None, "") and k not in skip[:2]}}
    if ana:
        detail["分析记录"] = {ANA_CN.get(k, k): v for k, v in dict(ana).items() if v not in (None, "") and k not in skip}
    con.execute("DELETE FROM analysis WHERE uid=?", (uid,))
    con.execute("DELETE FROM items WHERE uid=?", (uid,))
    log(con, op, "删除", uid, it["location"], None, detail)
    con.commit()
    return jsonify(ok=True)


@app.get("/api/items/<path:uid>")
def api_item(uid):
    con = db()
    it = get_item(con, uid)
    if not it:
        return jsonify(error="未找到"), 404
    logs = [dict(r) for r in con.execute("SELECT * FROM logs WHERE uid=? ORDER BY id", (uid,))]
    chain = []
    p = it.get("parent_uid")
    while p:
        chain.append(p)
        r = con.execute("SELECT parent_uid FROM items WHERE uid=?", (p,)).fetchone()
        p = r["parent_uid"] if r else None
    if chain:
        logs = [dict(r) for r in con.execute(
            f"SELECT * FROM logs WHERE uid IN ({','.join('?' * (len(chain) + 1))}) ORDER BY id", [uid] + chain)]
    a = con.execute("SELECT * FROM analysis WHERE uid=?", (uid,)).fetchone()
    return jsonify(item=it, logs=logs, analysis=dict(a) if a else None)


@app.get("/api/logs")
def api_logs():
    lim = int(request.args.get("limit", 200))
    return jsonify(logs=[dict(r) for r in db().execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (lim,))])


@app.get("/api/ping")
def api_ping():
    """给启动程序判断后台跑的是不是同一版本、同一文件夹。"""
    return jsonify(app="warehouse-board", version=VERSION, base=os.path.normcase(BASE))


@app.get("/api/meta")
def api_meta():
    con = db()

    def distinct(col):
        return [r[0] for r in con.execute(
            f"SELECT {col},COUNT(*) c FROM items WHERE IFNULL({col},'')<>'' GROUP BY {col} ORDER BY c DESC")]
    return jsonify(customers=distinct("customer"), vehicles=distinct("vehicle"), parts=distinct("part"),
                   complaints=distinct("complaint")[:30],
                   owners=[dict(r) for r in con.execute("SELECT * FROM owners ORDER BY name")],
                   customer_owner={r[0]: r[1] for r in con.execute("SELECT * FROM customer_owner")},
                   zones=[r[0] for r in con.execute("SELECT code FROM zones ORDER BY code")],
                   zone_names=zone_names(con),
                   cfg={k: v for k, v in load_cfg().items() if k != "smtp_password"})


# ---------------------------------------------------------------- 库区看板
@app.get("/api/board")
def api_board():
    con = db()
    cfg = load_cfg()
    locs = {r["code"]: {"code": r["code"], "zone": r["zone"], "red": 0, "yellow": 0, "green": 0, "qty": 0, "labels": 0}
            for r in con.execute("SELECT * FROM locations")}
    unplaced = {"red": 0, "yellow": 0, "green": 0, "qty": 0, "labels": 0}
    for r in con.execute("SELECT * FROM items WHERE status='在库'"):
        e = enrich(r, cfg)
        tgt = locs.get(r["location"]) if r["location"] else unplaced
        if tgt is None:
            tgt = locs.setdefault(r["location"], {"code": r["location"], "zone": r["location"].split("-")[0],
                                                  "red": 0, "yellow": 0, "green": 0, "qty": 0, "labels": 0})
        tgt[e["level"]] += 1
        tgt["qty"] += r["qty"] or 0
        tgt["labels"] += 1
    zones = {r["code"]: [] for r in con.execute("SELECT code FROM zones")}
    for l in locs.values():
        zones.setdefault(l["zone"], []).append(l)
    zinfo = {r["code"]: dict(r) for r in con.execute("SELECT * FROM zones")}

    def sort_key(l):
        p = l["code"].split("-")
        return (int(p[1]), int(p[2])) if len(p) == 3 and p[1].isdigit() and p[2].isdigit() else (99, 99)
    out = []
    for z in sorted(zones):
        ls = sorted(zones[z], key=sort_key)
        zi = zinfo.get(z) or {}
        out.append({"zone": z, "locations": ls, "name": zi.get("name") or "",
                    "cols": zi.get("cols"), "levels": zi.get("levels"),
                    "red": sum(l["red"] for l in ls), "yellow": sum(l["yellow"] for l in ls),
                    "green": sum(l["green"] for l in ls), "qty": sum(l["qty"] for l in ls),
                    "labels": sum(l["labels"] for l in ls)})
    return jsonify(zones=out, unplaced=unplaced, cfg=cat_cfg(cfg))


# ---------------------------------------------------------------- 趋势
def _month_list(n=12):
    t = today()
    y, m = t.year, t.month
    out = []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _show_months(cfg, n=12):
    """月度图显示的月份：从「看板起始月份」开始，最多最近 n 个月（例：起始 2026-12，到 2028-12 显示 28.01～28.12）。"""
    mm = re.match(r"^(\d{4})-(\d{1,2})$", str(cfg.get("start_month") or ""))
    start = (int(mm[1]), int(mm[2])) if mm else (0, 0)
    out = [ym for ym in _month_list(n) if ym >= start]
    return out or _month_list(1)


def _month_end(y, m):
    return dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)


# ---------------------------------------------------------------- 示例数据（第一次打开时看看满屏效果）
DEMO_NOTE = "示例数据"


@app.post("/api/demo/load")
def api_demo_load():
    """库里还没有任何记录时，生成一批示例数据（标记为「示例数据」，可一键清除）。"""
    import random
    con = db()
    if con.execute("SELECT COUNT(*) FROM items").fetchone()[0]:
        return jsonify(error="已经有数据了，示例数据只能在空库里载入"), 400
    cfg = load_cfg()
    cats = [c["name"] for c in cfg["categories"] if c.get("active", True)] or [cfg["default_category"]]
    rnd = random.Random(20261210)
    made = []
    plan = [("A1", "1号区", cats[0]), ("B1", "2号区", cats[1] if len(cats) > 1 else cats[0]), ("C1", "待定区", None)]
    zmap = {}
    for code, name, cat in plan:
        if not con.execute("SELECT 1 FROM zones WHERE code=?", (code,)).fetchone():
            con.execute("INSERT INTO zones(code,name,cols,levels) VALUES(?,?,?,?)", (code, name, 6, 4))
            fill_zone(con, code, 6, 4)
            made.append(code)
        zmap[code] = cat
    parts = ["减震器", "制动卡钳", "转向管柱", "ESC 模块", "真空助力器", "球头", "电子助力转向", "齿条总成", "轮毂轴承"]
    custs = ["客户A", "客户B", "客户C", "客户D", "客户E", "客户F"]
    vehs = ["车型X", "车型Y", "车型Z"]
    t = today()
    dept = (cfg.get("dept_code") or "QA").upper()
    n = 0
    for back in range(40, -1, -1):
        for _ in range(rnd.choice([0, 1, 1, 2, 2, 3])):
            n += 1
            d = t - dt.timedelta(days=back)
            zone = rnd.choices(["A1", "B1", "C1"], [6, 3, 1])[0]
            cat = zmap[zone] or rnd.choice(cats)
            loc = f"{zone}-{rnd.randint(1, 6)}-{rnd.randint(1, 4)}"
            if back < 4 and rnd.random() < 0.35:
                loc = None                                   # 刚入库还没上架
            status, out = "在库", None
            if back > 12 and rnd.random() < (0.7 if back > 27 else 0.3):
                status, out = "已出库", (d + dt.timedelta(days=rnd.randint(3, 12))).isoformat()
            uid = f"DEMO{n:05d}"
            con.execute("""INSERT INTO items(uid,dept,lot,part,qty,customer,vehicle,in_date,location,status,out_date,
                           note,created_at,category) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (uid, dept, d.strftime("%y.%m.%d"), rnd.choice(parts), rnd.choice([1, 1, 1, 2, 3, 6]),
                         rnd.choice(custs), rnd.choice(vehs), d.isoformat(), loc, status, out, DEMO_NOTE,
                         f"{d.isoformat()} 09:00:00", cat))
            if status == "已出库" and rnd.random() < 0.4:
                ca = f"{(t - dt.timedelta(days=rnd.randint(2, 12))).isoformat()} 10:00:00"
                con.execute("INSERT OR IGNORE INTO analysis(uid,status,out_qty,created_at,updated_at) VALUES(?,?,?,?,?)",
                            (uid, "待分析", 1, ca, ca))
    full = dict(json.load(open(CFG_PATH, encoding="utf-8"))) if os.path.exists(CFG_PATH) else {}
    full.update(demo_loaded=True, demo_zones=made)
    save_cfg(full)
    log(con, (request.json or {}).get("operator") or "系统", "载入示例数据", detail={"标签数": n})
    con.commit()
    return jsonify(ok=True, labels=n)


@app.post("/api/demo/clear")
def api_demo_clear():
    """删除全部示例数据，以及载入时自动新建、现在已经空着的库区。"""
    con = db()
    uids = [r[0] for r in con.execute("SELECT uid FROM items WHERE note=?", (DEMO_NOTE,))]
    con.executemany("DELETE FROM analysis WHERE uid=?", [(u,) for u in uids])
    con.execute("DELETE FROM items WHERE note=?", (DEMO_NOTE,))
    cfg = load_cfg()
    for z in cfg.get("demo_zones") or []:
        if not con.execute("SELECT 1 FROM items WHERE location LIKE ?", (z + "-%",)).fetchone():
            con.execute("DELETE FROM locations WHERE zone=?", (z,))
            con.execute("DELETE FROM zones WHERE code=?", (z,))
    full = dict(json.load(open(CFG_PATH, encoding="utf-8"))) if os.path.exists(CFG_PATH) else {}
    full.update(demo_loaded=False, demo_zones=[])
    save_cfg(full)
    log(con, (request.json or {}).get("operator") or "系统", "清除示例数据", detail={"标签数": len(uids)})
    con.commit()
    return jsonify(ok=True, labels=len(uids))


@app.get("/api/overview")
def api_overview():
    """管理看板：客户别月末在库件数、超期趋势、产品别保管数量、库区概况。"""
    con = db()
    cfg = load_cfg()
    rows = [dict(r) for r in con.execute("SELECT * FROM items WHERE status<>?", (BAD_STATUS,))]
    t = today()
    months = _show_months(cfg)
    dcat = cfg["default_category"]
    for r in rows:
        r["category"] = r.get("category") or dcat

    # 类别卡片：始终按全部数据统计（不受筛选影响）
    cats = []
    allcur = [enrich(r, cfg) for r in rows if r["status"] == "在库"]
    names = [c["name"] for c in cfg["categories"] if c.get("active", True)]
    names += [n for n in {r["category"] for r in allcur} if n not in names]
    for n in names:
        yd, rd = cat_rule(cfg, n)
        cur_n = [r for r in allcur if r["category"] == n]
        d = {"name": n, "yellow_days": yd, "retention_days": rd, "labels": len(cur_n),
             "qty": sum(r["qty"] or 0 for r in cur_n), "green": 0, "yellow": 0, "red": 0}
        for r in cur_n:
            d[r["level"]] = d.get(r["level"], 0) + (r["qty"] or 0)
        cats.append(d)
    sel = (request.args.get("cat") or "").strip()
    if sel and sel in names:
        rows = [r for r in rows if r["category"] == sel]
    else:
        sel = ""

    def start_date(r):
        # 换标签产生的新记录，从换标当天起才算这条记录在库（入库日期沿用原标签）
        if r.get("parent_uid"):
            return to_date((r.get("created_at") or "")[:10]) or to_date(r["in_date"])
        return to_date(r["in_date"])

    def in_stock_at(r, ref):
        s, od = start_date(r), to_date(r.get("out_date"))
        return s is not None and s <= ref and (od is None or od > ref)

    def snapshot(ref):
        stock = [r for r in rows if in_stock_at(r, ref)]
        qty = sum(r["qty"] or 0 for r in stock)
        over = [r for r in stock if enrich(dict(r, status="在库"), cfg, ref)["level"] == "red"]
        return stock, qty, over

    # 客户：数据不足 3 个月时按天（最近 30 天，从第一件入库起），否则按月（只显示已有月份）
    starts = [start_date(r) for r in rows if start_date(r)]
    mode = "day" if len(months) < 3 else "month"
    if mode == "day":
        d0 = max(t - dt.timedelta(days=29), min(starts) if starts else t)
        refs = [d0 + dt.timedelta(days=i) for i in range((t - d0).days + 1)]
        labels = [f"{d.month}.{d.day:02d}" for d in refs]
    else:
        refs = [min(_month_end(y, m), t) for y, m in months]
        labels = [f"{y % 100:02d}.{m:02d}" for y, m in months]
    cust_total = {}
    snaps = []
    for ref in refs:
        stock, qty, over = snapshot(ref)
        snaps.append((stock, qty, over))
        for r in stock:
            k = r.get("customer") or "未填"
            cust_total[k] = cust_total.get(k, 0) + (r["qty"] or 0)
    top = [k for k, _ in sorted(cust_total.items(), key=lambda x: -x[1])[:5]]
    series = {k: [] for k in top}
    has_other = len(cust_total) > len(top)
    if has_other:
        series["其他"] = []
    sover = {k: [] for k in series}
    for stock, _, over in snaps:
        cnt = {k: 0 for k in series}
        oc = {k: 0 for k in series}
        for r in stock:
            k = r.get("customer") or "未填"
            cnt[k if k in top else "其他"] += r["qty"] or 0
        for r in over:
            k = r.get("customer") or "未填"
            oc[k if k in top else "其他"] += r["qty"] or 0
        for k in series:
            series[k].append(cnt[k])
            sover[k].append(oc[k])
    over_qty = [sum(r["qty"] or 0 for r in o) for _, _, o in snaps]
    # 类别别：按设置里的类别顺序（只列有过在库的类别）
    cat_series = []
    for n in names:
        data = [sum(r["qty"] or 0 for r in stock if r["category"] == n) for stock, _, _ in snaps]
        ov = [sum(r["qty"] or 0 for r in o if r["category"] == n) for _, _, o in snaps]
        if any(data):
            cat_series.append({"name": n, "data": data, "over": ov})

    # 当前（含延期规则）
    cur = [enrich(r, cfg) for r in rows if r["status"] == "在库"]
    red = [r for r in cur if r["level"] == "red"]
    yellow = [r for r in cur if r["level"] == "yellow"]
    qty_now = sum(r["qty"] or 0 for r in cur)
    days = [r["days"] for r in cur if r["days"] is not None]
    # 上月末对比
    py, pm = _month_list(2)[0]
    prev_ref = _month_end(py, pm)
    pstock, pqty, _ = snapshot(prev_ref)
    prev_red = 0
    for r in pstock:
        e = enrich(dict(r, status="在库"), cfg, prev_ref)
        if e["level"] == "red":
            prev_red += 1
    pdays = [(prev_ref - to_date(r["in_date"])).days for r in pstock]
    # 本月入库 / 出库（换标产生的新记录不算入库，换标不算出库）
    ms = t.replace(day=1)
    def in_month(v):
        d = to_date(v)
        return d is not None and ms <= d <= t
    in_m = [r for r in rows if not r.get("parent_uid") and in_month(r.get("in_date"))]
    out_m = [r for r in rows if r["status"] not in ("在库", "已换标") and in_month(r.get("out_date"))]

    # 产品别
    prod = {}
    for r in cur:
        k = r.get("part") or "未填"
        d = prod.setdefault(k, {"part": k, "green": 0, "yellow": 0, "red": 0})
        d[r["level"]] += r["qty"] or 0
    # 问题优先：先按超期件数，再按临期件数，最后按总数
    prod = sorted(prod.values(), key=lambda d: (-d["red"], -d["yellow"], -(d["green"] + d["yellow"] + d["red"])))
    if len(prod) > 8:
        o = {"part": "其他", "green": 0, "yellow": 0, "red": 0}
        for d in prod[8:]:
            for lv in ("green", "yellow", "red"):
                o[lv] += d[lv]
        prod = prod[:8] + [o]

    # 库区
    zones = {}
    for r in cur:
        z = (r.get("location") or "未上架").split("-")[0] if r.get("location") else "未上架"
        d = zones.setdefault(z, {"zone": z, "labels": 0, "qty": 0, "red": 0, "yellow": 0})
        d["labels"] += 1
        d["qty"] += r["qty"] or 0
        if r["level"] in ("red", "yellow"):
            d[r["level"]] += 1
    zn = zone_names(db())
    for k, z in zones.items():
        z["name"] = zn.get(k, "")
    zl = sorted((z for k, z in zones.items() if k != "未上架"), key=lambda z: z["zone"])
    if "未上架" in zones:
        zl.append(zones["未上架"])

    # 超期待处理 TOP 5：超期最久的标签
    top_over = sorted(red, key=lambda r: r.get("days_left") or 0)[:5]
    top_over = [{"uid": r["uid"], "part": r.get("part") or "", "customer": r.get("customer") or "",
                 "location": r.get("location") or "", "category": r["category"], "qty": r["qty"] or 0,
                 "over": -(r.get("days_left") or 0)} for r in top_over]
    # 容易漏掉的问题：未上架、拆解分析超过 7 天未登记
    unshelved = [r for r in cur if not r.get("location")]
    lim = (_now() - dt.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    ana_rows = con.execute("SELECT a.uid, i.category FROM analysis a JOIN items i ON i.uid=a.uid "
                           "WHERE a.status='待分析' AND a.created_at<?", (lim,)).fetchall()
    ana_late = [r for r in ana_rows if not sel or (r[1] or dcat) == sel]
    alerts = []
    if unshelved:
        alerts.append({"text": f"未上架 {len(unshelved)} 个标签", "go": "move"})
    if ana_late:
        alerts.append({"text": f"拆解分析超过 7 天未登记 {len(ana_late)} 件", "go": "out"})

    # 结论
    grp = {}
    for r in red:
        k = f"{r.get('customer') or '未填'} {r.get('vehicle') or ''}".strip()
        grp[k] = grp.get(k, 0) + 1
    topg = sorted(grp.items(), key=lambda x: -x[1])
    parts = []
    if red:
        s = f"当前超期 {len(red)} 个标签（{sum(r['qty'] or 0 for r in red)} 件）"
        if topg and topg[0][1] >= 2:
            s += f"，最多的是 {topg[0][0]}（{topg[0][1]} 个）"
        parts.append(s)
    else:
        parts.append("当前没有超期件")
    if pqty:
        ch = round((qty_now - pqty) / pqty * 100)
        parts.append(f"在库 {qty_now} 件，比上月末{'增加' if ch >= 0 else '减少'} {abs(ch)}%")
    else:
        parts.append(f"在库 {qty_now} 件")

    return jsonify(
        headline=(f"【{sel}】" if sel else "") + "；".join(parts) + "。",
        months=labels, mode=mode, top_over=top_over, alerts=alerts, categories=cats, sel=sel, category_series=cat_series,
        flow={"in_qty": sum(r["qty"] or 0 for r in in_m), "in_labels": len(in_m),
              "out_qty": sum(r["qty"] or 0 for r in out_m), "out_labels": len(out_m), "month": t.month},
        customer_series=[{"name": k, "data": v, "over": sover[k]} for k, v in series.items()],
        overdue_qty=over_qty,
        kpi={"red_labels": len(red), "red_qty": sum(r["qty"] or 0 for r in red), "red_prev": prev_red,
             "yellow_labels": len(yellow), "yellow_qty": sum(r["qty"] or 0 for r in yellow),
             "qty": qty_now, "qty_prev": pqty, "labels": len(cur),
             "avg_days": round(sum(days) / len(days), 1) if days else 0,
             "avg_days_prev": round(sum(pdays) / len(pdays), 1) if pdays else 0},
        products=prod, zones=zl, updated=now_str(),
        demo=bool(cfg.get("demo_loaded")) and bool(con.execute("SELECT 1 FROM items WHERE note=?", (DEMO_NOTE,)).fetchone()),
        empty=not con.execute("SELECT 1 FROM items").fetchone(),
        cfg=cat_cfg(cfg))


@app.get("/api/trend")
def api_trend():
    con = db()
    cfg = load_cfg()
    rows = [dict(r) for r in con.execute("SELECT * FROM items WHERE status NOT IN ('已换标', ?)", (BAD_STATUS,))]
    t = today()
    months = [f"{y:04d}-{m:02d}" for y, m in _show_months(cfg)]

    def top(key, n=5):
        cnt = {}
        for r in rows:
            cnt[r.get(key) or "未填"] = cnt.get(r.get(key) or "未填", 0) + (r["qty"] or 0)
        return [k for k, _ in sorted(cnt.items(), key=lambda x: -x[1])[:n]]

    def monthly(key):
        keys = top(key)
        series = {k: [0] * 12 for k in keys}
        series["其他"] = [0] * 12
        for r in rows:
            mo = (r["in_date"] or "")[:7]
            if mo in months:
                k = r.get(key) or "未填"
                series[k if k in keys else "其他"][months.index(mo)] += r["qty"] or 0
        if not any(series["其他"]):
            series.pop("其他")
        return [{"name": k, "data": v} for k, v in series.items()]

    # 每月末超期件数（按各类别的保管天数，不计延期）
    overdue_trend = []
    for mo in months:
        yy, mm = int(mo[:4]), int(mo[5:])
        me = (dt.date(yy + (mm == 12), mm % 12 + 1, 1) - dt.timedelta(days=1))
        ref = min(me, t)
        n = 0
        for r in rows:
            ind, od = to_date(r["in_date"]), to_date(r["out_date"])
            if ind and ind <= ref and (od is None or od > ref) and (ref - ind).days >= cat_rule(cfg, r.get("category"))[1]:
                n += 1
        overdue_trend.append(n)

    stock = [enrich(r, cfg) for r in rows if r["status"] == "在库"]
    days = [s["days"] for s in stock if s["days"] is not None]

    def overdue_by(key):
        cnt = {}
        for s in stock:
            if s["level"] == "red":
                k = s.get(key) or "未填"
                cnt[k] = cnt.get(k, 0) + 1
        return sorted(cnt.items(), key=lambda x: -x[1])[:8]

    by_level = {lv: sum(1 for s in stock if s["level"] == lv) for lv in ("green", "yellow", "red")}
    month_in = [sum((r["qty"] or 0) for r in rows if (r["in_date"] or "")[:7] == mo) for mo in months]
    return jsonify(months=months, by_vehicle=monthly("vehicle"), by_customer=monthly("customer"),
                   overdue_trend=overdue_trend, month_in=month_in,
                   overdue_vehicle=overdue_by("vehicle"), overdue_owner=overdue_by("oem_owner"),
                   kpi={"labels": len(stock), "qty": sum(s["qty"] or 0 for s in stock),
                        "avg_days": round(sum(days) / len(days), 1) if days else 0,
                        "max_days": max(days) if days else 0, **by_level},
                   updated=now_str())


# ---------------------------------------------------------------- 导出
def _sheet(ws, headers, rows, widths=None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, name="微软雅黑")
        c.fill = PatternFill("solid", fgColor="DCE6F2")
        c.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = ws.dimensions
    for i, h in enumerate(headers, 1):
        w = (widths or {}).get(h) or max(8, min(40, max([len(str(h)) * 2] + [len(str(r[i - 1] or "")) * 1.6 for r in rows[:300]])))
        ws.column_dimensions[get_column_letter(i)].width = w


ITEM_COLS = ["uid", "dept", "lot", "part", "qty", "category", "customer", "vehicle", "complaint", "prod_date",
             "repair_date", "in_date", "oem_owner", "location", "status", "extended_until",
             "out_date", "out_reason", "parent_uid", "note"]


def _item_rows(items, with_level=True):
    out = []
    for it in items:
        row = [it.get(k) for k in ITEM_COLS]
        if with_level:
            row += [it.get("days"), it.get("due_date"), LEVEL_CN.get(it.get("level"), "-")]
        out.append(row)
    return out


@app.get("/api/export")
def api_export():
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill
    scope = request.args.get("scope", "all")
    wb = Workbook()
    head = [FIELD_CN[k] for k in ITEM_COLS]
    fills = {"超期": PatternFill("solid", fgColor="F4CCCC"), "临期": PatternFill("solid", fgColor="FFE599")}
    con = db()
    cfg = load_cfg()
    if scope == "analysis":
        ws = wb.active
        ws.title = "分析跟踪"
        _sheet(ws, ANA_HEAD, _ana_rows(_ana_list(con, request.args.get("status"), request.args.get("q"))),
               {"问题记录": 30, "备注": 30})
        sheets = []
        name = "分析跟踪"
    elif scope == "filter":
        items = query_items(request.args)
        ws = wb.active
        ws.title = "搜索结果"
        _sheet(ws, head + ["在库天数", "到期日", "保管状态"], _item_rows(items))
        sheets = [ws]
        name = "搜索结果"
    else:
        stock = [enrich(r, cfg) for r in con.execute("SELECT * FROM items WHERE status='在库' ORDER BY location,in_date")]
        gone = [enrich(r, cfg) for r in con.execute("SELECT * FROM items WHERE status<>'在库' ORDER BY out_date DESC")]
        logs = con.execute("SELECT * FROM logs ORDER BY id").fetchall()
        ws = wb.active
        ws.title = "在库清单"
        _sheet(ws, head + ["在库天数", "到期日", "保管状态"], _item_rows(stock))
        ws2 = wb.create_sheet("已出库清单")
        _sheet(ws2, head, _item_rows(gone, False))
        wsa = wb.create_sheet("分析跟踪")
        _sheet(wsa, ANA_HEAD, _ana_rows(_ana_list(con)), {"问题记录": 30, "备注": 30})
        ws3 = wb.create_sheet("操作日志")
        _sheet(ws3, ["序号", "时间", "操作人", "动作", "唯一编号", "原库位", "新库位", "详情"],
               [[r["id"], r["ts"], r["operator"], r["action"], r["uid"], r["loc_from"], r["loc_to"],
                 _detail_text(r["detail"])] for r in logs], {"详情": 60})
        sheets = [ws]
        name = "仓库全部清单"
    for ws in sheets:
        last = ws.max_column
        for row in ws.iter_rows(min_row=2):
            f = fills.get(row[last - 1].value)
            if f:
                for c in row:
                    c.fill = f
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    fn = f"{name}_{dt.datetime.now():%Y%m%d_%H%M}.xlsx"
    return send_file(bio, as_attachment=True, download_name=fn,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _detail_text(s):
    if not s:
        return ""
    try:
        d = json.loads(s)
    except ValueError:
        return s
    parts = []
    for k, v in d.items():
        k = FIELD_CN.get(k, k)
        if isinstance(v, dict) and "前" in v:
            parts.append(f"{k}：{v['前'] or '空'} → {v['后'] or '空'}")
        elif v not in (None, ""):
            parts.append(f"{k}：{v}")
    return "；".join(parts)


# ---------------------------------------------------------------- 设置
@app.get("/api/settings")
def api_settings_get():
    con = db()
    cfg = load_cfg()
    cfg["smtp_password"] = "******" if cfg.get("smtp_password") else ""
    used = {r[0]: r[1] for r in con.execute("SELECT category, COUNT(*) FROM items GROUP BY category")}
    return jsonify(cfg=cfg, data_dir=DATA, cat_used=used, owners=[dict(r) for r in con.execute("SELECT * FROM owners ORDER BY name")],
                   customer_owner=[dict(r) for r in con.execute("SELECT * FROM customer_owner ORDER BY customer")])


@app.post("/api/settings")
def api_settings_set():
    b = request.json
    con = db()
    cfg = load_cfg()
    for k in DEFAULT_CFG:
        if k in b.get("cfg", {}) and k not in ("last_mail_date", "mail_sent_date"):
            v = b["cfg"][k]
            if k == "smtp_password" and v == "******":
                continue
            if k in ("retention_days", "yellow_days", "smtp_port", "label_dx", "label_dy"):
                v = int(v) if k not in ("label_dx", "label_dy") else float(v)
            cfg[k] = v
    renames = []
    if "categories" in b.get("cfg", {}):
        cats, err, renames = _check_categories(con, cfg, b["cfg"]["categories"])
        if err:
            return jsonify(error=err), 400
        cfg["categories"] = cats
        act = [c["name"] for c in cats if c["active"]]
        if cfg.get("default_category") not in act:
            return jsonify(error="默认类别必须是启用中的类别"), 400
        d = next(c for c in cats if c["name"] == cfg["default_category"])
        cfg["yellow_days"], cfg["retention_days"] = d["yellow_days"], d["retention_days"]   # 兼容旧字段
    for old, new in renames:
        n = con.execute("UPDATE items SET category=? WHERE category=?", (new, old)).rowcount
        log(con, b.get("operator"), "类别改名", detail={"原名": old, "新名": new, "涉及记录": n})
    save_cfg(cfg)
    if "owners" in b:
        con.execute("DELETE FROM owners")
        for o in b["owners"]:
            if o.get("name"):
                con.execute("INSERT OR REPLACE INTO owners VALUES(?,?,?,?)",
                            (o["name"].strip(), o.get("email", "").strip(), o.get("manager", "").strip(),
                             o.get("manager_email", "").strip()))
    if "customer_owner" in b:
        con.execute("DELETE FROM customer_owner")
        for c in b["customer_owner"]:
            if c.get("customer"):
                con.execute("INSERT OR REPLACE INTO customer_owner VALUES(?,?)", (c["customer"].strip(), c.get("owner")))
    log(con, b.get("operator"), "修改设置")
    con.commit()
    return jsonify(ok=True)


def _check_categories(con, cfg, rows):
    """校验设置页提交的类别表。已有记录在用的类别不能删除（可以停用、改名）。返回 (类别, 错误, 改名列表)。"""
    cats, names, renames = [], set(), []
    for r in rows or []:
        name = str(r.get("name") or "").strip()
        if not name:
            continue
        if name in names:
            return None, f"类别「{name}」重复了", []
        try:
            yd, rd = int(r.get("yellow_days")), int(r.get("retention_days"))
        except (TypeError, ValueError):
            return None, f"「{name}」的天数要填数字", []
        if not (0 < yd < rd):
            return None, f"「{name}」：变黄天数要大于 0，并且小于变红天数", []
        old = str(r.get("old") or "").strip()
        if old and old != name:
            renames.append((old, name))
        names.add(name)
        cats.append({"name": name, "yellow_days": yd, "retention_days": rd, "active": bool(r.get("active", True))})
    if not cats:
        return None, "至少要有一个类别", []
    kept = names | {o for o, _ in renames}
    for c, n in con.execute("SELECT category, COUNT(*) FROM items WHERE IFNULL(category,'')<>'' GROUP BY category"):
        if c not in kept:
            return None, f"类别「{c}」还有 {n} 条记录在用，不能删除，可以改成「停用」", []
    return cats, None, renames


@app.post("/api/label_offset")
def api_label_offset():
    """60×40 标签打印校准（mm），保存在设置里，换浏览器也不丢。"""
    b = request.json or {}
    cfg = load_cfg()
    try:
        cfg["label_dx"] = max(-10.0, min(10.0, round(float(b.get("dx") or 0), 1)))
        cfg["label_dy"] = max(-10.0, min(10.0, round(float(b.get("dy") or 0), 1)))
    except (TypeError, ValueError):
        return jsonify(error="偏移量要填数字"), 400
    save_cfg(cfg)
    return jsonify(dx=cfg["label_dx"], dy=cfg["label_dy"])


@app.post("/api/open_data")
def api_open_data():
    """在本机打开数据文件夹（只允许在主机上操作）。"""
    import subprocess
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="只能在运行看板的电脑上打开"), 403
    try:
        if os.name == "nt":
            os.startfile(DATA)   # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", DATA])
        else:
            subprocess.Popen(["xdg-open", DATA])
    except Exception as e:  # noqa
        return jsonify(error=f"打不开：{e}"), 500
    return jsonify(ok=True, path=DATA)


# ---------------------------------------------------------------- 库区管理
ZONE_RE = re.compile(r"^[A-Z][A-Z0-9]{0,3}$")


def _zone_args(b):
    """读取并检查 名称 / 列数 / 层数。返回 (name, cols, levels, 错误提示)。"""
    name = (b.get("name") or "").strip()
    if len(name) > 20:
        return None, None, None, "名称请不要超过 20 个字"
    try:
        cols, levels = int(b.get("cols")), int(b.get("levels"))
    except (TypeError, ValueError):
        return None, None, None, "列数、层数要填数字"
    if not (1 <= cols <= 99 and 1 <= levels <= 99):
        return None, None, None, "列数、层数要在 1～99 之间"
    return name, cols, levels, None


def _occupied_outside(con, zone, cols, levels):
    """缩小后会被去掉、但还有在库件的库位：[(库位, 标签数, 件数)]。"""
    out = []
    for r in con.execute("SELECT location, COUNT(*) n, SUM(qty) q FROM items WHERE status='在库' "
                         "AND substr(location,1,?)=? GROUP BY location", (len(zone) + 1, zone + "-")):
        p = split_loc(r["location"])
        if p and (p[1] > cols or p[2] > levels):
            out.append((r["location"], r["n"], r["q"] or 0))
    return sorted(out, key=lambda x: (split_loc(x[0])[1], split_loc(x[0])[2]))


def _occupied_msg(occ):
    s = "、".join(f"{c}（{n} 个标签）" for c, n, _ in occ[:10])
    more = f" 等 {len(occ)} 个库位" if len(occ) > 10 else ""
    return f"以下库位还有在库件，不能去掉：{s}{more}。请先移库，再修改。"


@app.get("/api/zones")
def api_zones():
    con = db()
    stock = {}
    for r in con.execute("SELECT location, qty FROM items WHERE status='在库' AND IFNULL(location,'')<>''"):
        z = r["location"].split("-")[0]
        d = stock.setdefault(z, [0, 0])
        d[0] += 1
        d[1] += r["qty"] or 0
    zones = []
    for r in con.execute("SELECT * FROM zones ORDER BY code"):
        n = con.execute("SELECT COUNT(*) FROM locations WHERE zone=?", (r["code"],)).fetchone()[0]
        lab, qty = stock.get(r["code"], [0, 0])
        zones.append(dict(r, locations=n, labels=lab, qty=qty))
    return jsonify(zones=zones)


@app.post("/api/zones")
def api_zone_add():
    b = request.json or {}
    code = (b.get("code") or "").strip().upper()
    if not ZONE_RE.match(code):
        return jsonify(error="库区代码要以英文字母开头，后面可以跟字母或数字，最多 4 位，如 A、A1、B12（库位码会是 A1-1-1）"), 400
    name, cols, levels, err = _zone_args(b)
    if err:
        return jsonify(error=err), 400
    con = db()
    if con.execute("SELECT 1 FROM zones WHERE code=?", (code,)).fetchone():
        return jsonify(error=f"{code} 区已存在"), 400
    con.execute("INSERT INTO zones(code,name,cols,levels) VALUES(?,?,?,?)", (code, name, cols, levels))
    fill_zone(con, code, cols, levels)
    log(con, b.get("operator"), "新增库区", detail={"库区": code, "名称": name, "列数": cols, "层数": levels})
    con.commit()
    return jsonify(ok=True)


@app.put("/api/zones/<code>")
def api_zone_edit(code):
    b = request.json or {}
    con = db()
    z = con.execute("SELECT * FROM zones WHERE code=?", (code,)).fetchone()
    if not z:
        return jsonify(error=f"没有 {code} 区"), 404
    name, cols, levels, err = _zone_args(b)
    if err:
        return jsonify(error=err), 400
    new = (b.get("new_code") or code).strip().upper()
    if new != code:
        if not ZONE_RE.match(new):
            return jsonify(error="库区代码要以英文字母开头，后面可以跟字母或数字，最多 4 位，如 A、A1、B12"), 400
        if con.execute("SELECT 1 FROM zones WHERE code=?", (new,)).fetchone():
            return jsonify(error=f"{new} 区已存在，不能改成这个代码"), 400
    occ = _occupied_outside(con, code, cols, levels)
    if occ:
        return jsonify(error=_occupied_msg(occ)), 400

    detail = {"库区": code}
    if name != (z["name"] or ""):
        detail["名称"] = {"前": z["name"] or "", "后": name}
    if cols != z["cols"]:
        detail["列数"] = {"前": z["cols"], "后": cols}
    if levels != z["levels"]:
        detail["层数"] = {"前": z["levels"], "后": levels}
    # 去掉超出范围的库位（上面已确认没有在库件），再补齐新增的
    for (lc,) in con.execute("SELECT code FROM locations WHERE zone=?", (code,)).fetchall():
        p = split_loc(lc)
        if not p or p[1] > cols or p[2] > levels:
            con.execute("DELETE FROM locations WHERE code=?", (lc,))
    con.execute("UPDATE zones SET name=?,cols=?,levels=? WHERE code=?", (name, cols, levels, code))
    fill_zone(con, code, cols, levels)
    if new != code:
        n0, n1 = len(code) + 1, len(code) + 2
        moved = con.execute("SELECT COUNT(*) FROM items WHERE substr(location,1,?)=?", (n0, code + "-")).fetchone()[0]
        con.execute("UPDATE items SET location=?||substr(location,?) WHERE substr(location,1,?)=?",
                    (new + "-", n1, n0, code + "-"))
        con.execute("UPDATE locations SET code=?||substr(code,?), zone=? WHERE zone=?", (new + "-", n1, new, code))
        con.execute("UPDATE zones SET code=? WHERE code=?", (new, code))
        detail["代码"] = {"前": code, "后": new}
        detail["涉及件数"] = moved
    if len(detail) > 1:
        log(con, b.get("operator"), "库区改代码" if new != code else "修改库区", detail=detail)
    con.commit()
    return jsonify(ok=True, code=new)


@app.post("/api/locations/ensure")
def api_location_ensure():
    """扫到还没登记的库位码时，一键加入库区管理：没有该区就新增，超出列数、层数就扩大。"""
    b = request.json or {}
    con = db()
    info = loc_missing_info(con, norm_loc(b.get("code")))
    if not info:
        return jsonify(error="库位码格式不对，应为 区-列-层，如 A1-1-3"), 400
    if not ZONE_RE.match(info["zone"]):
        return jsonify(error="库区代码要以英文字母开头，后面可以跟字母或数字，最多 4 位"), 400
    if info["exists"]:
        con.execute("UPDATE zones SET cols=?, levels=? WHERE code=?", (info["cols"], info["levels"], info["zone"]))
        log(con, b.get("operator"), "扩大库区（扫码）", detail={"库区": info["zone"], "列数": f"{info['cur_cols']}→{info['cols']}",
                                                         "层数": f"{info['cur_levels']}→{info['levels']}"})
    else:
        con.execute("INSERT INTO zones(code,name,cols,levels) VALUES(?,?,?,?)", (info["zone"], "", info["cols"], info["levels"]))
        log(con, b.get("operator"), "新增库区（扫码）", detail={"库区": info["zone"], "列数": info["cols"], "层数": info["levels"]})
    fill_zone(con, info["zone"], info["cols"], info["levels"])
    con.commit()
    return jsonify(ok=True, info=info)


@app.delete("/api/zones/<code>")
def api_zone_del(code):
    b = request.json or {}
    con = db()
    if not con.execute("SELECT 1 FROM zones WHERE code=?", (code,)).fetchone():
        return jsonify(error=f"没有 {code} 区"), 404
    n = con.execute("SELECT COUNT(*) FROM items WHERE status='在库' AND substr(location,1,?)=?",
                    (len(code) + 1, code + "-")).fetchone()[0]
    if n:
        return jsonify(error=f"{code} 区还有 {n} 个在库标签，请先全部移走或出库，再删除。"), 400
    con.execute("DELETE FROM locations WHERE zone=?", (code,))
    con.execute("DELETE FROM zones WHERE code=?", (code,))
    log(con, b.get("operator"), "删除库区", detail={"库区": code})
    con.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 邮件提醒
def build_mails(con, cfg):
    """按 OEM 负责人分组，收集超期未处理（红色）件。"""
    owners = {r["name"]: dict(r) for r in con.execute("SELECT * FROM owners")}
    groups = {}
    for r in con.execute("SELECT * FROM items WHERE status='在库' ORDER BY in_date"):
        e = enrich(r, cfg)
        if e["level"] == "red":
            groups.setdefault(e.get("oem_owner") or "（未指定负责人）", []).append(e)
    mails = []
    for owner, items in groups.items():
        o = owners.get(owner, {})
        to = o.get("email")
        cc = o.get("manager_email")
        lines = [f"{o.get('name', owner)}：", "",
                 f"以下 {len(items)} 个标签的物品已到保管期限，请确认处理（延期需主管批准 / 出库 / 处置）。", ""]
        lines.append("库位      编号              类别        客户   车型        部品   数量  入库日期     在库天数  抱怨内容")
        for i in items:
            lines.append(f"{i['location'] or '未上架':<9} {i['uid']:<17} {i.get('category') or '':<8} {i.get('customer') or '':<6} "
                         f"{i.get('vehicle') or '':<11} {i.get('part') or '':<6} {i['qty']:<5} "
                         f"{i['in_date']}  {i['days']:<8}  {i.get('complaint') or ''}")
        title = cfg.get('board_title') or '售后仓库管理看板'
        lines += ["", f"处理方式：在{title}【超期处理】页面操作，或联系仓库现场。", "", f"—— {title}"]
        th = "".join(f"<th style='border:1px solid #ccc;padding:4px 8px;background:#DCE6F2'>{h}</th>"
                     for h in ["库位", "编号", "类别", "客户", "车型", "部品", "数量", "入库日期", "在库天数", "抱怨内容"])
        trs = "".join("<tr>" + "".join(f"<td style='border:1px solid #ccc;padding:4px 8px'>{v}</td>" for v in [
            i['location'] or '未上架', i['uid'], i.get('category') or '', i.get('customer') or '', i.get('vehicle') or '', i.get('part') or '',
            i['qty'], i['in_date'], i['days'], i.get('complaint') or '']) + "</tr>" for i in items)
        html = (f"<div style='font-family:微软雅黑,Arial;font-size:14px;color:#222'><p>{o.get('name', owner)}：</p>"
                f"<p>以下 <b style='color:#C00000'>{len(items)}</b> 个标签的物品已到保管期限，"
                f"请确认处理（延期需主管批准 / 出库 / 处置）。</p>"
                f"<table style='border-collapse:collapse;font-size:13px'><tr>{th}</tr>{trs}</table>"
                f"<p>处理方式：在{htmlmod.escape(title)}【超期处理】页面操作，或联系仓库现场。</p>"
                f"<p style='color:#666'>—— {htmlmod.escape(title)}</p></div>")
        mails.append({"owner": owner, "to": to, "cc": cc, "count": len(items), "html": html,
                      "subject": f"【超期提醒】{owner} 名下 {len(items)} 件已超保管期 {today():%Y-%m-%d}",
                      "body": "\n".join(lines)})
    return mails


def send_mails(con, cfg, operator="系统定时"):
    mails = build_mails(con, cfg)
    result = []
    smtp = None
    for m in mails:
        msg = EmailMessage()
        msg["Subject"] = m["subject"]
        msg["From"] = cfg.get("smtp_from") or "as-warehouse@localhost"
        msg["To"] = m["to"] or ""
        if m["cc"]:
            msg["Cc"] = m["cc"]
        msg.set_content(m["body"])
        msg.add_alternative(m["html"], subtype="html")
        status = ""
        if not m["to"]:
            status = "未发送：该负责人没有登记邮箱"
        elif cfg.get("smtp_host"):
            try:
                if smtp is None:
                    smtp = smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port") or 25), timeout=20)
                    if cfg.get("smtp_tls"):
                        smtp.starttls()
                    if cfg.get("smtp_user"):
                        smtp.login(cfg["smtp_user"], cfg.get("smtp_password", ""))
                smtp.send_message(msg)
                status = "已发送"
            except Exception as ex:  # noqa
                status = f"发送失败：{ex}"
        else:
            status = "未配置邮件服务器，已存到数据文件夹的 outbox"
        if not status.startswith("已发送"):
            msg["X-Unsent"] = "1"   # 双击用 Outlook 打开时是可直接发送的新邮件
            fn = os.path.join(OUTBOX, f"{dt.datetime.now():%Y%m%d_%H%M%S}_{m['owner']}.eml")
            with open(fn, "wb") as f:
                f.write(bytes(msg))
        result.append({"owner": m["owner"], "to": m["to"], "cc": m["cc"], "count": m["count"], "status": status})
    if smtp:
        try:
            smtp.quit()
        except Exception:  # noqa
            pass
    log(con, operator, "超期邮件", detail={"结果": "；".join(f"{r['owner']} {r['count']}件 {r['status']}" for r in result) or "无超期件"})
    con.commit()
    return result


@app.post("/api/mail/preview")
def api_mail_preview():
    return jsonify(mails=build_mails(db(), load_cfg()))


@app.post("/api/mail/run")
def api_mail_run():
    return jsonify(result=send_mails(db(), load_cfg(), request.json.get("operator") or "手动"))


# ---- 没有邮件服务器时：在本机 Outlook 里生成待发送邮件，人工点「发送」
def _outlook_exe():
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE") as k:
                    p = winreg.QueryValue(k, None)
                    if p and os.path.exists(p.strip('"')):
                        return p.strip('"')
            except OSError:
                pass
    except ImportError:
        pass
    return None


def _open_mail_file(fn):
    import subprocess
    if os.name == "nt":
        exe = _outlook_exe()
        if exe:
            subprocess.Popen([exe, "/eml", fn])
        else:
            os.startfile(fn)   # noqa  按系统默认的邮件程序打开
    elif sys.platform == "darwin":
        subprocess.Popen(["open", fn])
    else:
        subprocess.Popen(["xdg-open", fn])


@app.get("/api/mail/status")
def api_mail_status():
    cfg = load_cfg()
    mails = build_mails(db(), cfg)
    return jsonify(date=today().isoformat(), owners=len(mails), count=sum(m["count"] for m in mails),
                   smtp=bool(cfg.get("smtp_host")), sent=cfg.get("mail_sent_date") == today().isoformat())


@app.post("/api/mail/drafts")
def api_mail_drafts():
    """把今天的超期提醒逐封生成为待发送邮件（.eml，带 X-Unsent），并在本机用 Outlook 打开。"""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="只能在运行看板的电脑上生成邮件"), 403
    b = request.json or {}
    con = db()
    cfg = load_cfg()
    mails = build_mails(con, cfg)
    if not mails:
        return jsonify(result=[])
    folder = os.path.join(OUTBOX, f"待发送_{today():%Y%m%d}")
    os.makedirs(folder, exist_ok=True)
    result = []
    for m in mails:
        msg = EmailMessage()
        msg["Subject"] = m["subject"]
        msg["To"] = m["to"] or ""
        if m["cc"]:
            msg["Cc"] = m["cc"]
        msg["X-Unsent"] = "1"
        msg.set_content(m["body"])
        msg.add_alternative(m["html"], subtype="html")
        safe = re.sub(r'[\\/:*?"<>|]', "_", m["owner"])
        fn = os.path.join(folder, f"{safe}.eml")
        with open(fn, "wb") as f:
            f.write(bytes(msg))
        status = "已在 Outlook 打开，请检查后点「发送」"
        if not m["to"]:
            status = "该负责人没有登记邮箱，已打开，请手动填写收件人"
        try:
            _open_mail_file(fn)
        except Exception as ex:  # noqa
            status = f"没能自动打开（{ex}），请到数据文件夹 outbox 里双击打开"
        result.append({"owner": m["owner"], "to": m["to"], "cc": m["cc"], "count": m["count"], "status": status})
    log(con, b.get("operator") or "手动", "生成超期邮件",
        detail={"结果": "；".join(f"{r['owner']} {r['count']}件" for r in result), "位置": folder})
    con.commit()
    return jsonify(result=result, folder=folder)


@app.post("/api/mail/sent")
def api_mail_sent():
    b = request.json or {}
    con = db()
    cfg = load_cfg()
    cfg["mail_sent_date"] = today().isoformat()
    save_cfg(cfg)
    st = build_mails(con, cfg)
    log(con, b.get("operator") or "手动", "超期邮件已发送",
        detail={"方式": "Outlook 手动发送", "内容": "；".join(f"{m['owner']} {m['count']}件" for m in st) or "无超期件"})
    con.commit()
    return jsonify(ok=True)


def daily_backup():
    """每天备份一次数据库到数据文件夹的 backup，保留最近 30 份。"""
    bdir = os.path.join(DATA, "backup")
    os.makedirs(bdir, exist_ok=True)
    fn = os.path.join(bdir, f"warehouse_{dt.date.today():%Y%m%d}.db")
    if os.path.exists(fn) or not os.path.exists(DB_PATH):
        return
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(fn)
    src.backup(dst)
    src.close()
    dst.close()
    olds = sorted(f for f in os.listdir(bdir) if f.startswith("warehouse_"))
    for f in olds[:-30]:
        os.remove(os.path.join(bdir, f))


def scheduler():
    while True:
        if load_cfg().get("role") == "terminal":   # 现场终端：数据以主机为准，不备份、不发邮件
            time.sleep(60)
            continue
        try:
            daily_backup()
        except Exception as ex:  # noqa
            print("备份出错：", ex)
        try:
            cfg = load_cfg()
            nw = dt.datetime.now()
            if cfg.get("mail_enabled") and cfg.get("last_mail_date") != nw.date().isoformat() \
                    and nw.strftime("%H:%M") >= cfg.get("mail_time", "08:30"):
                con = connect()
                send_mails(con, cfg)
                con.close()
                cfg["last_mail_date"] = nw.date().isoformat()
                save_cfg(cfg)
        except Exception as ex:  # noqa
            print("定时邮件出错：", ex)
        time.sleep(60)


def mark_misregistered():
    """以前库位码可能被当成产品登记了（编号是 A1-1-3 这样的）。启动时把仍在库的这类记录标为「误登记」：
    记录保留、不删除，但不再算库存，也不进统计。操作日志里逐条记一笔。"""
    con = connect()
    bad = [r["uid"] for r in con.execute("SELECT uid FROM items WHERE status='在库'")
           if LOC_LIKE_RE.match(clean_code(r["uid"]).upper())]
    for uid in bad:
        con.execute("UPDATE items SET status=?, out_reason=?, updated_at=? WHERE uid=?",
                    (BAD_STATUS, "库位码被当成产品登记，已自动排除", now_str(), uid))
        log(con, f"系统(v{VERSION} 检查)", "标记误登记", uid, detail={"说明": "这是库位码，不是产品，已从库存中排除"})
    con.commit()
    con.close()
    if bad:
        print(f"{now_str()} 已把 {len(bad)} 条库位码误登记的记录标为「{BAD_STATUS}」：{', '.join(bad)}")


# init_db() / mark_misregistered() 改在启动时（迁移完旧数据之后）调用


# ---------------------------------------------------------------- 数据迁移 / 升级备份
def _is_board_data(d):
    """是不是看板的数据文件夹：里面有 warehouse.db，上一级有 app.py。"""
    return os.path.isfile(os.path.join(d, "warehouse.db")) and os.path.isfile(os.path.join(os.path.dirname(d), "app.py"))


def find_old_data(old_base=None):
    """找 v1.1.5 及以前放在程序文件夹里的数据。优先：后台正在运行的那个版本 > 本程序文件夹 > 附近找到的最新一份。"""
    import glob
    first = []
    if old_base:
        first.append(os.path.join(old_base, "data"))
    first.append(OLD_DATA)
    for d in first:
        if _is_board_data(d):
            return d
    home = os.path.expanduser("~")
    # 程序文件夹的上一级、上两级（新旧版本常解压在同一个地方，例如 桌面\v1.1.5\售后仓库管理看板 和 桌面\v1.1.6\…）
    roots = [(os.path.dirname(BASE), 2), (os.path.dirname(os.path.dirname(BASE)), 3), (home, 1)]
    if os.name == "nt":   # Mac 上读桌面、文稿会弹隐私授权，只在 Windows 上找
        roots += [(os.path.join(home, x), 3) for x in ("Desktop", "Downloads", "Documents", "桌面", "下载", "文档")]
        od = os.environ.get("OneDrive")
        if od:
            roots += [(os.path.join(od, x), 3) for x in ("Desktop", "Documents", "桌面", "文档")]
    found = set()
    for root, depth in roots:
        if not os.path.isdir(root):
            continue
        for k in range(1, depth + 1):
            pat = os.path.join(glob.escape(root), *(["*"] * k), "data", "warehouse.db")
            try:
                for f in glob.glob(pat):
                    d = os.path.dirname(f)
                    if os.path.normcase(os.path.abspath(d)) != os.path.normcase(DATA) and _is_board_data(d):
                        found.add(os.path.abspath(d))
            except OSError:
                pass
    if not found:
        return None
    return max(found, key=lambda d: os.path.getmtime(os.path.join(d, "warehouse.db")))


def migrate_data(src):
    """把旧数据整个复制到新的数据文件夹（只复制，原文件夹不动），在原文件夹留一个说明。"""
    import shutil
    os.makedirs(DATA, exist_ok=True)
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(DATA, name)
        if name in ("warehouse.db", "warehouse.db-journal", "数据已迁移到新位置.txt"):
            continue
        try:
            if os.path.isdir(s):
                shutil.copytree(s, d, dirs_exist_ok=True)
            else:
                shutil.copy2(s, d)
        except OSError as e:
            print(f"{now_str()} 复制 {s} 失败：{e}")
    a, b = sqlite3.connect(os.path.join(src, "warehouse.db")), sqlite3.connect(DB_PATH)
    a.backup(b)
    a.close()
    b.close()
    try:
        with open(os.path.join(src, "数据已迁移到新位置.txt"), "w", encoding="utf-8") as f:
            f.write(f"{now_str()} 售后仓库管理看板 v{VERSION} 已把这里的数据复制到：\n{DATA}\n\n"
                    "以后看板使用新位置的数据。这个文件夹里的数据不再更新，确认新版本数据正常后，可以删除旧的程序文件夹。\n"
                    "请不要再打开旧版本的程序，否则会用到这里的旧数据。\n")
    except OSError:
        pass
    print(f"{now_str()} 已把旧数据从 {src} 复制到 {DATA}")


def upgrade_backup():
    """换版本后第一次启动：先把数据库备份一份（backup/upgrade_before_v版本_时间.db，不会被自动清理）。"""
    cfg = load_cfg()
    if cfg.get("data_version") == VERSION:
        return
    if os.path.exists(DB_PATH):
        bdir = os.path.join(DATA, "backup")
        os.makedirs(bdir, exist_ok=True)
        fn = os.path.join(bdir, f"upgrade_before_v{VERSION}_{dt.datetime.now():%Y%m%d_%H%M%S}.db")
        a, b = sqlite3.connect(DB_PATH), sqlite3.connect(fn)
        a.backup(b)
        a.close()
        b.close()
        print(f"{now_str()} 升级到 v{VERSION}，已备份数据库：{fn}")
    cfg["data_version"] = VERSION
    save_cfg(cfg)


def running_base(port):
    """后台在跑的看板所在的程序文件夹（旧版没有 /api/ping 时返回 None）。"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read().decode("utf-8")).get("base")
    except Exception:  # noqa
        return None


def prepare_data(old_base=None):
    src = None
    if not os.path.exists(DB_PATH):
        src = find_old_data(old_base)
        if src:
            migrate_data(src)
    upgrade_backup()
    init_db()
    mark_misregistered()
    if src:
        con = connect()
        log(con, f"系统(v{VERSION} 升级)", "数据迁移", detail={"来源": src, "新位置": DATA})
        con.commit()
        con.close()
    return src

# ---------------------------------------------------------------- 标签打印
LABEL_FIELDS = ["dept", "lot", "part", "qty", "customer", "vehicle", "complaint", "prod_date",
                "repair_date", "oem_owner", "person", "label_date", "remark", "category"]


def new_uid(con):
    """编号规则与现有 APP 一致：打印时间 yyMMddHHmmss + 3 位毫秒，保证不重复。"""
    forced = getattr(OPCTX, "uids", None)
    if forced:                       # 主机执行终端操作单：沿用终端打印时的编号
        return forced.pop(0)
    while True:
        t = dt.datetime.now()
        uid = t.strftime("%y%m%d%H%M%S") + f"{t.microsecond // 1000:03d}"
        if not con.execute("SELECT 1 FROM labels WHERE uid=? UNION SELECT 1 FROM items WHERE uid=?",
                           (uid, uid)).fetchone():
            if getattr(OPCTX, "record", None) is not None:
                OPCTX.record.append(uid)
            return uid
        time.sleep(0.002)


def seg(v):
    return clean_code(str(v if v is not None else "")).replace("#", " ")


@app.post("/api/labels")
def api_label_new():
    """生成产品标签：分配编号，二维码内容 = 部门#LOT#部品#数量#编号（与 APP 标签相同，扫码枪只需输出英文和数字）；
    客户、车型等中文信息存在本平台，扫码入库时按编号自动带出。"""
    b = request.json or {}
    copies = max(1, min(int(b.get("copies") or 1), 200))
    data = {k: (str(b.get(k)).strip() if b.get(k) is not None else "") for k in LABEL_FIELDS}
    if not data["part"]:
        return jsonify(error="请填写部品"), 400
    try:
        data["qty"] = max(1, int(data["qty"] or 1))
    except ValueError:
        return jsonify(error="数量必须是数字"), 400
    con = db()
    out = []
    for _ in range(copies):
        uid = new_uid(con)
        code = "#".join([seg(data["dept"]) or seg(load_cfg().get("dept_code")) or "QA", seg(data["lot"]), seg(data["part"]), str(data["qty"]), uid])
        con.execute("INSERT INTO labels(uid,code,data,operator,created_at) VALUES(?,?,?,?,?)",
                    (uid, code, json.dumps(data, ensure_ascii=False), b.get("operator"), now_str()))
        out.append({"uid": uid, "code": code})
    log(con, b.get("operator"), "打印标签", out[0]["uid"], None, None,
        {"份数": copies, "部品": data["part"], "类别": data["category"], "客户": data["customer"], "车型": data["vehicle"]})
    con.commit()
    return jsonify(labels=out, data=data)


@app.get("/api/labels/<path:uid>")
def api_label_get(uid):
    """补打：已入库物品按物品信息，未入库的按打印记录。"""
    con = db()
    it = get_item(con, uid)
    lab = con.execute("SELECT * FROM labels WHERE uid=?", (uid,)).fetchone()
    data = json.loads(lab["data"]) if lab else {}
    if it:
        for k in LABEL_FIELDS:
            if it.get(k) not in (None, ""):
                data[k] = it[k]
        code = it.get("raw_code") or ""
        if parse_code(code).get("format") != "v1":
            code = "#".join([seg(it.get("dept")) or seg(load_cfg().get("dept_code")) or "QA", seg(it.get("lot")), seg(it.get("part")),
                             str(it.get("qty") or 1), uid])
    elif lab:
        code = lab["code"]
    else:
        return jsonify(error=f"找不到编号 {uid}"), 404
    if not data.get("label_date"):
        m = re.match(r"^(\d{2})(\d{2})(\d{2})", uid)
        data["label_date"] = f"20{m[1]}-{m[2]}-{m[3]}" if m else ""
    return jsonify(uid=uid, code=code, data=data)


# ---------------------------------------------------------------- 分析跟踪（出库后拆解分析）
ANALYSIS_REASONS = ("拆解分析", "内部分析领用", "送供应商分析", "送实验室")   # 含这些字样的出库自动进入分析跟踪
ANA_STATUS = ("待分析", "已完成")
ANA_RESULTS = ("良好", "不良")
ANA_CN = {"status": "分析状态", "result": "分析结果", "problem": "问题记录", "report_no": "报告号",
          "analyst": "分析人", "done_date": "完成日期"}
ANA_HEAD = ["分析状态", "唯一编号", "部品", "客户", "车型", "数量", "抱怨内容", "出库日期", "出库原因",
            "分析结果", "问题记录", "报告号", "分析人", "完成日期"]


def _ana_list(con, status=None, q=None):
    sql = """SELECT a.*, i.part, i.customer, i.vehicle, i.qty, i.complaint, i.out_date, i.out_reason, i.status AS item_status,
                    i.lot, i.dept FROM analysis a JOIN items i ON i.uid=a.uid"""
    cond, args = [], []
    if status and status != "全部":
        cond.append("a.status=?"); args.append(status)
    if q:
        like = f"%{q.strip()}%"
        cond.append("(a.uid LIKE ? OR i.part LIKE ? OR i.customer LIKE ? OR i.vehicle LIKE ? OR a.problem LIKE ? "
                    "OR a.report_no LIKE ? OR a.result LIKE ? OR a.analyst LIKE ?)")
        args += [like] * 8
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY CASE a.status WHEN '待分析' THEN 0 ELSE 1 END, IFNULL(a.done_date,'') DESC, i.out_date DESC"
    return [dict(r) for r in con.execute(sql, args)]


def _ana_rows(rows):
    return [[r["status"], r["uid"], r["part"], r["customer"], r["vehicle"], r.get("out_qty") or r["qty"], r["complaint"],
             r["out_date"], r["out_reason"], r["result"], r["problem"], r["report_no"], r["analyst"],
             r["done_date"]] for r in rows]


@app.get("/api/analysis")
def api_analysis():
    con = db()
    rows = _ana_list(con, request.args.get("status"), request.args.get("q"))
    allr = _ana_list(con)
    ym = today().strftime("%Y-%m")
    done_m = [r for r in allr if r["status"] == "已完成" and (r["done_date"] or "").startswith(ym)]
    bad_m = [r for r in done_m if r["result"] == "不良"]
    stats = {"pending": sum(r["status"] == "待分析" for r in allr),
             "done_month": len(done_m), "bad_month": len(bad_m),
             "bad_rate": round(len(bad_m) / len(done_m) * 100, 1) if done_m else None,
             "total": len(allr)}
    problems = [r[0] for r in con.execute(
        "SELECT problem, COUNT(*) c FROM analysis WHERE IFNULL(problem,'')<>'' GROUP BY problem ORDER BY c DESC LIMIT 50")]
    return jsonify(rows=rows, stats=stats, problems=problems, results=ANA_RESULTS, statuses=ANA_STATUS)


@app.get("/api/analysis/<path:uid>")
def api_analysis_get(uid):
    con = db()
    it = get_item(con, uid)
    if not it:
        return jsonify(error=f"找不到编号 {uid}"), 404
    a = con.execute("SELECT * FROM analysis WHERE uid=?", (uid,)).fetchone()
    return jsonify(item=it, analysis=dict(a) if a else None)


@app.post("/api/analysis/<path:uid>")
def api_analysis_set(uid):
    """登记分析结果：只填 结果（良好 / 不良）、问题（不良时必填）、报告号；分析人 = 操作人，日期 = 当天，自动记录。"""
    b = request.json or {}
    con = db()
    it = get_item(con, uid)
    if not it:
        return jsonify(error=f"找不到编号 {uid}"), 404
    old = con.execute("SELECT * FROM analysis WHERE uid=?", (uid,)).fetchone()
    if not old and it["status"] == "在库":
        return jsonify(error="该件还在库里。拆解分析在出库后进行，请先扫码出库，去向选「拆解分析」。"), 400
    result = (b.get("result") or "").strip()
    problem = (b.get("problem") or "").strip()
    report_no = (b.get("report_no") or "").strip()
    if result not in ANA_RESULTS:
        return jsonify(error="请选择结果：良好 或 不良"), 400
    if result == "不良" and not problem:
        return jsonify(error="结果为不良，请填写问题"), 400
    if not report_no:
        return jsonify(error="请填写报告号"), 400
    if result == "良好" and not problem:
        problem = "无异常"
    operator = b.get("operator") or ""
    new = {"status": "已完成", "result": result, "problem": problem, "report_no": report_no,
           "analyst": (old["analyst"] if old and old["analyst"] else operator),
           "done_date": (old["done_date"] if old and old["done_date"] else today().isoformat())}
    if old:
        diff = {ANA_CN[k]: {"前": old[k] or "", "后": new[k]} for k in new if (old[k] or "") != new[k]}
        con.execute(f"UPDATE analysis SET {','.join(k + '=?' for k in new)},updated_at=? WHERE uid=?",
                    list(new.values()) + [now_str(), uid])
    else:
        diff = {ANA_CN[k]: v for k, v in new.items()}
        con.execute(f"INSERT INTO analysis(uid,{','.join(new)},out_qty,created_at,updated_at) VALUES(?,{','.join('?' * len(new))},?,?,?)",
                    [uid] + list(new.values()) + [it["qty"], now_str(), now_str()])
    if diff:
        log(con, operator, "分析登记", uid, None, None, diff)
    con.commit()
    return jsonify(analysis=dict(con.execute("SELECT * FROM analysis WHERE uid=?", (uid,)).fetchone()))


# ---------------------------------------------------------------- 公司 logo
LOGO_PATH = os.path.join(DATA, "logo.png")


@app.get("/api/logo")
def api_logo():
    if os.path.exists(LOGO_PATH):
        r = send_file(LOGO_PATH, mimetype="image/png")
        r.headers["Cache-Control"] = "no-cache"
        return r
    if os.path.exists(os.path.join(BASE, "static", "logo.png")):   # 安装包自带的默认 logo
        return send_from_directory(os.path.join(BASE, "static"), "logo.png")
    return send_from_directory(os.path.join(BASE, "static"), "icon.png")


@app.post("/api/logo")
def api_logo_set():
    f = request.files.get("file")
    if not f:
        return jsonify(error="没有收到图片"), 400
    head = f.read(8)
    if head != b"\x89PNG\r\n\x1a\n":
        return jsonify(error="请选择 PNG 格式的图片"), 400
    f.seek(0)
    f.save(LOGO_PATH)
    return jsonify(ok=True)


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(BASE, "static"), "icon.ico")


@app.post("/api/shutdown")
def api_shutdown():
    log(db(), (request.json or {}).get("operator"), "关闭平台")
    db().commit()
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return jsonify(ok=True)


# ---------------------------------------------------------------- 多台电脑共用（v1.2）
# 主机（大屏那台）是唯一写数据库的电脑。现场终端（带扫码枪的笔记本）上的每次登记，先在本机照常执行，
# 同时记一张「操作单」交到共享文件夹；主机按扫码时间顺序用同一套程序再执行一遍，并定时把最新数据
# 发布到共享文件夹。终端拿到最新数据后，再补上自己还没被主机录入的操作单。
import glob
import shutil
import socket
import uuid

SYNC_INTERVAL = float(os.environ.get("SYNC_INTERVAL", 15))
SYNC_LOCK = threading.RLock()
SYNC_STATE = {"ok": None, "msg": "", "last": "", "snap_file": "", "published": "", "heartbeat": "",
              "host": "", "pub_mtime": None, "pub_file": "", "rebuild": True}
# 终端上要交给主机的操作；其余写操作在终端上不允许（设置、库区、删除、邮件等只能在主机上做）
FORWARD = [("POST", re.compile(r"^/api/items$")), ("PUT", re.compile(r"^/api/items/.+$")),
           ("POST", re.compile(r"^/api/items/.+/(move|out|relabel|extend)$")),
           ("POST", re.compile(r"^/api/locations/ensure$")), ("POST", re.compile(r"^/api/labels$")),
           ("POST", re.compile(r"^/api/analysis/.+$"))]
TERMINAL_LOCAL = re.compile(r"^/api/(scan|label_offset|open_data|shutdown|mail/preview|sync/.*)$")
for _d in ("outbox", "sent", "done"):
    os.makedirs(os.path.join(SYNC, _d), exist_ok=True)


def op_name(method, path):
    """操作单 -> 中文说明，例如「出库 261209…」。"""
    m = re.match(r"^/api/items/(.+?)(?:/(move|out|relabel|extend))?$", path)
    if path == "/api/items":
        return "入库"
    if m:
        return {"move": "上架 / 移库", "out": "出库", "relabel": "换标签", "extend": "延期",
                None: "修改信息"}[m.group(2)] + " " + m.group(1)
    if path == "/api/labels":
        return "打印标签"
    if path == "/api/locations/ensure":
        return "新增库位"
    if path.startswith("/api/analysis/"):
        return "登记分析结果 " + path.rsplit("/", 1)[-1]
    return path


def terminal_id(cfg=None):
    cfg = cfg or load_cfg()
    return (cfg.get("terminal_id") or socket.gethostname() or "终端").strip()


def _safe(name):
    return re.sub(r'[\\/:*?"<>|\s]', "_", name)


def _atomic_copy(src, dst):
    """先复制成 .part 再改名，别的电脑不会读到只写了一半的文件。"""
    part = dst + ".part"
    shutil.copyfile(src, part)
    for i in range(5):
        try:
            os.replace(part, dst)
            return
        except OSError:
            if i == 4:
                raise
            time.sleep(0.4)


def _atomic_write_json(obj, dst):
    part = dst + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    for i in range(5):
        try:
            os.replace(part, dst)
            return
        except OSError:
            if i == 4:
                raise
            time.sleep(0.4)


@app.before_request
def _sync_gate():
    if not request.path.startswith("/api/") or getattr(OPCTX, "replay", False):
        return None
    if load_cfg().get("role") != "terminal":
        return None
    SYNC_LOCK.acquire()            # 终端：换数据时不处理请求
    g.sync_locked = True
    if request.method in ("GET", "HEAD"):
        return None
    if any(m == request.method and rx.match(request.path) for m, rx in FORWARD):
        OPCTX.time = dt.datetime.now()
        OPCTX.record = []
        g.op = {"method": request.method, "path": request.path, "body": request.get_json(silent=True) or {}}
        return None
    if TERMINAL_LOCAL.match(request.path):
        return None
    return jsonify(error="这台电脑是现场终端：设置、库区、删除、发邮件等只能在主机（大屏那台）上操作"), 403


@app.after_request
def _sync_record(resp):
    op = g.pop("op", None)
    if op and resp.status_code == 200:
        t = OPCTX.time
        tid = terminal_id()
        op.update(id=f"{t:%Y%m%d%H%M%S%f}_{_safe(tid)}_{uuid.uuid4().hex[:6]}", terminal=tid,
                  time=t.isoformat(timespec="microseconds"), uids=list(OPCTX.record or []), version=VERSION)
        _atomic_write_json(op, os.path.join(SYNC, "outbox", op["id"] + ".json"))
    return resp


@app.teardown_request
def _sync_release(_):
    if not getattr(OPCTX, "replay", False):
        OPCTX.time = None
        OPCTX.record = None
    if g.pop("sync_locked", False):
        con = g.pop("db", None)     # 先关掉数据库连接再放开：Windows 上文件被打开时不能替换
        if con:
            con.close()
        SYNC_LOCK.release()


def apply_op(op, mark_terminal=True):
    """按操作单再执行一次（主机录入，或终端在新数据上补做）。返回 (HTTP 状态码, 出错原因)。"""
    body = dict(op.get("body") or {})
    if mark_terminal and body.get("operator"):
        body["operator"] = f"{body['operator']}（{op.get('terminal')}）"
    OPCTX.replay, OPCTX.time = True, dt.datetime.fromisoformat(op["time"])
    OPCTX.uids, OPCTX.record = list(op.get("uids") or []), None
    try:
        r = app.test_client().open(op["path"], method=op["method"], json=body)
        return r.status_code, ((r.get_json(silent=True) or {}).get("error") or "") if r.status_code != 200 else ""
    except Exception as ex:  # noqa
        return 500, f"程序出错：{ex}"
    finally:
        OPCTX.replay, OPCTX.time, OPCTX.uids = False, None, None


def _load_ops(paths):
    ops = []
    for f in paths:
        try:
            with open(f, encoding="utf-8") as fh:
                op = json.load(fh)
            ops.append((op["time"], op["id"], f, op))
        except (OSError, ValueError, KeyError):
            pass
    return sorted(ops)


def _host_cfg_public(cfg):
    return {k: v for k, v in cfg.items() if k not in LOCAL_KEYS}


def host_cycle(cfg):
    share = cfg["share_dir"]
    inbox, snapdir = os.path.join(share, "inbox"), os.path.join(share, "snapshot")
    os.makedirs(inbox, exist_ok=True)
    os.makedirs(snapdir, exist_ok=True)
    # 共享文件夹里如果有另一台主机在工作，停下来，免得两台主机各录一半
    latest = os.path.join(snapdir, "latest.json")
    me = socket.gethostname()
    if os.path.exists(latest):
        try:
            with open(latest, encoding="utf-8") as f:
                lt = json.load(f)
            hb = dt.datetime.fromisoformat(lt.get("heartbeat_iso", "2000-01-01T00:00:00"))
            if lt.get("host") != me and (dt.datetime.now() - hb).total_seconds() < 120 and lt.get("data") != DATA:
                raise RuntimeError(f"共享文件夹里已有另一台主机（{lt.get('host')}）在工作，本机暂停同步。只能有一台主机")
        except (OSError, ValueError):
            pass
    con = connect()
    try:
        for _t, oid, f, op in _load_ops(glob.glob(os.path.join(inbox, "*", "*.json"))):
            if not con.execute("SELECT 1 FROM applied_ops WHERE id=?", (oid,)).fetchone():
                code, msg = apply_op(op)
                st = "ok" if code == 200 else "failed"
                con.execute("INSERT INTO applied_ops VALUES(?,?,?,?,?,?,?,?,?)",
                            (oid, op.get("terminal"), op["time"][:19].replace("T", " "), op["method"], op["path"],
                             (op.get("body") or {}).get("operator"), st, msg, now_str()))
                if st == "failed":
                    log(con, f"系统(同步)", "终端操作未执行", detail={
                        "终端": op.get("terminal"), "操作人": (op.get("body") or {}).get("operator"),
                        "操作": op_name(op["method"], op["path"]), "扫码时间": op["time"][:19].replace("T", " "), "原因": msg})
                con.commit()
            dst = os.path.join(share, "done", _safe(op.get("terminal") or "终端"), op["time"][:7])
            try:
                os.makedirs(dst, exist_ok=True)
                shutil.move(f, os.path.join(dst, os.path.basename(f)))
            except OSError:
                pass     # 下次再挪；已录入的不会重复执行
    finally:
        con.close()
    # 发布最新数据（数据库有变化才重新复制）
    mt = os.path.getmtime(DB_PATH)
    if mt != SYNC_STATE["pub_mtime"] or not SYNC_STATE["pub_file"] \
            or not os.path.exists(os.path.join(snapdir, SYNC_STATE["pub_file"])):
        tmp = os.path.join(SYNC, "publish.db")
        src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(tmp)
        src.backup(dst)
        src.close()
        dst.close()
        name = f"snap_{dt.datetime.now():%Y%m%d_%H%M%S_%f}.db"
        _atomic_copy(tmp, os.path.join(snapdir, name))
        SYNC_STATE.update(pub_mtime=mt, pub_file=name, published=now_str())
    _atomic_write_json({"file": SYNC_STATE["pub_file"], "published": SYNC_STATE["published"],
                        "heartbeat": now_str(), "heartbeat_iso": dt.datetime.now().isoformat(timespec="seconds"),
                        "host": me, "data": DATA, "version": VERSION, "cfg": _host_cfg_public(cfg)}, latest)
    # 清理 10 分钟前的旧副本（正在被读的删不掉就下次再删）
    for f in glob.glob(os.path.join(snapdir, "snap_*.db")):
        if os.path.basename(f) != SYNC_STATE["pub_file"] and time.time() - os.path.getmtime(f) > 600:
            try:
                os.remove(f)
            except OSError:
                pass
    SYNC_STATE.update(heartbeat=now_str(), host=me)


def pending_ops():
    """终端上还没被主机录入的操作单（未上传 + 已上传未录入）。"""
    return _load_ops(glob.glob(os.path.join(SYNC, "outbox", "*.json")) + glob.glob(os.path.join(SYNC, "sent", "*.json")))


def rebuild_terminal_db():
    """终端：用主机发布的最新数据替换本机数据，再补做自己还没被主机录入的操作。"""
    snap = os.path.join(SYNC, "snapshot.db")
    if not os.path.exists(snap):
        return
    with SYNC_LOCK:
        shutil.copyfile(snap, DB_PATH)
        init_db()
        con = connect()
        applied = {r[0] for r in con.execute("SELECT id FROM applied_ops")}
        con.close()
        for _t, oid, f, op in pending_ops():
            if oid in applied:
                if os.sep + "sent" + os.sep in f:
                    try:
                        shutil.move(f, os.path.join(SYNC, "done", os.path.basename(f)))
                    except OSError:
                        pass
                continue
            apply_op(op, mark_terminal=False)


def terminal_cycle(cfg):
    share = cfg["share_dir"]
    tid = terminal_id(cfg)
    # 1) 交操作单
    box = os.path.join(share, "inbox", _safe(tid))
    os.makedirs(box, exist_ok=True)
    for _t, oid, f, op in _load_ops(glob.glob(os.path.join(SYNC, "outbox", "*.json"))):
        _atomic_copy(f, os.path.join(box, os.path.basename(f)))
        shutil.move(f, os.path.join(SYNC, "sent", os.path.basename(f)))
    # 2) 取最新数据
    latest = os.path.join(share, "snapshot", "latest.json")
    if not os.path.exists(latest):
        raise RuntimeError("共享文件夹里还没有主机发布的数据：请先在主机上把本机角色设为「主机」")
    with open(latest, encoding="utf-8") as f:
        lt = json.load(f)
    SYNC_STATE.update(published=lt.get("published", ""), heartbeat=lt.get("heartbeat", ""), host=lt.get("host", ""),
                      heartbeat_iso=lt.get("heartbeat_iso", ""))
    hc = lt.get("cfg") or {}
    old = None
    if os.path.exists(HOST_CFG):
        with open(HOST_CFG, encoding="utf-8") as f:
            old = f.read()
    new = json.dumps(hc, ensure_ascii=False, indent=1)
    if new != old:
        with open(HOST_CFG, "w", encoding="utf-8") as f:
            f.write(new)
    if lt.get("file") and (lt["file"] != SYNC_STATE["snap_file"] or SYNC_STATE["rebuild"]):
        _atomic_copy(os.path.join(share, "snapshot", lt["file"]), os.path.join(SYNC, "snapshot.db"))
        rebuild_terminal_db()
        SYNC_STATE.update(snap_file=lt["file"], rebuild=False)


def sync_loop():
    while True:
        cfg = load_cfg()
        role = cfg.get("role")
        if role in ("host", "terminal"):
            try:
                if not cfg.get("share_dir") or not os.path.isdir(cfg["share_dir"]):
                    raise RuntimeError("打不开共享文件夹：" + (cfg.get("share_dir") or "（未填写）"))
                (host_cycle if role == "host" else terminal_cycle)(cfg)
                SYNC_STATE.update(ok=True, msg="")
            except Exception as ex:  # noqa
                SYNC_STATE.update(ok=False, msg=str(ex))
            SYNC_STATE["last"] = now_str()
        time.sleep(SYNC_INTERVAL)


@app.get("/api/sync/status")
def api_sync_status():
    cfg = load_cfg()
    role = cfg.get("role") or ""
    con = db()
    out = {"role": role, "share_dir": cfg.get("share_dir", ""), "terminal_id": terminal_id(cfg),
           "computer": socket.gethostname(), "ok": SYNC_STATE["ok"], "msg": SYNC_STATE["msg"],
           "last": SYNC_STATE["last"], "published": SYNC_STATE["published"], "heartbeat": SYNC_STATE["heartbeat"],
           "host": SYNC_STATE["host"]}
    since = (dt.datetime.now() - dt.timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    q = "SELECT * FROM applied_ops WHERE status='failed' AND applied_at>=?"
    args = [since]
    if role == "terminal":
        q += " AND terminal=?"
        args.append(terminal_id(cfg))
        out["pending"] = len(pending_ops()) - len([1 for _t, oid, _f, _o in pending_ops()
                                                   if con.execute("SELECT 1 FROM applied_ops WHERE id=?", (oid,)).fetchone()])
        out["unsent"] = len(glob.glob(os.path.join(SYNC, "outbox", "*.json")))
        try:   # 主机多久没更新了（主机关机或没开看板时，操作单先放在共享文件夹里等它）
            out["host_age"] = int((dt.datetime.now() - dt.datetime.fromisoformat(SYNC_STATE.get("heartbeat_iso"))).total_seconds())
        except (TypeError, ValueError):
            out["host_age"] = None
    else:
        out["today_ops"] = con.execute("SELECT COUNT(*) FROM applied_ops WHERE applied_at>=?",
                                       (dt.date.today().isoformat(),)).fetchone()[0]
    out["failed"] = [dict(r, op=op_name(r["method"], r["path"])) for r in con.execute(q + " ORDER BY op_time DESC LIMIT 50", args)]
    return jsonify(out)


@app.post("/api/sync/config")
def api_sync_config():
    b = request.json or {}
    role = b.get("role") or ""
    share = (b.get("share_dir") or "").strip().strip('"')
    tid = (b.get("terminal_id") or "").strip()
    if role not in ("", "host", "terminal"):
        return jsonify(error="角色不对"), 400
    if role and not os.path.isdir(share):
        return jsonify(error=f"打不开这个共享文件夹，请检查路径，并确认这台电脑能在资源管理器里打开它：{share}"), 400
    if role == "host":
        lt_path = os.path.join(share, "snapshot", "latest.json")
        try:
            with open(lt_path, encoding="utf-8") as f:
                lt = json.load(f)
            hb = dt.datetime.fromisoformat(lt.get("heartbeat_iso", "2000-01-01T00:00:00"))
            if lt.get("host") != socket.gethostname() and (dt.datetime.now() - hb).total_seconds() < 120:
                return jsonify(error=f"共享文件夹里已有另一台主机（{lt.get('host')}）在工作。只能有一台主机，这台请选「现场终端」"), 400
        except (OSError, ValueError):
            pass
    cfg = load_cfg()
    old_role = cfg.get("role") or ""
    con = db()
    if role == "terminal" and old_role != "terminal" and os.path.exists(DB_PATH):
        # 本机原来的数据先备份：设为终端后，本机数据会被主机的数据替换
        bdir = os.path.join(DATA, "backup")
        os.makedirs(bdir, exist_ok=True)
        fn = os.path.join(bdir, f"before_terminal_{dt.datetime.now():%Y%m%d_%H%M%S}.db")
        dst = sqlite3.connect(fn)
        con.backup(dst)
        dst.close()
    raw = {}
    if os.path.exists(CFG_PATH):                  # 只改这三项，不把主机的设置写进本机
        with open(CFG_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    raw.update(role=role, share_dir=share, terminal_id=tid)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    if role != "terminal" or old_role != "terminal":
        SYNC_STATE.update(rebuild=True, snap_file="", pub_file="", pub_mtime=None, ok=None, msg="")
    if old_role != "terminal":
        log(con, b.get("operator"), "多机设置", detail={"角色": {"": "单机", "host": "主机", "terminal": "现场终端"}[role],
                                                    "共享文件夹": share, "终端名称": tid})
        con.commit()
    return jsonify(ok=True, role=role)


def open_ui(url):
    """优先用 Edge / Chrome 的"应用窗口"打开（没有地址栏，像独立软件），没有就用默认浏览器。"""
    import shutil
    import subprocess
    import sys
    import webbrowser
    cands = []
    if sys.platform.startswith("win"):
        pf = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        for base in pf:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    elif sys.platform == "darwin":
        cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    else:
        cands += [shutil.which("google-chrome") or "", shutil.which("chromium") or ""]
    for exe in cands:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--start-maximized"])   # 无地址栏窗口，铺满屏幕
                return
            except OSError:
                pass
    webbrowser.open(url)


def already_running(port):
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa
        return False


def running_is_me(port):
    """后台在跑的是否就是本版本、本文件夹的程序（旧版没有 /api/ping，算作不同）。"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            info = json.loads(r.read().decode("utf-8"))
        return info.get("version") == VERSION and info.get("base") == os.path.normcase(BASE)
    except Exception:  # noqa
        return False


def port_pids(port):
    """找出占用端口（监听中）的进程号。"""
    import subprocess
    pids = set()
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                 errors="ignore", creationflags=0x08000000).stdout
            for line in out.splitlines():
                parts = line.split()
                # 监听行：TCP  127.0.0.1:8765  0.0.0.0:0  LISTENING  1234（状态文字可能被本地化，按对端地址判断）
                if (len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[-1].isdigit()
                        and (parts[3].upper() == "LISTENING" or parts[2] in ("0.0.0.0:0", "[::]:0"))):
                    pids.add(int(parts[-1]))
        else:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                                 capture_output=True, text=True).stdout
            pids = {int(x) for x in out.split() if x.isdigit()}
    except Exception as e:  # noqa
        print(f"{now_str()} 查找端口进程失败：{e}")
    pids.discard(os.getpid())
    return pids


def stop_old(port):
    """让后台旧版本退出：先礼貌请求，旧版不支持就结束占用端口的进程。成功返回 True。"""
    import subprocess
    import urllib.request
    try:
        body = json.dumps({"operator": "系统(版本升级)"}).encode("utf-8")
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=body,
                                                      headers={"Content-Type": "application/json"},
                                                      method="POST"), timeout=3)
    except Exception:  # noqa
        pass
    for _ in range(10):
        time.sleep(0.5)
        if not already_running(port):
            return True
    for pid in port_pids(port):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                               creationflags=0x08000000)
            else:
                os.kill(pid, 15)
            print(f"{now_str()} 已结束旧版本进程 {pid}")
        except Exception as e:  # noqa
            print(f"{now_str()} 结束进程 {pid} 失败：{e}")
    for _ in range(20):
        time.sleep(0.5)
        if not already_running(port):
            return True
    return False


if __name__ == "__main__":
    import sys
    if sys.stdout is None or sys.stderr is None:   # 用 pythonw 后台运行时没有控制台，输出写到日志文件
        f = open(os.path.join(DATA, "app.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    port = int(os.environ.get("PORT", 8765))
    url = f"http://127.0.0.1:{port}"
    old_base = None
    if already_running(port):
        if running_is_me(port):        # 同一版本已在后台运行：只打开页面
            if not os.environ.get("NO_BROWSER"):
                open_ui(url)
            sys.exit(0)
        old_base = running_base(port)
        print(f"{now_str()} 发现后台运行的是其他版本/其他文件夹的看板（{old_base or '旧版'}），先让它退出")
        if not stop_old(port):
            print(f"{now_str()} 旧版本没能退出，请在任务管理器结束 pythonw.exe 后重试")
            sys.exit(1)
    prepare_data(old_base)   # 旧版本已退出：这时再复制它的数据，保证完整
    print(f"{now_str()} 数据文件夹：{DATA}")
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=sync_loop, daemon=True).start()
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(1.5, lambda: open_ui(url)).start()
    print(f"{now_str()} 售后仓库管理看板 v{VERSION} 已启动：{url}")
    app.run(host="127.0.0.1", port=port, debug=False)
