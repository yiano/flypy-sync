# -*- coding: utf-8 -*-
"""
小鹤音形 双端词库同步工具（AI 辅助生成）
  手机端（小鹤音形安卓版, WebDAV / 坚果云同步）
      <->  清风便携版 PC 端（小鹤音形_清风便携版）

  ⚠ 本脚本由 AI 辅助编写，发布前已人工测试，但请自行审阅与备份。使用风险自负。

  路径与选项可用环境变量或同目录 flypy_sync.conf（KEY=VALUE）覆盖：
    FLYPY_PC_ROOT           清风便携版的 WindInput 目录（含 userdata/data/flypy）
    FLYPY_PC_DATA           直接指向 userdata/data/flypy（可代替上一项）
    FLYPY_PHONE_DIR         手机端词库的本地目录（坚果云同步的「小鹤音形」目录）
    FLYPY_WEBDAV_INI        手机端 ime.android.ini 路径（读 [ime] 与 [webdav] 段）
    FLYPY_CLOUD_SUBDIR      云端词库子目录名，默认「小鹤音形」
    FLYPY_PHONE_EXTRA_FILES 额外同步的手机端词库文件名，逗号分隔
    FLYPY_PHONE_FILES       要同步的手机端词库文件完整清单，逗号分隔（覆盖自动读取与追加）
    FLYPY_BACKUP_KEEP       备份保留份数，默认 30（0 表示不自动清理）
    FLYPY_PIN_POS           手机端新增 #固 写入 PC shadow.dict.yaml 的默认位置，默认 0（页内下标，0=首选）
    FLYPY_WEBDAV_SERVER / FLYPY_WEBDAV_USER / FLYPY_WEBDAV_PASSWORD / FLYPY_WEBDAV_BASEDIR
                            WebDAV 配置（优先于 ime.android.ini）

双向路线（两条独立的单向通道，互不打架）：

  手机 -> PC : 手机端用户词库 / 自动词库
             文件名从 ime.android.ini 的 sysuserpath / sysautowordpath 读取
             （出厂默认：2.3.用户词库.txt / sys-autoword.txt）
               ==> WindInput\\userdata\\data\\flypy\\user.dict.yaml   (加词)
               ==> WindInput\\userdata\\data\\flypy\\shadow.dict.yaml (删词 / 固顶)

  PC -> 手机 : user.dict.yaml / shadow.dict.yaml
               ==> 坚果云目录\\pc词库.txt   (手机端作为辅助词库加载)

  因为 PC 只读手机端用户词库、只写 pc词库.txt，手机端只写用户词库、
  只读 pc词库.txt，两边各写各的文件，不会互相覆盖。

用法：
  python flypy_sync.py status     只看两边词条数量与差异（不写任何文件）
  python flypy_sync.py pull       手机 -> PC
  python flypy_sync.py push       PC  -> 手机
  python flypy_sync.py sync       pull + push 一次做完
  附加参数：
    --remote           走 WebDAV 直连云端（推荐）
    --ini 文件         指定 ime.android.ini 路径
    --dry-run          只报告，不落盘/不上传（--remote 时会只读拉取云端做真实比对）
    --no-backup        跳过备份（默认会备份到 _backup 目录，自动保留最近 30 份）
    --no-auto          不读手机端自动词库
    --extra-file 文件  追加要同步的手机端词库文件名，可重复
    --report 文件      把详细清单写到 UTF-8 文件
    --log-dir 目录     把本次运行日志写到该目录并自动清理旧日志（适合静默计划任务）
    -v / --verbose     在终端输出详细差异清单（status 时生效）
"""

from dataclasses import dataclass, field
import argparse
import base64
import datetime
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "flypy_sync.conf")
BACKUP_ROOT = os.path.join(SCRIPT_DIR, "_backup")
CLOUD_CACHE = os.path.join(SCRIPT_DIR, "_cloud")

DEFAULT_PHONE_USER_NAME = "2.3.用户词库.txt"
DEFAULT_PHONE_AUTO_NAME = "sys-autoword.txt"
PC_DICT_FILENAME = "pc词库.txt"
DEFAULT_BACKUP_KEEP = 30
DEFAULT_PIN_POS = 0

# ============================================================
# 用户可改：手动指定要同步的手机端词库文件清单（按顺序，文件名）
#   留空 [] 时自动：使用 ime.android.ini 的 sysuserpath / sysautowordpath
# 也可以不改这里，改设环境变量/配置 FLYPY_PHONE_FILES（逗号分隔）；
# 环境变量/配置优先于本变量。设了显式清单后，--extra-file / --no-auto 不再追加/过滤。
# 例：PHONE_SYNC_FILES = ["手动词库.txt", "自动词库.txt", "小鹤专用词库.txt"]
# ============================================================
PHONE_SYNC_FILES: List[str] = []

ADD, DEL, PIN = "add", "del", "pin"
ACTION_RANK = {ADD: 0, PIN: 1, DEL: 2}

# PC 端 shadow.dict.yaml 里的动作字面量：程序序列化用的是 delete / pin
# （手机端标记仍是 #删 / #固，内部统一用 del / pin）
PC_DEL = "delete"
PC_ACTIONS = {DEL: PC_DEL, "delete": DEL, "del": DEL, PIN: PIN}

MARK_DEL = "#\u5220"   # #删
MARK_PIN = "#\u56fa"   # #固
MARK_FIX = "#\\"       # #\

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


@dataclass
class ShadowEntry:
    action: str                     # DEL or PIN
    position: Optional[int] = None  # None for DEL; int (0, 1, ...) for PIN
    cand_id: str = ""


@dataclass
class SyncConfig:
    pc_root: str = ""
    pc_data: str = ""
    pc_user: str = ""
    pc_shadow: str = ""
    wind_exe: str = ""
    phone_dir: str = ""
    phone_pc: str = ""
    webdav_ini: str = ""
    cloud_subdir: str = "小鹤音形"
    phone_user_name: str = DEFAULT_PHONE_USER_NAME
    phone_auto_name: str = DEFAULT_PHONE_AUTO_NAME
    phone_files: List[str] = field(default_factory=list)
    backup_root: str = BACKUP_ROOT
    cloud_cache: str = CLOUD_CACHE
    backup_keep: int = DEFAULT_BACKUP_KEEP
    default_pin_pos: int = DEFAULT_PIN_POS
    env: Dict[str, str] = field(default_factory=dict)


class WebDAVError(RuntimeError):
    """带可读中文提示的 WebDAV 操作异常。"""


# ---------------------------------------------------------------- 配置加载与路径探测

def _strip_matching_quotes(val: str) -> str:
    """仅剥离成对的最外层单/双引号，避免误删密码首尾合法引号。"""
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1]
    return s


def load_local_config(path: str = CONFIG_FILE, apply_env: bool = False) -> Dict[str, str]:
    """读取 flypy_sync.conf 中的 FLYPY_* 键；默认不污染全局 os.environ。"""
    if not os.path.isfile(path):
        return {}
    cfg: Dict[str, str] = {}
    try:
        with open(path, "rb") as f:
            raw = f.read().decode("utf-8-sig", errors="replace")
        for ln in raw.splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith(";") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = _strip_matching_quotes(v)
            if k.startswith("FLYPY_") and v:
                cfg[k] = v
    except OSError:
        return {}
    if apply_env:
        for k, v in cfg.items():
            os.environ.setdefault(k, v)
    return cfg


def build_env(conf_path: str = CONFIG_FILE, environ: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """合并配置：环境变量 > flypy_sync.conf。"""
    merged = load_local_config(conf_path, apply_env=False)
    src = os.environ if environ is None else environ
    for k, v in src.items():
        if k.startswith("FLYPY_") and v != "":
            merged[k] = v
    return merged


def _has_flypy_data(windinput: str) -> bool:
    return bool(windinput) and os.path.isdir(os.path.join(windinput, "userdata", "data", "flypy"))


def _find_windinput(base: str) -> Optional[str]:
    """在 base 下找 WindInput：直接子目录，或「小鹤音形_清风便携版*」下的 WindInput。"""
    cand = os.path.join(base, "WindInput")
    if _has_flypy_data(cand):
        return cand
    try:
        names = os.listdir(base)
    except OSError:
        names = []

    def _rank(name: str) -> Tuple[int, float]:
        suffix = name[len("小鹤音形_清风便携版"):]
        try:
            mtime = os.path.getmtime(os.path.join(base, name))
        except OSError:
            mtime = 0.0
        return (1 if suffix else 0, -mtime)  # 不带版本号的优先，其次按时间新者优先

    for name in sorted((n for n in names if n.startswith("小鹤音形_清风便携版")), key=_rank):
        cand = os.path.join(base, name, "WindInput")
        if _has_flypy_data(cand):
            return cand
    return None


def _derive_pc_root_from_data(pc_data: str) -> str:
    """当只配置了 FLYPY_PC_DATA 时，向上推导 WindInput 目录以定位 wind_input.exe。"""
    if not pc_data:
        return ""
    cur = os.path.abspath(pc_data)
    for _ in range(4):
        if os.path.isfile(os.path.join(cur, "wind_input.exe")) or _has_flypy_data(cur):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _detect_pc_root(env: Optional[Dict[str, str]] = None, search_start: str = SCRIPT_DIR) -> str:
    """找清风便携版的 WindInput 目录：配置优先（若有效），其次从脚本所在目录向上找。"""
    cfg = env if env is not None else build_env()
    val = cfg.get("FLYPY_PC_ROOT", "")
    if val:
        return val
    pc_data = cfg.get("FLYPY_PC_DATA", "")
    if pc_data:
        derived = _derive_pc_root_from_data(pc_data)
        if derived:
            return derived
    base = os.path.abspath(search_start)
    for _ in range(4):
        r = _find_windinput(base)
        if r:
            return r
        parent = os.path.dirname(base)
        if parent == base:
            break
        base = parent
    return ""


def _detect_phone_dir(env: Optional[Dict[str, str]] = None, search_start: str = SCRIPT_DIR) -> str:
    """找手机端词库目录：配置优先，其次按坚果云默认同步位置探测。"""
    cfg = env if env is not None else build_env()
    val = cfg.get("FLYPY_PHONE_DIR", "")
    if val:
        return val
    home = os.path.expanduser("~")
    for pat in (
        os.path.join(home, "Nutstore", "*", "ccflypy", "小鹤音形"),
        os.path.join(home, "Nutstore", "*", "*", "*", "小鹤音形"),
        os.path.join(home, "Nutstore", "*", "小鹤音形"),
    ):
        for p in sorted(glob.glob(pat)):
            if os.path.isdir(p) and os.path.exists(os.path.join(p, "ime.android.ini")):
                return p
    cand = os.path.join(os.path.abspath(search_start), "小鹤音形")
    if os.path.isdir(cand):
        return cand
    return ""


def _parse_int_env(env: Dict[str, str], key: str, default: int, min_val: int = 0) -> int:
    raw = env.get(key, "")
    if not raw:
        return default
    try:
        val = int(raw.strip())
        return val if val >= min_val else default
    except ValueError:
        return default


def _split_list(raw: str) -> List[str]:
    return [s.strip() for s in raw.replace(";", ",").split(",") if s.strip()]


def _dedup_preserve(items: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for item in items:
        s = str(item).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---------------------------------------------------------------- 小工具与文件读写

def log(msg: str, out: Optional[List[str]] = None) -> None:
    print(msg)
    if out is not None:
        out.append(msg)


def stamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def read_text(path: str) -> Tuple[str, bool]:
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc), raw.startswith(b"\xef\xbb\xbf")
        except UnicodeDecodeError:
            continue
    raise SystemExit("无法识别编码: %s" % path)


def write_bytes_atomic(path: str, data: bytes) -> None:
    """原子写入：先写同目录临时文件，再用 os.replace 替换目标，避免中途中断损毁词库。"""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".flypy-tmp-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def write_text_atomic(path: str, text: str, bom: bool = False) -> None:
    payload = text.encode("utf-8")
    if bom:
        payload = b"\xef\xbb\xbf" + payload
    write_bytes_atomic(path, payload)


class BackupManager:
    """单次运行共用同一个时间戳目录，并在备份后自动清理超出保留份数的旧目录。"""

    def __init__(self, root: str = BACKUP_ROOT, keep: int = DEFAULT_BACKUP_KEEP, run_stamp: Optional[str] = None):
        self.root = root
        self.keep = keep
        self.run_stamp = run_stamp or stamp()
        self._dir: Optional[str] = None

    def _ensure_dir(self) -> str:
        if self._dir is None:
            self._dir = os.path.join(self.root, self.run_stamp)
            os.makedirs(self._dir, exist_ok=True)
        return self._dir

    def backup_file(self, path: str, alias: Optional[str] = None) -> Optional[str]:
        if not path or not os.path.exists(path):
            return None
        dest_dir = self._ensure_dir()
        dest = os.path.join(dest_dir, alias or os.path.basename(path))
        shutil.copy2(path, dest)
        return dest

    def backup_bytes(self, name: str, data: Optional[bytes]) -> Optional[str]:
        if data is None:
            return None
        dest_dir = self._ensure_dir()
        dest = os.path.join(dest_dir, name)
        write_bytes_atomic(dest, data)
        return dest

    def prune(self) -> List[str]:
        """保留最近 keep 份备份目录，返回被删除的目录名列表。"""
        if self.keep <= 0 or not os.path.isdir(self.root):
            return []
        try:
            dirs = [
                d for d in os.listdir(self.root)
                if os.path.isdir(os.path.join(self.root, d))
            ]
        except OSError:
            return []
        dirs.sort(reverse=True)  # YYYYMMDD-HHMMSS 字典序即时间序
        removed: List[str] = []
        for old in dirs[self.keep:]:
            if old == self.run_stamp:
                continue
            target = os.path.join(self.root, old)
            try:
                shutil.rmtree(target)
                removed.append(old)
            except OSError:
                pass
        return removed


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")


def unesc(s: str) -> str:
    if "\\" not in s:
        return s
    out: List[str] = []
    i = 0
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


# ---------------------------------------------------------------- INI 与配置解析

def read_ini_sections(path: str) -> Dict[str, Dict[str, str]]:
    """读一个 ini 文件，返回 {段名: {键: 值}}（# 和 -- 开头的行忽略）。"""
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8-sig", errors="replace")
    sections: Dict[str, Dict[str, str]] = {}
    cur: Optional[str] = None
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


def load_phone_filenames(ini_path: Optional[str]) -> Tuple[str, str]:
    """从 ime.android.ini 的 [ime] 段读手机端两个词库文件名。"""
    if not ini_path or not os.path.exists(ini_path):
        return DEFAULT_PHONE_USER_NAME, DEFAULT_PHONE_AUTO_NAME
    try:
        ime = read_ini_sections(ini_path).get("ime", {})
    except OSError:
        return DEFAULT_PHONE_USER_NAME, DEFAULT_PHONE_AUTO_NAME
    return (
        ime.get("sysuserpath") or DEFAULT_PHONE_USER_NAME,
        ime.get("sysautowordpath") or DEFAULT_PHONE_AUTO_NAME,
    )


def load_webdav(ini_path: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """读 WebDAV 配置：ime.android.ini 的 [webdav] 段 + FLYPY_WEBDAV_* 环境变量/配置覆盖。"""
    cfg: Dict[str, str] = {}
    if ini_path and os.path.exists(ini_path):
        cfg = dict(read_ini_sections(ini_path).get("webdav", {}))
    src = env if env is not None else build_env()
    env_map = {
        "server": "FLYPY_WEBDAV_SERVER",
        "username": "FLYPY_WEBDAV_USER",
        "password": "FLYPY_WEBDAV_PASSWORD",
        "basedir": "FLYPY_WEBDAV_BASEDIR",
    }
    for key, env_key in env_map.items():
        if src.get(env_key):
            cfg[key] = src[env_key]
    for need in ("server", "username", "password"):
        if not cfg.get(need):
            raise SystemExit("WebDAV 配置缺少 %s（ime.android.ini 或 FLYPY_WEBDAV_* 环境变量/conf）" % need)
    return cfg


def resolve_config(
    args: Optional[argparse.Namespace] = None,
    conf_path: str = CONFIG_FILE,
    environ: Optional[Dict[str, str]] = None,
    search_start: str = SCRIPT_DIR,
) -> SyncConfig:
    """统一解析路径、ini 文件名、手机端词库清单与运行参数。"""
    env = build_env(conf_path, environ)
    pc_root = _detect_pc_root(env, search_start)
    pc_data = env.get("FLYPY_PC_DATA") or (
        os.path.join(pc_root, "userdata", "data", "flypy") if pc_root else ""
    )
    if not pc_root and pc_data:
        pc_root = _derive_pc_root_from_data(pc_data)
    wind_exe = os.path.join(pc_root, "wind_input.exe") if pc_root else ""

    phone_dir = _detect_phone_dir(env, search_start)
    cli_ini = getattr(args, "ini", None) if args is not None else None
    webdav_ini = cli_ini or env.get("FLYPY_WEBDAV_INI") or (
        os.path.join(phone_dir, "ime.android.ini") if phone_dir else ""
    )
    cloud_subdir = env.get("FLYPY_CLOUD_SUBDIR", "小鹤音形")

    # 先从 ime.android.ini 读取真实的 sysuserpath / sysautowordpath，再组装文件清单
    user_name, auto_name = load_phone_filenames(webdav_ini)

    explicit: List[str] = []
    if env.get("FLYPY_PHONE_FILES", "").strip():
        explicit = _split_list(env["FLYPY_PHONE_FILES"])
    elif PHONE_SYNC_FILES:
        for item in PHONE_SYNC_FILES:
            explicit.extend(_split_list(str(item)))

    no_auto = bool(getattr(args, "no_auto", False)) if args is not None else False
    if explicit:
        phone_files = _dedup_preserve(explicit)
    else:
        extra: List[str] = []
        if env.get("FLYPY_PHONE_EXTRA_FILES"):
            extra.extend(_split_list(env["FLYPY_PHONE_EXTRA_FILES"]))
        if args is not None and getattr(args, "extra_file", None):
            for part in args.extra_file:
                extra.extend(_split_list(str(part)))
        auto_list = [user_name]
        if not no_auto:
            auto_list.append(auto_name)
        auto_list.extend(extra)
        phone_files = _dedup_preserve(auto_list)

    return SyncConfig(
        pc_root=pc_root,
        pc_data=pc_data,
        pc_user=os.path.join(pc_data, "user.dict.yaml") if pc_data else "",
        pc_shadow=os.path.join(pc_data, "shadow.dict.yaml") if pc_data else "",
        wind_exe=wind_exe,
        phone_dir=phone_dir,
        phone_pc=os.path.join(phone_dir, PC_DICT_FILENAME) if phone_dir else "",
        webdav_ini=webdav_ini,
        cloud_subdir=cloud_subdir,
        phone_user_name=user_name,
        phone_auto_name=auto_name,
        phone_files=phone_files,
        backup_root=BACKUP_ROOT,
        cloud_cache=CLOUD_CACHE,
        backup_keep=_parse_int_env(env, "FLYPY_BACKUP_KEEP", DEFAULT_BACKUP_KEEP, min_val=0),
        default_pin_pos=_parse_int_env(env, "FLYPY_PIN_POS", DEFAULT_PIN_POS, min_val=0),
        env=env,
    )


# ---------------------------------------------------------------- WebDAV 直连

RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}


def build_webdav_base(server: str, basedir: str = "", subdir: str = "小鹤音形") -> str:
    """安全拼接 WebDAV 目录 URL：过滤空段、对每一段独立做 URL 编码，杜绝双斜杠。"""
    root = server.rstrip("/")
    segments: List[str] = []
    for raw_part in (basedir, subdir):
        if not raw_part:
            continue
        for seg in raw_part.replace("\\", "/").split("/"):
            seg = seg.strip()
            if seg:
                segments.append(urllib.parse.quote(seg, safe=""))
    if not segments:
        return root + "/"
    return root + "/" + "/".join(segments) + "/"


def _describe_http_error(code: int, url: str) -> str:
    hints = {
        401: "WebDAV 认证失败（HTTP 401）：请检查账号与应用密码（坚果云需用第三方应用密码，不是登录密码）",
        403: "WebDAV 拒绝访问（HTTP 403）：请检查账号权限或服务端限制",
        404: "WebDAV 路径不存在（HTTP 404）：请检查 server / basedir / 云端目录名是否正确，或先在手机端执行一次同步",
        409: "WebDAV 目录冲突/父目录不存在（HTTP 409）：请先在手机端执行一次 WebDAV 同步，或在网盘中创建对应目录",
        429: "WebDAV 请求过于频繁（HTTP 429）：已触发服务端限流（如坚果云频率限制），请稍后再试",
    }
    return hints.get(code, "WebDAV 请求失败（HTTP %d）: %s" % (code, url))


class Cloud:
    def __init__(self, cfg: Dict[str, str], subdir: str = "小鹤音形", retries: int = 3, backoff: float = 1.0):
        self.base = build_webdav_base(cfg["server"], cfg.get("basedir", ""), subdir)
        self.retries = max(1, int(retries))
        self.backoff = max(0.0, float(backoff))
        tok = "%s:%s" % (cfg["username"], cfg["password"])
        self.auth = "Basic " + base64.b64encode(tok.encode("utf-8")).decode("ascii")

    def _req(
        self,
        rel: str,
        method: str = "GET",
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 45,
        allow_404: bool = False,
    ):
        url = self.base + (urllib.parse.quote(rel, safe="") if rel else "")
        h = {"Authorization": self.auth}
        if headers:
            h.update(headers)

        last_err: Optional[Exception] = None
        for attempt in range(self.retries):
            req = urllib.request.Request(url, data=data, method=method, headers=h)
            try:
                return urllib.request.urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as e:
                if allow_404 and e.code == 404:
                    return None
                last_err = e
                if e.code in RETRYABLE_HTTP_CODES and attempt + 1 < self.retries:
                    time.sleep(self.backoff * (2 ** attempt))
                    continue
                raise WebDAVError(_describe_http_error(e.code, url)) from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = e
                if attempt + 1 < self.retries:
                    time.sleep(self.backoff * (2 ** attempt))
                    continue
                reason = getattr(e, "reason", e)
                raise WebDAVError("WebDAV 网络连接失败（%s）：请检查网络或服务器地址 %s" % (reason, self.base)) from e
        raise WebDAVError("WebDAV 请求失败: %s" % last_err)

    def get(self, rel: str) -> Optional[bytes]:
        r = self._req(rel, method="GET", allow_404=True)
        if r is None:
            return None
        with r:
            return r.read()

    def put(self, rel: str, payload: bytes) -> int:
        with self._req(rel, "PUT", payload, {"Content-Type": "application/octet-stream"}) as r:
            return r.status

    def check_connection(self, timeout: int = 15) -> Tuple[bool, str]:
        """测试 WebDAV 连通性与凭据是否有效（供 flypy_setup.py 调用）。"""
        body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>'
        )
        try:
            with self._req("", "PROPFIND", body, {"Depth": "0", "Content-Type": "application/xml"}, timeout=timeout) as r:
                return True, "连接成功（HTTP %s）" % r.status
        except WebDAVError as e:
            return False, str(e)


def cloud_pull_files(
    cloud: Cloud,
    cfg: SyncConfig,
    out: List[str],
    dry_run: bool = False,
    target_dir: Optional[str] = None,
) -> Tuple[str, Optional[bytes]]:
    """把手机端词库与云端现有 pc词库.txt 下载到目标目录，返回 (目录路径, 云端旧 pc词库字节或 None)。

    dry_run=True 时仍执行只读 GET 到临时目录，保证 diff 结果与真实云端一致，不污染 _cloud 缓存。
    """
    dest_dir = target_dir or cfg.cloud_cache
    os.makedirs(dest_dir, exist_ok=True)
    names = list(cfg.phone_files)
    got = 0
    missing_hint = False

    for name in names:
        data = cloud.get(name)
        dest = os.path.join(dest_dir, name)
        if data is None:
            # 清理缓存中可能残留的旧文件，避免云端已删除的文件幽灵复活
            if not dry_run and os.path.exists(dest):
                try:
                    os.remove(dest)
                except OSError:
                    pass
            log("  [云端] 云端没有 %s，跳过" % name, out)
            if not missing_hint:
                log("        如果手机端有该文件却没传上来：请检查手机端 ime.android.ini [webdav] 的", out)
                log("        upwhitefilter（上传白名单）是否放行它（例如包含 词库.txt 或列出文件名）", out)
                missing_hint = True
            continue
        write_bytes_atomic(dest, data)
        old = os.path.join(cfg.phone_dir, name) if cfg.phone_dir else ""
        tag = ""
        if old and os.path.exists(old):
            try:
                with open(old, "rb") as f:
                    tag = "  (与本地坚果云镜像%s)" % (
                        "一致" if f.read() == data else "不同，以云端为准"
                    )
            except OSError:
                pass
        prefix = "(dry-run 只读拉取) " if dry_run else ""
        log("  [云端] %s已下载 %s  %d 字节%s" % (prefix, name, len(data), tag), out)
        got += 1

    # 同步拉取云端现有 pc词库.txt，供 status 展示、push 无变更判断与写前备份使用
    remote_pc_bytes = cloud.get(PC_DICT_FILENAME)
    pc_cache_path = os.path.join(dest_dir, PC_DICT_FILENAME)
    if remote_pc_bytes is not None:
        write_bytes_atomic(pc_cache_path, remote_pc_bytes)
    elif not dry_run and os.path.exists(pc_cache_path):
        try:
            os.remove(pc_cache_path)
        except OSError:
            pass

    if not got:
        raise SystemExit("云端取不到任何词库文件（%s），请检查手机端上传白名单或 WebDAV 配置" % ", ".join(names))
    return dest_dir, remote_pc_bytes


def cloud_push_file(cloud: Cloud, path: str, out: List[str], dry_run: bool = False) -> bool:
    """把 pc词库.txt 直接传到云端。"""
    if dry_run:
        size = os.path.getsize(path) if path and os.path.exists(path) else 0
        log("  [云端] (dry-run) 将上传 %s %d 字节到 %s" % (PC_DICT_FILENAME, size, cloud.base), out)
        return True
    if not path or not os.path.exists(path):
        raise SystemExit("找不到要上传的文件: %s" % path)
    with open(path, "rb") as f:
        payload = f.read()
    status = cloud.put(PC_DICT_FILENAME, payload)
    log("  [云端] 已上传 %s  %d 字节  HTTP %s" % (PC_DICT_FILENAME, len(payload), status), out)
    return 200 <= status < 300


# ---------------------------------------------------------------- 手机端读写
#
# 手机端格式（2.3.用户词库.txt）：
#   加词     词条<TAB>编码
#   加到首选 词条<TAB>编码#固
#   删词     词条<TAB>编码#删
#   替换快符 词条<TAB>编码#\      （安卓端快符替换规则，不向 PC 同步）
# 注释行以 -- 开头；配置命令/动态宏以 $ 开头（如 $cmd / $ddcmd / $date）；[a|b|c]@... 为快捷模板。

def parse_phone_line(ln: str) -> Optional[Tuple[str, str, str]]:
    """返回 (word, code, action) 或 None。"""
    line = ln.rstrip("\r\n")
    if not line.strip():
        return None
    stripped = line.lstrip()
    if stripped.startswith("--") or stripped.startswith("$") or stripped.startswith("["):
        return None
    if "\t" not in line:
        return None
    parts = line.split("\t")
    left = parts[0].strip()
    right = parts[1].strip()
    if not left or not right:
        return None
    # 词条本身以 $ 开头（如动态宏）也跳过
    if left.startswith("$"):
        return None
    action = ADD
    if right.endswith(MARK_DEL):
        action, right = DEL, right[: -len(MARK_DEL)].strip()
    elif right.endswith(MARK_PIN):
        action, right = PIN, right[: -len(MARK_PIN)].strip()
    elif right.endswith(MARK_FIX):
        # 手机端替换快符规则与 PC 词库语义不同，跳过避免污染 PC 编码
        return None
    if not right:
        return None
    return left, right, action


def read_phone(path: str) -> Tuple[Dict[Tuple[str, str], str], Dict]:
    """返回 (dict[(word, code)] = action, 统计信息)。"""
    entries: Dict[Tuple[str, str], str] = {}
    dropped: List[str] = []
    if not path or not os.path.exists(path):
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
        if (w, c) not in entries or ACTION_RANK[a] > ACTION_RANK[entries[(w, c)]]:
            entries[(w, c)] = a
    return entries, {"exists": True, "bom": bom, "dropped": dropped}


def format_phone_bytes(entries: Dict[Tuple[str, str], str]) -> bytes:
    """把词条字典序列化为 UTF-8 BOM + LF 字节流（按编码、词条排序）。"""
    lines: List[str] = []
    for (w, c), a in sorted(entries.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if a == DEL:
            lines.append("%s\t%s%s" % (w, c, MARK_DEL))
        elif a == PIN:
            lines.append("%s\t%s%s" % (w, c, MARK_PIN))
        else:
            lines.append("%s\t%s" % (w, c))
    body = ("\n".join(lines) + "\n") if lines else ""
    return b"\xef\xbb\xbf" + body.encode("utf-8")


def write_phone(path: str, entries: Dict[Tuple[str, str], str], dry_run: bool = False) -> Tuple[int, bytes]:
    """按 词条\\t编码 写回，保留 BOM，LF 行尾，返回 (条数, 序列化字节)。"""
    payload = format_phone_bytes(entries)
    if not dry_run:
        write_bytes_atomic(path, payload)
    return len(entries), payload


# ---------------------------------------------------------------- PC 端读写
#
# user.dict.yaml  : 表头 --- 到 ...，正文 编码<TAB>词条<TAB>权重
# shadow.dict.yaml: 表头 --- 到 ...，正文 编码<TAB>词条<TAB>动作<TAB>位置<TAB>候选号

def split_header(text: str) -> Tuple[List[str], List[str]]:
    """把文件拆成 (表头行列表, 正文行列表)。"""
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


def _parse_columns(header: List[str], default_cols: List[str]) -> List[str]:
    for ln in header:
        s = ln.strip()
        if s.startswith("columns:"):
            raw = s.split(":", 1)[1].strip().strip("[]")
            parsed = [x.strip() for x in raw.split(",") if x.strip()]
            if parsed:
                return parsed
            break
    return list(default_cols)


def read_pc_user(path: str) -> Tuple[Dict[Tuple[str, str], str], List[str], Dict]:
    """返回 ({(word, code): weight_str}, header_lines, meta)。"""
    entries: Dict[Tuple[str, str], str] = {}
    if not path or not os.path.exists(path):
        return entries, list(USER_HEADER_DEFAULT), {"exists": False}
    text, _ = read_text(path)
    header, body = split_header(text)
    cols = _parse_columns(header, ["code", "text", "weight"])
    for ln in body:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) < 2:
            continue
        row = {name: unesc(parts[i].strip()) if i < len(parts) else "" for i, name in enumerate(cols)}
        code = row.get("code", "")
        word = row.get("text", "")
        weight = row.get("weight", "")
        if word and code:
            entries[(word, code)] = weight
    return entries, (header or list(USER_HEADER_DEFAULT)), {"exists": True}


def read_pc_shadow(path: str) -> Tuple[Dict[Tuple[str, str], ShadowEntry], List[str]]:
    """返回 ({(word, code): ShadowEntry}, header_lines)，完整保留 position（含 0）与 cand_id。"""
    out: Dict[Tuple[str, str], ShadowEntry] = {}
    if not path or not os.path.exists(path):
        return out, list(SHADOW_HEADER_DEFAULT)
    text, _ = read_text(path)
    header, body = split_header(text)
    cols = _parse_columns(header, ["code", "text", "action", "position", "cand_id"])
    for ln in body:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        parts = ln.split("\t")
        row = {name: unesc(parts[i].strip()) if i < len(parts) else "" for i, name in enumerate(cols)}
        code, word = row.get("code", ""), row.get("text", "")
        act = row.get("action", "").strip()
        act = PC_ACTIONS.get(act, act)
        if not word or not code or act not in (DEL, PIN):
            continue
        pos_s = row.get("position", "").strip()
        cand_id = row.get("cand_id", "").strip()
        if act == PIN:
            pos: Optional[int] = int(pos_s) if pos_s.isdigit() else DEFAULT_PIN_POS
        else:
            pos = None
        out[(word, code)] = ShadowEntry(action=act, position=pos, cand_id=cand_id)
    return out, (header or list(SHADOW_HEADER_DEFAULT))


def format_pc_user(header: List[str], entries: Dict[Tuple[str, str], str]) -> str:
    body: List[str] = []
    for (w, c), weight in sorted(entries.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        w_out = weight if weight != "" else "0"
        body.append("%s\t%s\t%s" % (esc(c), esc(w), esc(w_out)))
    return "\n".join([h.rstrip("\r\n") for h in header] + body) + "\n"


def format_pc_shadow(header: List[str], items: Dict[Tuple[str, str], ShadowEntry]) -> str:
    body: List[str] = []
    for (w, c), entry in sorted(items.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if entry.action == PIN:
            pos = DEFAULT_PIN_POS if entry.position is None else int(entry.position)
            body.append("%s\t%s\tpin\t%d\t%s" % (esc(c), esc(w), pos, esc(entry.cand_id)))
        else:
            body.append("%s\t%s\t%s\t\t%s" % (esc(c), esc(w), PC_DEL, esc(entry.cand_id)))
    return "\n".join([h.rstrip("\r\n") for h in header] + body) + "\n"


def write_pc_user(path: str, header: List[str], entries: Dict[Tuple[str, str], str], dry_run: bool = False) -> int:
    text = format_pc_user(header, entries)
    if not dry_run:
        write_text_atomic(path, text)
    return len(entries)


def write_pc_shadow(path: str, header: List[str], items: Dict[Tuple[str, str], ShadowEntry], dry_run: bool = False) -> int:
    text = format_pc_shadow(header, items)
    if not dry_run:
        write_text_atomic(path, text)
    return len(items)


# ---------------------------------------------------------------- 热生效

def build_winddict(
    user_entries: Dict[Tuple[str, str], str],
    shadow_entries: Dict[Tuple[str, str], ShadowEntry],
) -> str:
    """根据内存结构直接生成 WindDict 导入文件（避免重复解析表头/注释）。"""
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
    for (w, c), weight in sorted(user_entries.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        w_out = weight if weight != "" else "0"
        out.append("%s\t%s\t%s\t" % (esc(c), esc(w), esc(w_out)))
    out.append("--- !shadow")
    for (w, c), entry in sorted(shadow_entries.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        act = "del" if entry.action == DEL else entry.action
        pos = "" if entry.action != PIN else str(DEFAULT_PIN_POS if entry.position is None else int(entry.position))
        out.append("%s\t%s\t%s\t%s\t%s" % (act, esc(c), esc(w), pos, esc(entry.cand_id)))
    return "\n".join(out) + "\n"


def apply_pc(
    cfg: SyncConfig,
    user_entries: Dict[Tuple[str, str], str],
    shadow_entries: Dict[Tuple[str, str], ShadowEntry],
    out: List[str],
    dry_run: bool = False,
) -> bool:
    """让服务立刻重载词库（不用重启）：走 CLI dict import --replace。"""
    if not cfg.wind_exe or not os.path.exists(cfg.wind_exe):
        log("  [热生效] 找不到 wind_input.exe，跳过", out)
        return False
    payload = build_winddict(user_entries, shadow_entries)
    if dry_run:
        log("  [热生效] (dry-run) 将调用 dict import --replace", out)
        return True
    fd, tmp = tempfile.mkstemp(prefix="flypy-import-", suffix=".yaml")
    os.close(fd)
    try:
        write_text_atomic(tmp, payload)
        r = subprocess.run(
            [cfg.wind_exe, "dict", "import", "flypy", tmp, "--replace", "--sections", "userWords,shadow"],
            capture_output=True,
            timeout=60,
        )
        if r.returncode == 0:
            log("  [热生效] 已让输入法立即重载（无需重启）", out)
            return True
        detail = (r.stderr or r.stdout or b"").decode("utf-8", errors="replace").strip()
        log("  [热生效] 失败 rc=%d，请手动重启服务或下次唤出候选窗再试" % r.returncode, out)
        if detail:
            log("  [热生效] 输出: %s" % detail[:300], out)
        return False
    except Exception as e:
        log("  [热生效] 异常: %s" % e, out)
        return False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- 合并与动作

def collect_phone(cfg: SyncConfig, src_dir: Optional[str] = None) -> Dict:
    d = src_dir or cfg.phone_dir
    names = list(cfg.phone_files)
    info: Dict = {"files": {}, "merged": {}, "auto": {}, "manual": {}, "extras": {}}
    for name in names:
        entries, meta = read_phone(os.path.join(d, name) if d else "")
        info["files"][name] = (entries, meta)
    merged: Dict[Tuple[str, str], str] = {}
    for name in names:
        entries = info["files"][name][0]
        for k, v in entries.items():
            if k not in merged or ACTION_RANK.get(v, 0) > ACTION_RANK.get(merged[k], 0):
                merged[k] = v
    info["merged"] = merged
    info["auto"] = info["files"].get(cfg.phone_auto_name, ({}, {}))[0]
    info["manual"] = info["files"].get(cfg.phone_user_name, ({}, {}))[0]
    info["extras"] = {
        n: info["files"][n] for n in names
        if n not in (cfg.phone_user_name, cfg.phone_auto_name)
    }
    return info


def compute_pull_merge(
    ph: Dict[Tuple[str, str], str],
    pc_adds: Dict[Tuple[str, str], str],
    pc_shadow: Dict[Tuple[str, str], ShadowEntry],
    default_pin_pos: int = DEFAULT_PIN_POS,
) -> Tuple[Dict[Tuple[str, str], str], Dict[Tuple[str, str], ShadowEntry], List[Tuple[str, str]]]:
    """纯函数计算 pull 合并结果，返回 (merged_adds, merged_shadow, conflicts)。

    - 保留 PC 原有词条的 weight
    - 保留 PC 已有 pin 的 position 与 cand_id（避免把 position=0 覆盖成 1）
    - 记录 PC delete 与手机 add/pin 的冲突，便于日志提醒
    """
    merged_adds = dict(pc_adds)
    merged_shadow = dict(pc_shadow)
    conflicts: List[Tuple[str, str]] = []

    for k, act in ph.items():
        if act in (ADD, PIN):
            if k not in merged_adds:
                merged_adds[k] = "0"
            if act == PIN:
                existing = merged_shadow.get(k)
                if existing is not None and existing.action == PIN:
                    # 保留 PC 已设置的 position / cand_id
                    pass
                else:
                    merged_shadow[k] = ShadowEntry(action=PIN, position=default_pin_pos)
            elif k in merged_shadow and merged_shadow[k].action == DEL:
                # PC 已删、手机仍为加词：保留 PC 删词并记录冲突提示
                conflicts.append(k)
        elif act == DEL:
            merged_adds.pop(k, None)
            existing = merged_shadow.get(k)
            cand_id = existing.cand_id if existing is not None else ""
            merged_shadow[k] = ShadowEntry(action=DEL, position=None, cand_id=cand_id)

    # shadow 里标记为 del 的不该同时存在于 user.dict.yaml
    for k, entry in merged_shadow.items():
        if entry.action == DEL:
            merged_adds.pop(k, None)

    return merged_adds, merged_shadow, conflicts


def compute_push_entries(
    pc_adds: Dict[Tuple[str, str], str],
    pc_shadow: Dict[Tuple[str, str], ShadowEntry],
    ph: Dict[Tuple[str, str], str],
) -> Dict[Tuple[str, str], str]:
    """纯函数计算需要导出到 pc词库.txt 的增量词条。"""
    allexp: Dict[Tuple[str, str], str] = {}
    # 1) 加词：手机端完全没有该词才推
    for k in pc_adds:
        if k not in ph:
            allexp[k] = ADD
    # 2) 删词：手机端还没删的才推
    for k, entry in pc_shadow.items():
        if entry.action == DEL and ph.get(k) != DEL:
            allexp[k] = DEL
    # 3) 置顶：手机端还不是 #固 的才推
    for k, entry in pc_shadow.items():
        if entry.action == PIN and ph.get(k) != PIN:
            allexp[k] = PIN
    return allexp


def cmd_status(
    cfg: SyncConfig,
    src_dir: Optional[str],
    out: List[str],
    verbose: bool = False,
    detail_out: Optional[List[str]] = None,
) -> int:
    phone = collect_phone(cfg, src_dir)
    pc_adds, _, _ = read_pc_user(cfg.pc_user)
    pc_shadow, _ = read_pc_shadow(cfg.pc_shadow)

    ph = phone["merged"]
    ph_add = sum(1 for v in ph.values() if v == ADD)
    ph_del = sum(1 for v in ph.values() if v == DEL)
    ph_pin = sum(1 for v in ph.values() if v == PIN)
    pc_pin = sum(1 for e in pc_shadow.values() if e.action == PIN)
    pc_del = sum(1 for e in pc_shadow.values() if e.action == DEL)

    pc_dict_path = os.path.join(src_dir, PC_DICT_FILENAME) if src_dir else cfg.phone_pc
    log("=== 手机端 (%s) ===" % (src_dir or cfg.phone_dir), out)
    for name, (entries, meta) in phone["files"].items():
        note = "" if meta.get("exists", True) else "  (文件不存在，跳过)"
        log("  %s: %d 条%s" % (name, len(entries), note), out)
    log("  加词 %d / 删词 %d / 首选 %d" % (ph_add, ph_del, ph_pin), out)
    if pc_dict_path and os.path.exists(pc_dict_path):
        log("  %s: 存在 %d 条" % (PC_DICT_FILENAME, len(read_phone(pc_dict_path)[0])), out)
    else:
        log("  %s: 尚未创建" % PC_DICT_FILENAME, out)

    log("=== PC 端 (%s) ===" % cfg.pc_data, out)
    log("  user.dict.yaml  : %d 条加词" % len(pc_adds), out)
    log(
        "  shadow.dict.yaml: %s"
        % (
            "%d 条（固定 %d / 隐藏 %d）" % (len(pc_shadow), pc_pin, pc_del)
            if os.path.exists(cfg.pc_shadow)
            else "尚未创建"
        ),
        out,
    )

    # 准确计算双向待同步差异
    merged_adds, merged_shadow, _ = compute_pull_merge(ph, pc_adds, pc_shadow, cfg.default_pin_pos)
    pull_add_diff = sorted(set(merged_adds) - set(pc_adds))
    pull_rm_diff = sorted(set(pc_adds) - set(merged_adds))
    pull_shadow_diff = sorted(
        k for k, e in merged_shadow.items()
        if k not in pc_shadow or pc_shadow[k].action != e.action
    )
    pull_changes = sorted(set(pull_add_diff) | set(pull_rm_diff) | set(pull_shadow_diff))
    push_entries = compute_push_entries(pc_adds, pc_shadow, ph)

    log("=== 差异 ===", out)
    log("  手机 -> PC (需要 pull): %d 项变更（新增 %d / 移除 %d / shadow 变更 %d）"
        % (len(pull_changes), len(pull_add_diff), len(pull_rm_diff), len(pull_shadow_diff)), out)
    log("  PC -> 手机 (需要 push): %d 条（加 %d / 删 %d / 固 %d）"
        % (
            len(push_entries),
            sum(1 for v in push_entries.values() if v == ADD),
            sum(1 for v in push_entries.values() if v == DEL),
            sum(1 for v in push_entries.values() if v == PIN),
        ), out)

    details: List[str] = []
    if pull_changes:
        details.append("\n-- 手机 -> PC 待同步 --")
        for (w, c) in pull_changes:
            details.append("  %s\t%s\t%s" % (w, c, ph.get((w, c), "")))
    if push_entries:
        details.append("\n-- PC -> 手机 待导出 --")
        for (w, c) in sorted(push_entries, key=lambda k: (k[1], k[0]))[:400]:
            details.append("  %s\t%s\t%s" % (w, c, push_entries[(w, c)]))

    if verbose:
        for line in details:
            log(line, out)
    elif detail_out is not None:
        detail_out.extend(details)
    return 0


def cmd_pull(
    cfg: SyncConfig,
    src_dir: Optional[str],
    out: List[str],
    backup_mgr: BackupManager,
    dry_run: bool = False,
    no_backup: bool = False,
) -> int:
    """手机 -> PC。"""
    phone = collect_phone(cfg, src_dir)
    ph = phone["merged"]
    pc_adds, header_u, meta_u = read_pc_user(cfg.pc_user)
    pc_shadow, header_s = read_pc_shadow(cfg.pc_shadow)

    merged_adds, merged_shadow, conflicts = compute_pull_merge(
        ph, pc_adds, pc_shadow, cfg.default_pin_pos
    )
    user_changed = (merged_adds != pc_adds) or (not meta_u.get("exists") and bool(merged_adds))
    shadow_changed = (merged_shadow != pc_shadow) or (
        not os.path.exists(cfg.pc_shadow) and bool(merged_shadow)
    )

    log("[pull] 手机 -> PC", out)
    log(
        "  手机端总词条 %d（加 %d / 删 %d / 固 %d）"
        % (
            len(ph),
            sum(1 for v in ph.values() if v in (ADD, PIN)),
            sum(1 for v in ph.values() if v == DEL),
            sum(1 for v in ph.values() if v == PIN),
        ),
        out,
    )
    log("  user.dict.yaml   : %d -> %d" % (len(pc_adds), len(merged_adds)), out)
    log("  shadow.dict.yaml : %d -> %d" % (len(pc_shadow), len(merged_shadow)), out)
    if conflicts:
        sample = "、".join("%s(%s)" % (w, c) for w, c in sorted(conflicts)[:5])
        more = " 等 %d 条" % len(conflicts) if len(conflicts) > 5 else ""
        log("  [提示] 发现 %d 条冲突（PC 端已删但手机端仍为加词，已保留 PC 端删除）：%s%s"
            % (len(conflicts), sample, more), out)

    if not user_changed and not shadow_changed:
        log("  (PC 端无变更，跳过写入与热生效)", out)
        return 0

    if dry_run:
        log("  (dry-run，未写入)", out)
        return 0

    if not no_backup:
        if user_changed:
            b = backup_mgr.backup_file(cfg.pc_user)
            if b:
                log("  已备份 -> %s" % b, out)
        if shadow_changed:
            b = backup_mgr.backup_file(cfg.pc_shadow)
            if b:
                log("  已备份 -> %s" % b, out)

    if user_changed:
        write_pc_user(cfg.pc_user, header_u, merged_adds)
    if shadow_changed:
        if merged_shadow or os.path.exists(cfg.pc_shadow):
            write_pc_shadow(cfg.pc_shadow, header_s, merged_shadow)

    apply_pc(cfg, merged_adds, merged_shadow, out)
    log("  完成。", out)
    return 0


def cmd_push(
    cfg: SyncConfig,
    src_dir: Optional[str],
    out: List[str],
    backup_mgr: BackupManager,
    target_path: Optional[str] = None,
    remote_out: bool = False,
    prev_remote_bytes: Optional[bytes] = None,
    dry_run: bool = False,
    no_backup: bool = False,
) -> Tuple[int, bool]:
    """PC -> 手机（写入 pc词库.txt）。返回 (rc, changed)。"""
    pc_adds, _, _ = read_pc_user(cfg.pc_user)
    pc_shadow, _ = read_pc_shadow(cfg.pc_shadow)
    phone = collect_phone(cfg, src_dir)
    ph = phone["merged"]

    allexp = compute_push_entries(pc_adds, pc_shadow, ph)
    n_add = sum(1 for v in allexp.values() if v == ADD)
    n_del = sum(1 for v in allexp.values() if v == DEL)
    n_pin = sum(1 for v in allexp.values() if v == PIN)

    log("[push] PC -> 手机 (%s)" % PC_DICT_FILENAME, out)
    log(
        "  PC 端加词 %d 条 / 删除 %d 条 / 置顶 %d 条"
        % (
            len(pc_adds),
            sum(1 for e in pc_shadow.values() if e.action == DEL),
            sum(1 for e in pc_shadow.values() if e.action == PIN),
        ),
        out,
    )
    log("  手机端已有 %d 条（已在手机端的不重复导出）" % len(ph), out)
    log("  本次导出 %s: %d 条（加 %d / 删 %d / 固 %d）" % (PC_DICT_FILENAME, len(allexp), n_add, n_del, n_pin), out)

    target = target_path or cfg.phone_pc
    new_bytes = format_phone_bytes(allexp)

    # 判断是否与当前已存在文件一致（云端模式与云端旧版比，本地模式与本地文件比）
    prev_bytes: Optional[bytes] = None
    if remote_out:
        prev_bytes = prev_remote_bytes
    elif target and os.path.exists(target):
        try:
            with open(target, "rb") as f:
                prev_bytes = f.read()
        except OSError:
            prev_bytes = None

    if prev_bytes is not None and prev_bytes == new_bytes:
        log("  (%s 无变更，跳过写入%s)" % (PC_DICT_FILENAME, "与上传" if remote_out else ""), out)
        return 0, False

    if dry_run:
        log("  (dry-run，未写入)", out)
        return 0, True

    if not no_backup:
        if remote_out:
            b = backup_mgr.backup_bytes(PC_DICT_FILENAME, prev_remote_bytes)
        else:
            b = backup_mgr.backup_file(target)
        if b:
            log("  已备份 -> %s" % b, out)

    write_phone(target, allexp)
    if remote_out:
        log("  完成。", out)
    else:
        log("  完成。把 %s 交给坚果云自动上传即可。" % PC_DICT_FILENAME, out)
    return 0, True


# ---------------------------------------------------------------- 日志文件辅助

def _write_log_dir(log_dir: str, run_stamp: str, lines: List[str], keep: int = 30) -> str:
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "sync-%s.log" % run_stamp)
    write_text_atomic(log_path, "\n".join(lines) + "\n")
    write_text_atomic(os.path.join(log_dir, "last-report.txt"), "\n".join(lines) + "\n")
    if keep > 0:
        logs = sorted(
            (f for f in os.listdir(log_dir) if f.startswith("sync-") and f.endswith(".log")),
            reverse=True,
        )
        for old in logs[keep:]:
            try:
                os.remove(os.path.join(log_dir, old))
            except OSError:
                pass
    return log_path


# ---------------------------------------------------------------- 入口

def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="小鹤音形双端词库同步工具（安卓端 <-> 清风便携版 PC 端）")
    ap.add_argument("action", nargs="?", default="status", choices=["status", "pull", "push", "sync"])
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写入本地/不上传云端")
    ap.add_argument("--no-backup", action="store_true", help="跳过写前备份")
    ap.add_argument("--no-auto", action="store_true", help="忽略手机端自动词库")
    ap.add_argument("--report", default=None, help="把同步报告写入 UTF-8 文件")
    ap.add_argument("--log-dir", default=None, help="把日志写入该目录并自动轮转保留最近 30 份")
    ap.add_argument("-v", "--verbose", action="store_true", help="status 时在终端输出详细差异清单")
    ap.add_argument("--remote", action="store_true", help="走 WebDAV 直连云端（不依赖坚果云客户端）")
    ap.add_argument("--ini", default=None, help="指定 ime.android.ini 路径")
    ap.add_argument(
        "--extra-file",
        action="append",
        default=[],
        help="额外要同步的手机端词库文件名，可重复；也可用环境变量 FLYPY_PHONE_EXTRA_FILES（逗号分隔）",
    )
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    cfg = resolve_config(args)

    if not cfg.pc_data or not os.path.isdir(cfg.pc_data):
        sys.exit(
            "找不到 PC 词库目录。请设置环境变量 FLYPY_PC_ROOT 指向清风便携版的 WindInput 目录，\n"
            "或 FLYPY_PC_DATA 直接指向 userdata\\data\\flypy（也可运行 一键配置.bat）"
        )

    cloud: Optional[Cloud] = None
    if args.remote:
        webdav_cfg = load_webdav(cfg.webdav_ini, cfg.env)
        cloud = Cloud(webdav_cfg, subdir=cfg.cloud_subdir)
    elif not cfg.phone_dir or not os.path.isdir(cfg.phone_dir):
        sys.exit(
            "找不到手机端词库目录。请设置环境变量 FLYPY_PHONE_DIR 指向坚果云同步的「小鹤音形」目录，\n"
            "或加 --remote --ini <ime.android.ini 路径> 走 WebDAV 直连"
        )

    run_stamp = stamp()
    backup_mgr = BackupManager(root=cfg.backup_root, keep=cfg.backup_keep, run_stamp=run_stamp)
    out: List[str] = []
    detail_out: List[str] = []
    rc = 0
    src_dir: Optional[str] = None
    out_pc: Optional[str] = None
    prev_remote_pc: Optional[bytes] = None
    tmp_dry_dir: Optional[str] = None

    try:
        if args.remote and cloud is not None:
            log("[云端] %s" % cloud.base, out)
            log(
                "[提示] 手机端 WebDAV：upwhitefilter 需放行 %s；downwhitefilter 需放行 %s"
                % (", ".join(cfg.phone_files), PC_DICT_FILENAME),
                out,
            )
            if args.dry_run:
                tmp_dry_dir = tempfile.mkdtemp(prefix="flypy-dry-")
                src_dir, prev_remote_pc = cloud_pull_files(cloud, cfg, out, dry_run=True, target_dir=tmp_dry_dir)
            else:
                src_dir, prev_remote_pc = cloud_pull_files(cloud, cfg, out, dry_run=False)
            out_pc = os.path.join(src_dir, PC_DICT_FILENAME)
            log("", out)

        push_changed = False
        if args.action == "status":
            rc = cmd_status(cfg, src_dir, out, verbose=args.verbose, detail_out=detail_out)
        elif args.action == "pull":
            rc = cmd_pull(cfg, src_dir, out, backup_mgr, dry_run=args.dry_run, no_backup=args.no_backup)
        elif args.action == "push":
            rc, push_changed = cmd_push(
                cfg, src_dir, out, backup_mgr,
                target_path=out_pc, remote_out=args.remote,
                prev_remote_bytes=prev_remote_pc,
                dry_run=args.dry_run, no_backup=args.no_backup,
            )
        else:
            rc = cmd_pull(cfg, src_dir, out, backup_mgr, dry_run=args.dry_run, no_backup=args.no_backup)
            log("", out)
            rc_push, push_changed = cmd_push(
                cfg, src_dir, out, backup_mgr,
                target_path=out_pc, remote_out=args.remote,
                prev_remote_bytes=prev_remote_pc,
                dry_run=args.dry_run, no_backup=args.no_backup,
            )
            rc = rc_push or rc

        if args.remote and cloud is not None and args.action in ("push", "sync") and push_changed:
            log("", out)
            ok = cloud_push_file(cloud, out_pc or cfg.phone_pc, out, dry_run=args.dry_run)
            if not ok:
                rc = 1

        if not args.dry_run and not args.no_backup:
            pruned = backup_mgr.prune()
            if pruned:
                log("  [备份] 已清理 %d 份过期备份（保留最近 %d 份）" % (len(pruned), cfg.backup_keep), out)

    except WebDAVError as e:
        log("[错误] %s" % e, out)
        rc = 1
    finally:
        if tmp_dry_dir:
            shutil.rmtree(tmp_dry_dir, ignore_errors=True)

    full_report = out + detail_out
    if args.report:
        write_text_atomic(args.report, "\n".join(full_report) + "\n")
        print("report -> %s" % args.report)
    if args.log_dir:
        _write_log_dir(args.log_dir, run_stamp, full_report)
    return rc


if __name__ == "__main__":
    sys.exit(main())
