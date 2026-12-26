#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小鹤音形双端同步 · 一键配置向导（AI 辅助生成）

作用：
  1. 找到清风输入法和手机词库目录，写入 flypy_sync.conf（不用手动设环境变量）
  2. 测试 WebDAV 连通性，并生成手机端“一键配置”文本（含 WebDAV 设置、白名单、pc词库挂载位置）
  3. 可选地创建每天定时自动同步计划任务（优先使用 pythonw 静默无黑框运行）

用法：双击 一键配置.bat，或 python flypy_setup.py
"""

import fnmatch
import os
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import flypy_sync as fs

DEFAULT_WEBDAV_FILTERS = {
    "upblockfilter": "binary-mbs|skins|.merge|.bak",
    "upwhitefilter": "词库.txt",
    "downblockfilter": "-win.txt",
    "downwhitefilter": ".",
}

# $cmd(set(k=v;...)) 中会破坏命令解析的字符
CMD_UNSAFE_CHARS = set(";),\t\r\n")


def _ask(prompt: str, default: Optional[str] = None) -> str:
    hint = (" [%s]" % default) if default else ""
    try:
        s = input("%s%s: " % (prompt, hint)).strip()
    except EOFError:
        s = ""
    if not s and default is not None:
        return default
    return s


def _ask_yes(prompt: str, default_yes: bool = True) -> bool:
    s = _ask(prompt + (" [Y/n]" if default_yes else " [y/N]"), "")
    if not s:
        return default_yes
    return s.lower() in ("y", "yes", "是", "1")


def _ask_path(prompt: str, default: Optional[str] = None, check=None) -> str:
    while True:
        s = _ask(prompt, default)
        s = s.strip().strip('"').strip("'")
        if not s:
            print("  路径不能为空。")
            continue
        p = os.path.abspath(s)
        if check and not check(p):
            print("  路径无效（%s），请重新输入。" % p)
            continue
        return p


def _ask_time(prompt: str, default: str = "09:30") -> str:
    while True:
        s = _ask(prompt, default).strip()
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", s)
        if m:
            return "%02d:%02d" % (int(m.group(1)), int(m.group(2)))
        print("  请输入 24 小时制时间，例如 09:30 或 21:00。")


def _pattern_matches(pattern: str, name: str) -> bool:
    """兼容安卓版小鹤 WebDAV 过滤器规则：
    含 * / ? 通配符时按 glob 匹配（如 *词库.txt、*.*）；
    不含通配符时按子串匹配（如 词库.txt、.、-win.txt、.bak）。
    """
    p = (pattern or "").strip()
    if not p or not name:
        return False
    if "*" in p or "?" in p:
        return fnmatch.fnmatch(name, p)
    return p in name


def _merge_filter(existing: str, names: List[str]) -> str:
    """保留原有过滤器条目，只把未被现有规则覆盖的文件名追加进去。"""
    parts = [p.strip() for p in (existing or "").split("|") if p.strip()]
    for n in names:
        if n and not any(_pattern_matches(p, n) for p in parts):
            parts.append(n)
    return "|".join(parts)


def _filter_matches(filter_value: str, name: str) -> Optional[str]:
    for p in [x.strip() for x in (filter_value or "").split("|") if x.strip()]:
        if _pattern_matches(p, name):
            return p
    return None


def _pick_slot(section: Optional[Dict[str, str]], start: int, end: int) -> Tuple[str, bool]:
    """在 [assist_3_mb] / [assoc_mb] 段里找放 pc词库.txt 的位置。

    返回 (槽位名, 是否超出常规范围)。
    已配置过则沿用；否则选 start..end 中第一个空位；若全满则继续向后找空位，绝不静默覆盖已有槽位。
    """
    files = {k: (v or "").strip() for k, v in (section or {}).items() if k.startswith("file")}
    for k, v in files.items():
        if v == fs.PC_DICT_FILENAME:
            return k, False
    for i in range(start, end + 1):
        k = "file%d" % i
        if not files.get(k):
            return k, False
    for i in range(end + 1, end + 30):
        k = "file%d" % i
        if not files.get(k):
            return k, True
    return "file%d" % (end + 1), True


def _find_cmd_unsafe_fields(pairs: List[Tuple[str, str]]) -> List[str]:
    bad: List[str] = []
    for k, v in pairs:
        if any(ch in CMD_UNSAFE_CHARS for ch in v):
            bad.append(k)
    return bad


def _resolve_pythonw() -> Optional[str]:
    """寻找与当前 python 同目录的 pythonw.exe，用于计划任务无黑框运行。"""
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    cand = os.path.join(exe_dir, "pythonw.exe")
    if os.path.isfile(cand):
        return cand
    found = shutil.which("pythonw")
    return found if found and os.path.isfile(found) else None


def _build_schtasks_tr(here: str) -> Tuple[str, str]:
    """构造计划任务命令行，返回 (TR 参数, 展示说明)。"""
    pythonw = _resolve_pythonw()
    sync_py = os.path.join(here, "flypy_sync.py")
    log_dir = os.path.join(here, "_logs")
    if pythonw and os.path.isfile(sync_py):
        tr = '"%s" "%s" sync --remote --log-dir "%s"' % (pythonw, sync_py, log_dir)
        return tr, "pythonw 静默模式（无黑框闪烁）"
    bat_path = os.path.join(here, "同步.bat")
    tr = '"%s" /quiet' % bat_path
    return tr, "批处理静默模式（同步.bat /quiet）"


def main() -> None:
    print()
    print("========== 小鹤音形双端同步 一键配置（AI 生成） ==========")
    print("前提：本机已装清风输入法（小鹤音形方案）；手机端装小鹤音形安卓版。")
    print("如需使用 WebDAV 同步，请准备 WebDAV 地址、账号和密码（坚果云需在网页「第三方应用管理」添加「应用密码」，不是登录密码；其他 WebDAV 服务填对应信息）。")
    print()

    env = fs.build_env()

    # ---------- 1. PC 端清风目录 ----------
    pc_detected = fs._detect_pc_root(env)
    print("[1/4] 清风输入法目录")
    if pc_detected and os.path.isdir(os.path.join(pc_detected, "userdata", "data", "flypy")):
        print("  自动检测到：", pc_detected)
        pc_root = _ask_path(
            "  回车使用，或输入/粘贴新的 WindInput 目录路径",
            pc_detected,
            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")),
        )
    else:
        print("  未自动找到。请找到清风便携版里的 WindInput 文件夹。")
        pc_root = _ask_path(
            "  请输入 WindInput 目录路径",
            None,
            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")),
        )

    # ---------- 2. 手机配置文件 ime.android.ini ----------
    phone_detected = fs._detect_phone_dir(env)
    print()
    print("[2/4] 手机端配置文件 ime.android.ini")
    ini_path = ""
    phone_dir = ""
    if phone_detected and os.path.isdir(phone_detected):
        cand = os.path.join(phone_detected, "ime.android.ini")
        if os.path.isfile(cand):
            print("  自动检测到：", cand)
            s = _ask("  回车使用，或输入其他 ime.android.ini 路径（也可输入所在目录），输入 - 跳过", cand)
            s = s.strip().strip('"').strip("'")
            if s.lower() not in ("-", "skip", "跳过"):
                p = os.path.abspath(s)
                if os.path.isdir(p):
                    p = os.path.join(p, "ime.android.ini")
                if os.path.isfile(p):
                    ini_path = p
                else:
                    print("  路径不存在：", p)
        else:
            print("  检测到手机词库目录，但里面没有 ime.android.ini（默认配置下这是正常的）。")
    else:
        print("  电脑上没有自动检测到 ime.android.ini。")
    if not ini_path:
        print("  如果电脑上还没有：请先把手机上的 ime.android.ini 发到电脑（数据线 / QQ / 微信 / 网盘均可）。")
        print(r"  路径通常在：手机存储\Android\data\cc.flypy.input\files\ime\小鹤音形\ime.android.ini")
        print("  也可以输入 ime.android.ini 所在的整个目录。")
        while not ini_path:
            s = _ask("  请输入 ime.android.ini 的路径或所在目录（输入 - 跳过）")
            s = s.strip().strip('"').strip("'")
            if not s or s.lower() in ("-", "skip", "跳过"):
                print("  ⚠ 没有 ini 就无法知道你已占用的词库槽位：pc词库会按原版默认空位")
                print("    （assist_3_mb-file5 / assoc_mb-file11）写入，可能覆盖你自定义过的槽位。")
                print("    （全新安装、没改过词库槽位的话，这两个默认空位是安全的）")
                if _ask_yes("  仍要按默认槽位继续吗", False):
                    break
                continue
            p = os.path.abspath(s)
            if os.path.isdir(p):
                p = os.path.join(p, "ime.android.ini")
            if os.path.isfile(p):
                ini_path = p
            else:
                print("  找不到 ime.android.ini：", s)

    # 如果 ini 在本地同步目录里，就记下 phone_dir；否则只记 ini 路径（--remote 模式不需要本地目录）
    if ini_path:
        d = os.path.dirname(os.path.abspath(ini_path))
        if (
            (phone_detected and os.path.normcase(d) == os.path.normcase(os.path.abspath(phone_detected)))
            or os.path.basename(d) == "小鹤音形"
        ):
            phone_dir = d

    sections: Dict[str, Dict[str, str]] = {}
    if ini_path and os.path.isfile(ini_path):
        try:
            sections = fs.read_ini_sections(ini_path)
        except OSError:
            sections = {}
    webdav = dict(sections.get("webdav", {}))
    ime = sections.get("ime", {})

    # ---------- 3. WebDAV 设置与连通性验证 ----------
    print()
    print("[3/4] WebDAV 同步配置")
    if not sections:
        print("  没有读到 ime.android.ini（正常：还没配置过同步时可能没有）。下面直接输入 WebDAV 信息，")
        print("  坚果云或其他 WebDAV 服务都可以；填完会写进 flypy_sync.conf。")

    found = {
        "server": webdav.get("server") or env.get("FLYPY_WEBDAV_SERVER", ""),
        "basedir": webdav.get("basedir") or env.get("FLYPY_WEBDAV_BASEDIR", ""),
        "username": webdav.get("username") or env.get("FLYPY_WEBDAV_USER", ""),
        "password": webdav.get("password") or env.get("FLYPY_WEBDAV_PASSWORD", ""),
    }

    while True:
        use_existing = False
        if found["server"] and found["username"] and found["password"]:
            print("  检测到现有配置：")
            print("    server   =", found["server"])
            print("    basedir  =", found["basedir"] or "(空，默认用 ccflypy 位置)")
            print("    username =", found["username"])
            print("    password = ******（已设置，%d 位）" % len(found["password"]))
            use_existing = _ask_yes("  沿用这份配置", True)

        if use_existing:
            server = found["server"]
            basedir = found["basedir"]
            username = found["username"]
            password = found["password"]
        else:
            server = _ask("  WebDAV 服务器地址", found["server"] or "https://dav.jianguoyun.com/dav/")
            basedir = _ask(
                "  WebDAV 根目录名（小鹤音形会同步到它的「小鹤音形」子目录）",
                found["basedir"] or "ccflypy",
            )
            username = _ask("  WebDAV 账号（坚果云一般是邮箱）", found["username"] or "")
            while not username:
                print("  账号不能为空。")
                username = _ask("  WebDAV 账号", "")
            # 不在终端默认提示中回显明文密码
            pwd_prompt = (
                "  WebDAV 密码/应用密码（直接回车沿用当前已存密码）"
                if found["password"]
                else "  WebDAV 密码/应用密码（坚果云用应用密码）"
            )
            password = _ask(pwd_prompt, "")
            if not password and found["password"]:
                password = found["password"]
            while not password:
                print("  密码不能为空。")
                password = _ask("  WebDAV 密码/应用密码", "")

        # 实时验证 WebDAV 连通性
        if _ask_yes("  现在测试 WebDAV 连接（推荐）", True):
            cloud = fs.Cloud(
                {"server": server, "basedir": basedir, "username": username, "password": password},
                subdir=env.get("FLYPY_CLOUD_SUBDIR", "小鹤音形"),
                retries=1,
            )
            print("  正在连接 %s ..." % cloud.base)
            ok, msg = cloud.check_connection()
            if ok:
                print("  [OK]", msg)
                break
            print("  [失败]", msg)
            print("  提示：如果手机端尚未首次同步，云端目录尚未创建出现 404/409 属正常；若为 401 请检查账号与应用密码。")
            if not _ask_yes("  重新输入 WebDAV 配置", True):
                break
            found = {"server": server, "basedir": basedir, "username": username, "password": password}
        else:
            break

    # 自动同步间隔（小时）：手机端 webdav-delay，默认 24；原版默认是关闭自动同步(auto=0)
    while True:
        # 默认固定 24；不沿用本地旧 ini 里的值（本地镜像可能过期）
        delay_s = _ask("  手机端自动同步间隔（小时）", "24")
        try:
            delay = int(delay_s)
            if delay <= 0:
                raise ValueError
            break
        except ValueError:
            print("  请输入正整数，例如 24。")

    # 手机端词库文件名：优先用 ime.android.ini 的值，否则用出厂默认
    user_file = ime.get("sysuserpath") or fs.DEFAULT_PHONE_USER_NAME
    auto_file = ime.get("sysautowordpath") or fs.DEFAULT_PHONE_AUTO_NAME
    print("  手机端用户词库文件：", user_file)
    print("  手机端自动造词文件：", auto_file)

    # pc词库 挂载槽位：按 ini 状况选空位；无 ini 时按原版默认空位 file5 / file11
    assist_slot, assist_overflow = _pick_slot(sections.get("assist_3_mb", {}), 5, 9)
    assoc_slot, assoc_overflow = _pick_slot(sections.get("assoc_mb", {}), 11, 15)
    if assist_overflow or assoc_overflow:
        print("  ⚠ 注意：原有常用槽位已满，已自动顺延至空位 assist_3_mb-%s / assoc_mb-%s（未覆盖已有槽位）。"
              % (assist_slot, assoc_slot))

    # ---------- 4. 写配置 + 生成手机端配置 ----------
    print()
    print("[4/4] 写入配置")
    conf_path = os.path.join(HERE, "flypy_sync.conf")
    conf = [
        "# 由 flypy_setup.py 生成；含 WebDAV 密码，请不要分享/提交到 git",
        "FLYPY_PC_ROOT=%s" % pc_root,
    ]
    if phone_dir:
        conf.append("FLYPY_PHONE_DIR=%s" % phone_dir)
    if ini_path:
        conf.append("FLYPY_WEBDAV_INI=%s" % ini_path)
    conf += [
        "FLYPY_WEBDAV_SERVER=%s" % server,
        "FLYPY_WEBDAV_USER=%s" % username,
        "FLYPY_WEBDAV_PASSWORD=%s" % password,
        "FLYPY_WEBDAV_BASEDIR=%s" % basedir,
    ]
    fs.write_text_atomic(conf_path, "\n".join(conf) + "\n")
    print("  已写入：", conf_path)

    # 读取现有黑白名单（没有 ini 时按原版默认），在其基础上只追加脚本需要的文件；
    # 原有条目原样保留，黑名单不主动修改。
    def _orig_filter(key: str) -> str:
        v = webdav.get(key)
        return DEFAULT_WEBDAV_FILTERS[key] if v is None else v

    up_block_orig = _orig_filter("upblockfilter")
    down_block_orig = _orig_filter("downblockfilter")
    up_white = _merge_filter(_orig_filter("upwhitefilter"), [user_file, auto_file, "ime.android.ini"])
    down_white = _merge_filter(_orig_filter("downwhitefilter"), [fs.PC_DICT_FILENAME])
    print("  上传白名单（保留原设置并追加所需文件）：", up_white)
    print("  下载白名单（保留原设置并追加所需文件）：", down_white)

    blocked = []
    for name in (user_file, auto_file, "ime.android.ini"):
        pat = _filter_matches(up_block_orig, name)
        if pat:
            blocked.append(("upblockfilter", pat, name))
    pat = _filter_matches(down_block_orig, fs.PC_DICT_FILENAME)
    if pat:
        blocked.append(("downblockfilter", pat, fs.PC_DICT_FILENAME))
    if blocked:
        print("  ⚠ 现有黑名单会挡住脚本需要的文件（不会自动改你的设置，请手动调整）：")
        for key, pat, name in blocked:
            print("     %s 里的 %s 挡住了 %s" % (key, pat, name))

    # 手机端一键配置：一行 $cmd(set(...)) + 直通码 olpv
    pairs = [
        ("webdav-basedir", basedir),
        ("webdav-server", server),
        ("webdav-username", username),
        ("webdav-password", password),
        ("webdav-upwhitefilter", up_white),
        ("webdav-downwhitefilter", down_white),
        ("webdav-auto", "1"),
        ("webdav-delay", str(delay)),
        ("assist_3_mb-%s" % assist_slot, fs.PC_DICT_FILENAME),
        ("assoc_mb-%s" % assoc_slot, fs.PC_DICT_FILENAME),
    ]
    unsafe_fields = _find_cmd_unsafe_fields(pairs)
    if unsafe_fields:
        print("  ⚠ 警告：以下字段包含分号/逗号/右括号或空白字符（%s），可能破坏手机端 $cmd(set(...)) 语法！"
              % ", ".join(unsafe_fields))
        print("    如果执行 olpv 后配置未生效，请在手机端设置界面手动填写对应项。")

    settings = ";".join("%s=%s" % (k, v) for k, v in pairs)
    cmd_line = "$cmd(set(%s),[同步配置])\tolpv" % settings

    snippet_path = os.path.join(HERE, "手机端一键配置.txt")
    snippet = (
        "-- ===== 小鹤音形双端同步 · 一键配置（AI 生成）=====\n"
        "-- 用法：把下面以 $cmd 开头、以 olpv 结尾的那一行，复制到手机输入法用户词库文件的末尾保存，\n"
        "--       然后在手机输入法里依次打 oiz（重载词库）、olpv（选「同步配置」）。\n"
        "--       之后手机打 otbu 可立刻手动同步一次（或等自动同步）。\n"
        "-- 注意：本文件含 WebDAV 密码，不要发给别人；$cmd 行执行后可留可删。\n"
        + cmd_line + "\n"
    )
    fs.write_text_atomic(snippet_path, snippet, bom=True)
    print("  已生成手机端配置：", snippet_path)
    print("    pc词库挂载位置：assist_3_mb-%s / assoc_mb-%s" % (assist_slot, assoc_slot))

    # 可选：创建计划任务
    bat_path = os.path.join(HERE, "同步.bat")
    if os.path.isfile(bat_path) or os.path.isfile(os.path.join(HERE, "flypy_sync.py")):
        print()
        if _ask_yes("创建每天定时自动同步计划任务（当前用户）", True):
            sync_time = _ask_time("  每天自动同步时间（24 小时制 HH:MM）", "09:30")
            tr_cmd, tr_desc = _build_schtasks_tr(HERE)
            cmd = [
                "schtasks", "/Create", "/TN", "FlypyDictSync",
                "/TR", tr_cmd,
                "/SC", "DAILY", "/ST", sync_time, "/RL", "LIMITED", "/F",
            ]
            try:
                r = subprocess.run(
                    cmd, capture_output=True, text=True,
                    encoding="gbk", errors="replace", timeout=30,
                )
                if r.returncode == 0:
                    print("  计划任务 FlypyDictSync 已创建（每天 %s，%s）。" % (sync_time, tr_desc))
                else:
                    print("  创建计划任务失败：", (r.stdout or r.stderr or "").strip()[:200])
                    print("  可手动创建：在任务计划程序新建每天 %s 运行「%s」的任务。" % (sync_time, tr_cmd))
            except Exception as e:
                print("  创建计划任务失败：", e)
        else:
            print("  跳过计划任务。随时可双击 同步.bat 手动同步。")

    print()
    print("========== 配置完成 ==========")
    print("PC 端已就绪：以后双击 同步.bat 即可同步（或等定时自动同步）。")
    print("手机端一次性操作：")
    print("  1. 把「手机端一键配置.txt」里以 $cmd 开头的那一行，复制到手机输入法用户词库文件末尾")
    print("     （出厂默认是内词库 2.3.用户词库.txt；用输入法自带的用户词库编辑入口也可以）")
    print("  2. 保存后，在手机输入法里打 oiz（重载词库）")
    print("  3. 再打 olpv，选择「同步配置」执行")
    print("  4. 手机端打 otbu 立刻同步一次，然后电脑上双击 同步.bat 验证")
    print("  5. 完成后，手机用户词库里的 $cmd 行和「手机端一键配置.txt」可留可删（配置已写入 ime.android.ini）")
    if not ini_path:
        print()
        print("  ⚠ 本次没有读取 ime.android.ini，pc词库按原版默认空位挂载（assist_3_mb-file5 / assoc_mb-file11）。")
        print("    如果你在手机上自定义过这些槽位，请把 ime.android.ini 发到电脑后重新运行本向导。")
    print()
    try:
        input("按回车退出...")
    except (EOFError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    main()
