# -*- coding: utf-8 -*-
"""
小鹤音形 双端词库同步工具（AI 辅助生成）
  手机端（小鹤音形安卓版, 坚果云同步）
      <->  清风便携版 PC 端（小鹤音形_清风便携版）

  ⚠ 本脚本由 AI 辅助编写，发布前已人工测试，但请自行审阅与备份。使用风险自负。

  路径可用环境变量覆盖：
    FLYPY_PC_ROOT      清风便携版的 WindInput 目录（含 userdata/data/flypy）
    FLYPY_PC_DATA      直接指向 userdata/data/flypy（可代替上一项）
    FLYPY_PHONE_DIR    手机端词库的本地目录（坚果云同步的「小鹤音形」目录）
    FLYPY_WEBDAV_INI   手机端 ime.android.ini 路径（--remote 时读其中的 [webdav] 段）
    FLYPY_CLOUD_SUBDIR 云端词库子目录名，默认「小鹤音形」
    FLYPY_PHONE_EXTRA_FILES 额外同步的手机端词库文件名，逗号分隔
    FLYPY_PHONE_FILES  要同步的手机端词库文件完整清单，逗号分隔（覆盖自动读取与追加）
    FLYPY_WEBDAV_SERVER / FLYPY_WEBDAV_USER / FLYPY_WEBDAV_PASSWORD / FLYPY_WEBDAV_BASEDIR
                        WebDAV 配置（优先于 ime.android.ini）
  脚本同目录的 flypy_sync.conf 可写上述 FLYPY_* 键（KEY=VALUE），一键配置会生成它。

双向路线（两条独立的单向通道，互不打架）：

  手机 -> PC : 手机端用户词库 / 自动词库
             文件名从 ime.android.ini 的 sysuserpath / sysautowordpath 读取
             （出厂默认：2.3.用户词库.txt / sys-autoword.txt）
               ==> WindInput\\userdata\\data\\flypy\\user.dict.yaml   (加词)
               ==> WindInput\\userdata\\data\\flypy\\shadow.dict.yaml (删词 / 固顶)

  PC -> 手机 : user.dict.yaml / shadow.dict.yaml
               ==> 坚果云目录\\pc词库.txt   (手机端作为辅助词库 file7 加载)

  因为 PC 只读手机端用户词库、只写 pc词库.txt，手机端只写用户词库、
  只读 pc词库.txt，两边各写各的文件，不会互相覆盖。

用法：
  python flypy_sync.py status     只看两边词条数量与差异（不写任何文件）
  python flypy_sync.py pull       手机 -> PC
  python flypy_sync.py push       PC  -> 手机
  python flypy_sync.py sync       pull + push 一次做完
  附加参数：
    --dry-run          只报告，不落盘
    --no-backup        跳过备份（默认会备份到 _backup 目录）
    --no-auto          不读手机端自动词库
    --report 文件      把详细清单写到 UTF-8 文件（终端是 GBK，中文容易乱码）
"""

import argparse
import datetime
import os
import shutil
import sys
import glob

# 脚本同目录的 flypy_sync.conf（可选，KEY=VALUE）作为环境变量的默认值；
# 一键配置会写这个文件，这样普通用户不必手动设环境变量。
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flypy_sync.conf")


def load_local_config(path=CONFIG_FILE):
    if not os.path.isfile(path):
        return {}
    cfg = {}
    try:
        with open(path, "rb") as f:
            raw = f.read().decode("utf-8-sig", errors="replace")
        for ln in raw.splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith(";") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k.startswith("FLYPY_") and v:
                cfg[k] = v
    except OSError:
        return {}
    for k, v in cfg.items():
        os.environ.setdefault(k, v)
    return cfg


load_local_config()

# ---------------------------------------------------------------- 路径配置

def _has_flypy_data(windinput):
    return os.path.isdir(os.path.join(windinput, "userdata", "data", "flypy"))


def _find_windinput(base):
    """在 base 下找 WindInput：直接子目录，或「小鹤音形_清风便携版*」下的 WindInput。"""
    cand = os.path.join(base, "WindInput")
    if _has_flypy_data(cand):
        return cand
    try:
        names = os.listdir(base)
    except OSError:
        names = []

    def _rank(name):
        suffix = name[len("小鹤音形_清风便携版"):]
        try:
            mtime = os.path.getmtime(os.path.join(base, name))
        except OSError:
            mtime = 0
        return (1 if suffix else 0, -mtime)  # 不带版本号的优先，其次按时间新者优先

    for name in sorted((n for n in names if n.startswith("小鹤音形_清风便携版")), key=_rank):
        cand = os.path.join(base, name, "WindInput")
        if _has_flypy_data(cand):
            return cand
    return None


def _detect_pc_root():
    """找清风便携版的 WindInput 目录：环境变量优先，其次从脚本所在目录向上找。"""
    env = os.environ.get("FLYPY_PC_ROOT")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    base = here
    for _ in range(4):
        r = _find_windinput(base)
        if r:
            return r
        parent = os.path.dirname(base)
        if parent == base:
            break
        base = parent
    return ""


def _detect_phone_dir():
    """找手机端词库目录：环境变量优先，其次按坚果云默认同步位置探测。"""
    env = os.environ.get("FLYPY_PHONE_DIR")
    if env:
        return env
    home = os.path.expanduser("~")
    for pat in (os.path.join(home, "Nutstore", "*", "ccflypy", "小鹤音形"),
                os.path.join(home, "Nutstore", "*", "*", "*", "小鹤音形"),
                os.path.join(home, "Nutstore", "*", "小鹤音形")):
        for p in sorted(glob.glob(pat)):
            if os.path.isdir(p) and os.path.exists(os.path.join(p, "ime.android.ini")):
                return p
    # 也可以把手机词库目录放在脚本旁边
    here = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.join(here, "小鹤音形")
    if os.path.isdir(cand):
        return cand
    return ""


PC_ROOT = _detect_pc_root()
PC_DATA = os.environ.get("FLYPY_PC_DATA") or (
    os.path.join(PC_ROOT, "userdata", "data", "flypy") if PC_ROOT else "")
PC_USER = os.path.join(PC_DATA, "user.dict.yaml") if PC_DATA else ""
PC_SHADOW = os.path.join(PC_DATA, "shadow.dict.yaml") if PC_DATA else ""

PHONE_DIR = _detect_phone_dir()
# 手机端两个词库文件的名字默认取小鹤音形安卓版的出厂名；
# 实际运行时优先从 ime.android.ini 的 sysuserpath / sysautowordpath 读取（见 main）。
PHONE_USER_NAME = "2.3.用户词库.txt"
PHONE_AUTO_NAME = "sys-autoword.txt"
PHONE_MANUAL = os.path.join(PHONE_DIR, PHONE_USER_NAME) if PHONE_DIR else ""
PHONE_AUTO = os.path.join(PHONE_DIR, PHONE_AUTO_NAME) if PHONE_DIR else ""
PHONE_PC = os.path.join(PHONE_DIR, "pc词库.txt") if PHONE_DIR else ""
# 额外要同步的手机端词库文件名（--extra-file 或 FLYPY_PHONE_EXTRA_FILES，逗号分隔）
PHONE_EXTRA_FILES = []

# ============================================================
# 用户可改：手动指定要同步的手机端词库文件清单（按顺序，文件名）
#   留空 [] 时自动：使用 ime.android.ini 的 sysuserpath / sysautowordpath
# 也可以不改这里，改设环境变量 FLYPY_PHONE_FILES（逗号分隔）；
# 环境变量优先于本变量。设了显式清单后，--extra-file / --no-auto 不再追加/过滤。
# 例：PHONE_SYNC_FILES = ["手动词库.txt", "自动词库.txt", "小鹤专用词库.txt"]
# ============================================================
PHONE_SYNC_FILES = []

# 最终生效的手机端词库文件清单（main 里根据上面的配置/ini填充）
PHONE_FILES = []

# 实际"读"手机端词库的目录。默认就是本地坚果云同步目录；
# 用 --remote 时会被换成刚下载的缓存目录，保证读到的是云端最新版本。
PHONE_SRC_DIR = PHONE_DIR

BACKUP_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_backup")

ADD, DEL, PIN = "add", "del", "pin"

# PC 端 shadow.dict.yaml 里的动作字面量：程序自己序列化用的是 delete / pin
# （手机端标记仍是 #删 / #固，内部统一用 del / pin）
PC_DEL = "delete"
PC_ACTIONS = {DEL: PC_DEL, "delete": DEL, "del": DEL}

# ---------------------------------------------------------------- 小工具


def log(msg, out=None):
    print(msg)
    if out is not None:
        out.append(msg)


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc), raw.startswith(b"\xef\xbb\xbf")
        except UnicodeDecodeError:
            continue
    raise SystemExit("无法识别编码: %s" % path)


def backup(path):
    if not os.path.exists(path):
        return None
    dest_dir = os.path.join(BACKUP_ROOT, stamp())
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(path))
    shutil.copy2(path, dest)
    return dest


def esc(s):
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


def unesc(s):
    if "\\" not in s:
        return s
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n == "t":
                out.append("\t")
            elif n == "n":
                out.append("\n")
            elif n == "\\":
                out.append("\\")
            else:
                out.append(c + n)
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


# ---------------------------------------------------------------- WebDAV 直连
#
# 手机端本来就用 WebDAV 同步（坚果云）。PC 侧直接用同一个账号连云端，
# 好处是：不依赖坚果云客户端是否开着，读到的永远是服务端最新版本，
# 写入成功与否有 HTTP 状态码作准，不用"等 10 秒再看看"。

import base64
import urllib.error
import urllib.parse
import urllib.request

WEBDAV_INI = os.environ.get("FLYPY_WEBDAV_INI") or (
    os.path.join(PHONE_DIR, "ime.android.ini") if PHONE_DIR else "")
CLOUD_SUBDIR = os.environ.get("FLYPY_CLOUD_SUBDIR", "小鹤音形")
CLOUD_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_cloud")


def read_ini_sections(path):
    """读一个 ini 文件，返回 {段名: {键: 值}}（# 和 -- 开头的行忽略）"""
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8-sig", errors="replace")
    sections, cur = {}, None
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip()
            sections.setdefault(cur, {})
            continue
        if not s or s.startswith("#") or s.startswith("--") or "=" not in s:
            continue
        if cur is not None:
            k, v = s.split("=", 1)
            sections[cur][k.strip()] = v.strip()
    return sections


def load_phone_filenames(ini_path=None):
    """从 ime.android.ini 的 [ime] 段读手机端两个词库文件名。

    sysuserpath     规则加删词的目标文件（出厂默认 2.3.用户词库.txt）
    sysautowordpath 自动造词文件（出厂默认 sys-autoword.txt）
    """
    path = ini_path or WEBDAV_INI
    if not path or not os.path.exists(path):
        return PHONE_USER_NAME, PHONE_AUTO_NAME
    try:
        ime = read_ini_sections(path).get("ime", {})
    except OSError:
        return PHONE_USER_NAME, PHONE_AUTO_NAME
    return (ime.get("sysuserpath") or PHONE_USER_NAME,
            ime.get("sysautowordpath") or PHONE_AUTO_NAME)


def apply_phone_filenames(user_name=None, auto_name=None):
    global PHONE_USER_NAME, PHONE_AUTO_NAME, PHONE_MANUAL, PHONE_AUTO
    if user_name:
        PHONE_USER_NAME = user_name
    if auto_name:
        PHONE_AUTO_NAME = auto_name
    if PHONE_DIR:
        PHONE_MANUAL = os.path.join(PHONE_DIR, PHONE_USER_NAME)
        PHONE_AUTO = os.path.join(PHONE_DIR, PHONE_AUTO_NAME)


def _phone_file_list():
    """返回最终要同步的手机端词库文件名清单（去重、保序）。"""
    if PHONE_FILES:
        names = list(PHONE_FILES)
    else:
        names = [PHONE_USER_NAME, PHONE_AUTO_NAME] + list(PHONE_EXTRA_FILES)
    out = []
    for n in names:
        n = str(n).strip()
        if n and n not in out:
            out.append(n)
    return out


def load_webdav(ini_path=None):
    """读 WebDAV 配置：ime.android.ini 的 [webdav] 段 + FLYPY_WEBDAV_* 环境变量/配置覆盖。

    环境变量（可由 flypy_sync.conf 提供）：
      FLYPY_WEBDAV_SERVER / FLYPY_WEBDAV_USER / FLYPY_WEBDAV_PASSWORD / FLYPY_WEBDAV_BASEDIR
    没有 ini 也可以用；有环境变量时以它为准。
    """
    cfg = {}
    path = ini_path or WEBDAV_INI
    if path and os.path.exists(path):
        cfg = dict(read_ini_sections(path).get("webdav", {}))
    env_map = {
        "server": "FLYPY_WEBDAV_SERVER",
        "username": "FLYPY_WEBDAV_USER",
        "password": "FLYPY_WEBDAV_PASSWORD",
        "basedir": "FLYPY_WEBDAV_BASEDIR",
    }
    for key, env in env_map.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    for need in ("server", "username", "password"):
        if not cfg.get(need):
            raise SystemExit("WebDAV 配置缺少 %s（ime.android.ini 或 FLYPY_WEBDAV_* 环境变量）" % need)
    return cfg


class Cloud:
    def __init__(self, cfg):
        self.base = (cfg["server"].rstrip("/") + "/"
                     + cfg.get("basedir", "").strip("/") + "/"
                     + urllib.parse.quote(CLOUD_SUBDIR) + "/")
        tok = "%s:%s" % (cfg["username"], cfg["password"])
        self.auth = "Basic " + base64.b64encode(tok.encode("utf-8")).decode("ascii")

    def _req(self, rel, method="GET", data=None, headers=None, timeout=45):
        url = self.base + urllib.parse.quote(rel)
        h = {"Authorization": self.auth}
        if headers:
            h.update(headers)
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        return urllib.request.urlopen(req, timeout=timeout)

    def get(self, rel):
        try:
            with self._req(rel) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def put(self, rel, payload):
        with self._req(rel, "PUT", payload,
                       {"Content-Type": "application/octet-stream"}) as r:
            return r.status

    def listdir(self):
        body = (b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
                b'<d:resourcetype/><d:getcontentlength/></d:prop></d:propfind>')
        with self._req("", "PROPFIND", body,
                       {"Depth": "1", "Content-Type": "application/xml"}) as r:
            xml = r.read().decode("utf-8", errors="replace")
        import re as _re
        names = [_re.sub(r"^.*/", "", urllib.parse.unquote(m))
                 for m in _re.findall(r"<[Dd]:href>(.*?)</[Dd]:href>", xml)]
        return [n for n in names if n]


def cloud_pull_files(cfg, out, dry_run=False):
    """把手机端两个词库下载到本地缓存目录，返回目录路径"""
    cloud = Cloud(cfg)
    names = _phone_file_list()
    if dry_run:
        log("  [云端] (dry-run) 将从 %s 拉取 %s" % (cloud.base, " / ".join(names)), out)
        return CLOUD_CACHE
    os.makedirs(CLOUD_CACHE, exist_ok=True)
    got = 0
    missing_hint = False
    for name in names:
        data = cloud.get(name)
        if data is None:
            log("  [云端] 云端没有 %s，跳过" % name, out)
            if not missing_hint:
                log("        如果手机端有该文件却没传上来：请检查手机端 ime.android.ini [webdav] 的", out)
                log("        upwhitefilter（上传白名单）是否放行它，例如写成 *词库.txt 或列出文件名", out)
                missing_hint = True
            continue
        dest = os.path.join(CLOUD_CACHE, name)
        with open(dest, "wb") as f:
            f.write(data)
        old = os.path.join(PHONE_DIR, name) if PHONE_DIR else ""
        tag = ""
        if os.path.exists(old):
            with open(old, "rb") as f:
                tag = "  (与本地坚果云镜像%s)" % (
                    "一致" if f.read() == data else "不同，以云端为准")
        log("  [云端] 已下载 %s  %d 字节%s" % (name, len(data), tag), out)
        got += 1
    if not got:
        raise SystemExit("云端取不到词库，检查网络或 WebDAV 配置")
    return CLOUD_CACHE


def cloud_push_file(cfg, path, out, dry_run=False):
    """把 pc词库.txt 直接传到云端"""
    cloud = Cloud(cfg)
    if dry_run:
        size = os.path.getsize(path) if os.path.exists(path) else 0
        log("  [云端] (dry-run) 将上传 pc词库.txt %d 字节到 %s" % (size, cloud.base), out)
        return True
    if not os.path.exists(path):
        raise SystemExit("找不到要上传的文件: %s" % path)
    with open(path, "rb") as f:
        payload = f.read()
    status = cloud.put("pc词库.txt", payload)
    log("  [云端] 已上传 pc词库.txt  %d 字节  HTTP %s" % (len(payload), status), out)
    return 200 <= status < 300


# ---------------------------------------------------------------- 手机端读写
#
# 手机端格式（2.3.用户词库.txt 里有权威说明）：
#   加词     词条<TAB>编码
#   加到首选 词条<TAB>编码#固
#   删词     词条<TAB>编码#删
#   替换快符 词条<TAB>编码#\
# 注释行以 -- 开头；配置命令是 $cmd(...)<TAB>编码；还有 [a|b|c]@... 形式的快捷规则。

MARK_DEL = "#\u5220"   # #删
MARK_PIN = "#\u56fa"   # #固
MARK_FIX = "#\\"       # #\


def parse_phone_line(ln):
    """返回 (word, code, action) 或 None"""
    line = ln.rstrip("\r\n")
    if not line.strip():
        return None
    stripped = line.lstrip()
    if stripped.startswith("--") or stripped.startswith("$cmd") or stripped.startswith("["):
        return None
    if "\t" not in line:
        return None
    left, right = line.split("\t", 1)
    left, right = left.strip(), right.strip()
    if not left:
        return None
    action = ADD
    if right.endswith(MARK_DEL):
        action, right = DEL, right[: -len(MARK_DEL)].strip()
    elif right.endswith(MARK_PIN):
        action, right = PIN, right[: -len(MARK_PIN)].strip()
    elif right.endswith(MARK_FIX):
        right = right[: -len(MARK_FIX)].strip()
    if not right:
        return None
    return left, right, action


def read_phone(path):
    """返回 (dict[(word, code)] = action, 统计信息)"""
    entries, dropped = {}, []
    if not os.path.exists(path):
        return entries, {"exists": False}
    text, bom = read_text(path)
    for ln in text.splitlines():
        r = parse_phone_line(ln)
        if r is None:
            if ln.strip():
                dropped.append(ln)
            continue
        w, c, a = r
        # 同一 词+码 出现多次时：delete 优先于 pin，pin 优先于 add
        rank = {ADD: 0, PIN: 1, DEL: 2}
        if (w, c) not in entries or rank[a] > rank[entries[(w, c)]]:
            entries[(w, c)] = a
    return entries, {"exists": True, "bom": bom, "dropped": dropped}


def write_phone(path, entries, dry_run=False):
    """按 词条\\t编码 写回，保留 BOM，LF 行尾，按编码再按词条排序"""
    lines = []
    for (w, c), a in sorted(entries.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if a == DEL:
            lines.append("%s\t%s%s" % (w, c, MARK_DEL))
        elif a == PIN:
            lines.append("%s\t%s%s" % (w, c, MARK_PIN))
        else:
            lines.append("%s\t%s" % (w, c))
    body = "\n".join(lines) + "\n"
    if dry_run:
        return len(lines)
    with open(path, "wb") as f:
        f.write(b"\xef\xbb\xbf")
        f.write(body.encode("utf-8"))
    return len(lines)


# ---------------------------------------------------------------- PC 端读写
#
# user.dict.yaml  : 表头 --- 到 ...，正文 编码<TAB>词条<TAB>权重
# shadow.dict.yaml: 表头 --- 到 ...，正文 编码<TAB>词条<TAB>动作<TAB>位置<TAB>候选号

USER_HEADER_DEFAULT = [
    "# 清风输入法 · 用户词库：造的词、加的词都会在这里。可手动编辑；文件头部（--- 到 ...）请勿修改。",
    "---",
    "name: flypy.user",
    "columns: [code, text, weight]",
    "wind:",
    "  kind: words",
    "  escape: true",
    "...",
]

SHADOW_HEADER_DEFAULT = [
    "# 清风输入法 · 候选调整：固定位置与隐藏的词都在这里。可手动编辑；文件头部（--- 到 ...）请勿修改。",
    "---",
    "name: flypy.shadow",
    "columns: [code, text, action, position, cand_id]",
    "wind:",
    "  kind: shadow",
    "  escape: true",
    "...",
]


def split_header(text):
    """把文件拆成 (表头行列表, 正文行列表)"""
    lines = text.splitlines()
    start = end = None
    for i, ln in enumerate(lines):
        if ln.strip() == "---" and start is None:
            start = i
        elif ln.strip() == "..." and start is not None:
            end = i
            break
    if start is None or end is None:
        return [], lines
    return lines[: end + 1], lines[end + 1:]


def read_pc_user(path):
    entries = {}
    if not os.path.exists(path):
        return entries, USER_HEADER_DEFAULT, {"exists": False}
    text, _ = read_text(path)
    header, body = split_header(text)
    for ln in body:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) < 2:
            continue
        code = unesc(parts[0].strip())
        word = unesc(parts[1].strip())
        if word and code:
            entries[(word, code)] = ADD
    return entries, (header or USER_HEADER_DEFAULT), {"exists": True}


def read_pc_shadow(path):
    """返回 {(word, code): (action, position)}"""
    out = {}
    if not os.path.exists(path):
        return out, SHADOW_HEADER_DEFAULT
    text, _ = read_text(path)
    header, body = split_header(text)
    cols = ["code", "text", "action", "position", "cand_id"]
    for ln in header:
        s = ln.strip()
        if s.startswith("columns:"):
            raw = s.split(":", 1)[1].strip().strip("[]")
            parsed = [x.strip() for x in raw.split(",") if x.strip()]
            if parsed:
                cols = parsed
            break
    for ln in body:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        parts = ln.split("\t")
        row = {}
        for i, name in enumerate(cols):
            row[name] = unesc(parts[i].strip()) if i < len(parts) else ""
        code, word = row.get("code", ""), row.get("text", "")
        act = row.get("action", "").strip()
        act = PC_ACTIONS.get(act, act)
        if not word or not code or act not in (DEL, PIN):
            continue
        pos = row.get("position", "").strip()
        out[(word, code)] = (act, int(pos) if pos.isdigit() else 1)
    return out, (header or SHADOW_HEADER_DEFAULT)


def write_pc_user(path, header, adds, dry_run=False):
    body = []
    for (w, c) in sorted(adds, key=lambda k: (k[1], k[0])):
        body.append("%s\t%s\t" % (esc(c), esc(w)))
    text = "\n".join([h.rstrip("\n") for h in header] + body) + "\n"
    if dry_run:
        return len(body)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return len(body)


def write_pc_shadow(path, header, items, dry_run=False):
    """items: {(word, code): (action, position)}"""
    body = []
    for (w, c), (a, pos) in sorted(items.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if a == PIN:
            body.append("%s\t%s\tpin\t%d\t" % (esc(c), esc(w), int(pos)))
        else:
            body.append("%s\t%s\t%s\t\t" % (esc(c), esc(w), PC_DEL))
    text = "\n".join([h.rstrip("\n") for h in header] + body) + "\n"
    if dry_run:
        return len(body)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return len(body)


# ---------------------------------------------------------------- 热生效

WIND_EXE = os.path.join(PC_ROOT, "wind_input.exe")


def build_winddict(text_user, text_shadow):
    """把两段磁盘内容拼成 WindDict 导入文件（shadow 的 delete 要写成 del 才被导入器接受）"""
    out = [
        "# WindInput 用户数据文件",
        "wind_dict:",
        "  version: 1",
        "  generator: WindInput",
        "  schema_id: flypy",
        "  engine_type: codetable",
        "  sections:",
        "    words:",
        "      columns: [code, text, weight, count]",
        "    shadow:",
        "      columns: [action, code, word, position, cand_id]",
        "",
        "--- !words",
    ]
    for ln in text_user.splitlines():
        p = ln.split("\t")
        if len(p) < 2:
            continue
        out.append("%s\t%s\t%s" % (p[0], p[1], p[2] if len(p) > 2 and p[2] else "0"))
    out.append("--- !shadow")
    for ln in text_shadow.splitlines():
        p = ln.split("\t")
        if len(p) < 3:
            continue
        act = PC_ACTIONS.get(p[2].strip(), p[2].strip())
        act = "del" if act == DEL else act
        pos = p[3] if len(p) > 3 and p[3].strip() else ""
        out.append("%s\t%s\t%s\t%s\t" % (act, p[0], p[1], pos))
    return "\n".join(out) + "\n"


def apply_pc(out, dry_run=False):
    """让服务立刻重载词库（不用重启）：走 CLI dict import --replace"""
    import subprocess
    import tempfile

    if not os.path.exists(WIND_EXE):
        log("  [热生效] 找不到 wind_input.exe，跳过", out)
        return False
    user_text = read_text(PC_USER)[0] if os.path.exists(PC_USER) else ""
    shadow_text = read_text(PC_SHADOW)[0] if os.path.exists(PC_SHADOW) else ""
    payload = build_winddict(user_text, shadow_text)
    if dry_run:
        log("  [热生效] (dry-run) 将调用 dict import --replace", out)
        return True
    fd, tmp = tempfile.mkstemp(suffix=".yaml", dir=os.path.dirname(os.path.abspath(__file__)))
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload)
        r = subprocess.run([WIND_EXE, "dict", "import", "flypy", tmp, "--replace",
                            "--sections", "userWords,shadow"],
                           capture_output=True, timeout=60)
        if r.returncode == 0:
            log("  [热生效] 已让输入法立即重载（无需重启）", out)
            return True
        log("  [热生效] 失败 rc=%d，请手动重启服务或下次唤出候选窗再试" % r.returncode, out)
        return False
    except Exception as e:
        log("  [热生效] 异常: %s" % e, out)
        return False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- 动作


def collect_phone(with_auto=True, src_dir=None):
    d = src_dir or PHONE_SRC_DIR
    names = _phone_file_list()
    if not with_auto:
        names = [n for n in names if n != PHONE_AUTO_NAME]
    info = {"files": {}, "merged": {}, "auto": {}, "manual": {}, "extras": {}}
    for name in names:
        entries, meta = read_phone(os.path.join(d, name))
        info["files"][name] = (entries, meta)
    merged = {}
    rank = {ADD: 0, PIN: 1, DEL: 2}
    for name in names:
        entries = info["files"][name][0]
        for k, v in entries.items():
            if k not in merged or rank.get(v, 0) > rank.get(merged[k], 0):
                merged[k] = v
    info["merged"] = merged
    info["auto"] = info["files"].get(PHONE_AUTO_NAME, ({}, {}))[0]
    info["manual"] = info["files"].get(PHONE_USER_NAME, ({}, {}))[0]
    info["extras"] = {n: info["files"][n] for n in names
                      if n not in (PHONE_USER_NAME, PHONE_AUTO_NAME)}
    return info


def cmd_status(args, out):
    phone = collect_phone(not args.no_auto, args._src_dir)
    pc_adds, _, _ = read_pc_user(PC_USER)
    pc_shadow, _ = read_pc_shadow(PC_SHADOW)

    ph = phone["merged"]
    ph_add = sum(1 for v in ph.values() if v == ADD)
    ph_del = sum(1 for v in ph.values() if v == DEL)
    ph_pin = sum(1 for v in ph.values() if v == PIN)
    pc_pin = sum(1 for v, _ in pc_shadow.values() if v == PIN)
    pc_del = sum(1 for v, _ in pc_shadow.values() if v == DEL)

    log("=== 手机端 (%s) ===" % (args._src_dir or PHONE_DIR), out)
    for name, (entries, meta) in phone["files"].items():
        note = "" if meta.get("exists", True) else "  (文件不存在，跳过)"
        log("  %s: %d 条%s" % (name, len(entries), note), out)
    log("  加词 %d / 删词 %d / 首选 %d" % (ph_add, ph_del, ph_pin), out)
    log("  pc词库.txt: %s" % ("存在 %d 条" % len(read_phone(PHONE_PC)[0]) if os.path.exists(PHONE_PC) else "尚未创建"), out)

    log("=== PC 端 (%s) ===" % PC_DATA, out)
    log("  user.dict.yaml  : %d 条加词" % len(pc_adds), out)
    log("  shadow.dict.yaml: %s" % (("%d 条（固定 %d / 隐藏 %d）" % (len(pc_shadow), pc_pin, pc_del))
                                    if os.path.exists(PC_SHADOW) else "尚未创建"), out)

    only_phone = sorted(set(ph) - set(pc_adds) - set(pc_shadow))
    only_pc = sorted(set(pc_adds) - set(ph))
    log("=== 差异 ===", out)
    log("  仅在手机端 (需要 pull 进 PC): %d 条" % len(only_phone), out)
    log("  仅在 PC 端 (需要 push 到手机): %d 条" % len(only_pc), out)

    if out is not None:
        if only_phone:
            log("\n-- 仅在手机端 --", out)
            for (w, c) in only_phone:
                log("  %s\t%s\t%s" % (w, c, ph[(w, c)]), out)
        if only_pc:
            log("\n-- 仅在 PC 端 --", out)
            for (w, c) in only_pc[:400]:
                log("  %s\t%s" % (w, c), out)
    return 0


def cmd_pull(args, out):
    """手机 -> PC"""
    phone = collect_phone(not args.no_auto, args._src_dir)
    ph = phone["merged"]
    pc_adds, header_u, _ = read_pc_user(PC_USER)
    pc_shadow, header_s = read_pc_shadow(PC_SHADOW)

    # 手机端的 删/固 一律落到 shadow；加词落到 user.dict.yaml
    # 注意：手机端的 #固 语义是「加词并固定为首选」，所以它同时要进 user.dict.yaml，
    # 否则 PC 端 pin 规则会指向一个根本不存在的词条，打不出来。
    new_adds = {k for k, v in ph.items() if v in (ADD, PIN)}
    new_shadow = {k: (v, 1) for k, v in ph.items() if v in (DEL, PIN)}

    # 合并：PC 里已有的保留，手机端的覆盖
    merged_adds = set(pc_adds) | new_adds
    # 被手机端删掉的词，同时从 user.dict.yaml 摘掉，避免继续参与候选
    for k, (a, _p) in new_shadow.items():
        if a == DEL and k in merged_adds:
            merged_adds.discard(k)
    merged_shadow = dict(pc_shadow)
    merged_shadow.update(new_shadow)
    # shadow 里标记为 del 的不该同时存在于 user.dict.yaml
    for k, (a, _p) in merged_shadow.items():
        if a == DEL:
            merged_adds.discard(k)

    log("[pull] 手机 -> PC", out)
    log("  手机端总词条 %d（加 %d / 删 %d / 固 %d）"
        % (len(ph), len(new_adds),
           sum(1 for v in ph.values() if v == DEL),
           sum(1 for v in ph.values() if v == PIN)), out)
    log("  user.dict.yaml   : %d -> %d" % (len(pc_adds), len(merged_adds)), out)
    log("  shadow.dict.yaml : %d -> %d" % (len(pc_shadow), len(merged_shadow)), out)

    if not args.dry_run:
        if not args.no_backup:
            for p in (PC_USER, PC_SHADOW):
                b = backup(p)
                if b:
                    log("  已备份 -> %s" % b, out)
        write_pc_user(PC_USER, header_u, merged_adds)
        if merged_shadow:
            write_pc_shadow(PC_SHADOW, header_s, merged_shadow)
        apply_pc(out)
    else:
        write_pc_user(PC_USER, header_u, merged_adds, dry_run=True)
        write_pc_shadow(PC_SHADOW, header_s, merged_shadow, dry_run=True)

    if args.dry_run:
        log("  (dry-run，未写入)", out)
    else:
        log("  完成。", out)
    return 0


def cmd_push(args, out):
    """PC -> 手机（写入 pc词库.txt，手机端作为辅助词库加载）"""
    pc_adds, _, _ = read_pc_user(PC_USER)
    pc_shadow, _ = read_pc_shadow(PC_SHADOW)
    phone = collect_phone(not args.no_auto, args._src_dir)
    on_phone = set(phone["merged"])
    # 手机端每个词条的状态：add / pin / del；没有该词则为 None
    phone_act = dict(phone["merged"])

    allexp = {}
    # 1) 加词：手机端完全没有该词才推
    for (w, c) in pc_adds:
        if (w, c) not in on_phone:
            allexp[(w, c)] = ADD
    # 2) 删词：手机端还没删的才推（手机端已 #删 的跳过，避免重复）
    for (w, c), (act, _pos) in pc_shadow.items():
        if act != DEL:
            continue
        if phone_act.get((w, c)) != DEL:
            allexp[(w, c)] = DEL
    # 3) 置顶：手机端还不是 #固 的才推
    for (w, c), (act, _pos) in pc_shadow.items():
        if act != PIN:
            continue
        if phone_act.get((w, c)) != PIN:
            allexp[(w, c)] = PIN

    n_add = sum(1 for v in allexp.values() if v == ADD)
    n_del = sum(1 for v in allexp.values() if v == DEL)
    n_pin = sum(1 for v in allexp.values() if v == PIN)

    log("[push] PC -> 手机 (pc词库.txt)", out)
    log("  PC 端加词 %d 条 / 删除 %d 条 / 置顶 %d 条"
        % (len(pc_adds),
           sum(1 for a, _p in pc_shadow.values() if a == DEL),
           sum(1 for a, _p in pc_shadow.values() if a == PIN)), out)
    log("  手机端已有 %d 条（已在手机端的不重复导出）" % len(on_phone), out)
    log("  本次写入 pc词库.txt: %d 条（加 %d / 删 %d / 固 %d）"
        % (len(allexp), n_add, n_del, n_pin), out)

    target = getattr(args, "_out_pc", None) or PHONE_PC
    if not args.dry_run:
        if not args.no_backup and os.path.exists(PHONE_PC):
            b = backup(PHONE_PC)
            if b:
                log("  已备份 -> %s" % b, out)
        write_phone(target, allexp)
    else:
        write_phone(target, allexp, dry_run=True)

    if args.dry_run:
        log("  (dry-run，未写入)", out)
    else:
        if getattr(args, "_remote_out", False):
            log("  完成。", out)
        else:
            log("  完成。把 pc词库.txt 交给坚果云自动上传即可。", out)
    return 0


# ---------------------------------------------------------------- 入口


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("action", nargs="?", default="status",
                    choices=["status", "pull", "push", "sync"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--no-auto", action="store_true")
    ap.add_argument("--report", default=None)
    ap.add_argument("--remote", action="store_true",
                    help="走 WebDAV 直连云端（不依赖坚果云客户端，读到的一定是最新版本）")
    ap.add_argument("--ini", default=None, help="指定 ime.android.ini 路径（读 WebDAV 账号）")
    ap.add_argument("--extra-file", action="append", default=[],
                    help="额外要同步的手机端词库文件名，可重复；也可用环境变量 FLYPY_PHONE_EXTRA_FILES（逗号分隔）")
    args = ap.parse_args()
    global PHONE_EXTRA_FILES
    extra = []
    env_extra = os.environ.get("FLYPY_PHONE_EXTRA_FILES", "")
    for part in env_extra.replace(";", ",").split(","):
        if part.strip():
            extra.append(part.strip())
    for part in args.extra_file:
        if part and part.strip():
            extra.append(part.strip())
    seen = set()
    PHONE_EXTRA_FILES = []
    for n in extra:
        if n not in seen and n not in (PHONE_USER_NAME, PHONE_AUTO_NAME):
            seen.add(n)
            PHONE_EXTRA_FILES.append(n)
    args._src_dir = None
    args._cloud = None
    args._out_pc = None
    args._remote_out = False

    # 手机端两个词库文件的名字以 ime.android.ini 的 sysuserpath / sysautowordpath 为准
    ini_path = args.ini or WEBDAV_INI
    apply_phone_filenames(*load_phone_filenames(ini_path))

    # 决定最终要同步的手机端词库文件清单：
    # 显式清单（环境变量 FLYPY_PHONE_FILES > 脚本里的 PHONE_SYNC_FILES）优先；
    # 否则用自动读取的 sysuserpath / sysautowordpath + --extra-file 追加。
    global PHONE_FILES
    explicit = []
    env_files = os.environ.get("FLYPY_PHONE_FILES", "")
    if env_files.strip():
        explicit = [s.strip() for s in env_files.replace(";", ",").split(",") if s.strip()]
    elif PHONE_SYNC_FILES:
        for item in PHONE_SYNC_FILES:
            for s in str(item).replace(";", ",").split(","):
                if s.strip():
                    explicit.append(s.strip())
    if explicit:
        PHONE_FILES = []
        for n in explicit:
            if n not in PHONE_FILES:
                PHONE_FILES.append(n)
    else:
        auto = [PHONE_USER_NAME]
        if not args.no_auto:
            auto.append(PHONE_AUTO_NAME)
        auto += list(PHONE_EXTRA_FILES)
        PHONE_FILES = []
        for n in auto:
            if n not in PHONE_FILES:
                PHONE_FILES.append(n)

    if not PC_DATA or not os.path.isdir(PC_DATA):
        sys.exit("找不到 PC 词库目录。请设置环境变量 FLYPY_PC_ROOT 指向清风便携版的 WindInput 目录，\n"
                 "或 FLYPY_PC_DATA 直接指向 userdata\\data\\flypy")
    if args.remote:
        cfg = load_webdav(args.ini)
        args._cloud = cfg
    elif not PHONE_DIR or not os.path.isdir(PHONE_DIR):
        sys.exit("找不到手机端词库目录。请设置环境变量 FLYPY_PHONE_DIR 指向坚果云同步的「小鹤音形」目录，\n"
                 "或加 --remote --ini <ime.android.ini 路径> 走 WebDAV 直连")

    out = []
    rc = 0

    # sync/pull 先把云端词库下载到缓存目录，后续一律读缓存，避免中途云端变化
    if args.remote and args.action in ("pull", "sync", "status", "push"):
        log("[云端] %s" % Cloud(args._cloud).base, out)
        log("[提示] 手机端 WebDAV：upwhitefilter 需放行 %s；downwhitefilter 需放行 pc词库.txt"
            % ", ".join(PHONE_FILES), out)
        args._src_dir = cloud_pull_files(args._cloud, out, args.dry_run)
        args._out_pc = os.path.join(args._src_dir, "pc词库.txt")
        args._remote_out = True
        if not args.dry_run:
            log("", out)

    if args.action == "status":
        rc = cmd_status(args, out)
    elif args.action == "pull":
        rc = cmd_pull(args, out)
    elif args.action == "push":
        rc = cmd_push(args, out)
    else:
        rc = cmd_pull(args, out)
        log("", out)
        rc = cmd_push(args, out) or rc

    # push 之后把文件直接传到云端
    if args.remote and args.action in ("push", "sync"):
        log("", out)
        ok = cloud_push_file(args._cloud, args._out_pc or PHONE_PC, out, args.dry_run)
        if not ok:
            rc = 1

    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        print("report -> %s" % args.report)
    return rc


if __name__ == "__main__":
    sys.exit(main())
