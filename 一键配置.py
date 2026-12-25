#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小鹤音形双端同步 · 一键配置向导（AI 辅助生成）

作用：
  1. 找到清风输入法和手机词库目录，写入 flypy_sync.conf（不用手动设环境变量）
  2. 生成手机端“一键配置”文本（含 WebDAV 设置、白名单、pc词库挂载位置）
  3. 可选地创建每天 09:30 的自动同步计划任务

用法：双击 一键配置.bat，或 python 一键配置.py
"""
import os
import sys
import subprocess
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _load_fs():
    spec = importlib.util.spec_from_file_location(
        "flypy_sync", os.path.join(HERE, "flypy_sync.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ask(prompt, default=None):
    hint = (" [%s]" % default) if default else ""
    try:
        s = input("%s%s: " % (prompt, hint)).strip()
    except EOFError:
        s = ""
    if not s and default is not None:
        return default
    return s


def _ask_yes(prompt, default_yes=True):
    s = _ask(prompt + (" [Y/n]" if default_yes else " [y/N]"), "")
    if not s:
        return default_yes
    return s.lower() in ("y", "yes", "是", "1")


def _ask_path(prompt, default=None, check=None):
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


def _pick_slot(section, start, end):
    """在 [assist_3_mb] / [assoc_mb] 段里找放 pc词库.txt 的位置。
    已配置过则沿用；否则用第一个空位（默认 ini 里 assist_3_mb 是 file5，assoc_mb 是 file11）。"""
    files = {k: (v or "").strip() for k, v in (section or {}).items() if k.startswith("file")}
    for k, v in files.items():
        if v == "pc词库.txt":
            return k
    for i in range(start, end + 1):
        k = "file%d" % i
        if not files.get(k):
            return k
    return "file%d" % start


def main():
    print()
    print("========== 小鹤音形双端同步 一键配置（AI 生成） ==========")
    print("前提：本机已装清风输入法（小鹤音形方案）；手机端装小鹤音形安卓版。")
    print("如需使用 WebDAV 同步，请先在坚果云开通第三方应用权限并拿到「应用密码」（不是登录密码）。")
    print()

    fs = _load_fs()

    # ---------- 1. PC 端清风目录 ----------
    pc_detected = fs._detect_pc_root()
    print("[1/4] 清风输入法目录")
    if pc_detected and os.path.isdir(os.path.join(pc_detected, "userdata", "data", "flypy")):
        print("  自动检测到：", pc_detected)
        pc_root = _ask_path("  回车使用，或输入/粘贴新的 WindInput 目录路径",
                            pc_detected,
                            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")))
    else:
        print("  未自动找到。请找到清风便携版里的 WindInput 文件夹。")
        pc_root = _ask_path("  请输入 WindInput 目录路径", None,
                            lambda p: os.path.isdir(os.path.join(p, "userdata", "data", "flypy")))

    # ---------- 2. 手机词库本地目录 ----------
    phone_detected = fs._detect_phone_dir()
    print()
    print("[2/4] 手机词库目录（坚果云同步的「小鹤音形」目录，里面有 ime.android.ini）")
    if phone_detected and os.path.isdir(phone_detected):
        print("  自动检测到：", phone_detected)
        phone_dir = _ask_path("  回车使用，或输入/粘贴新的目录路径",
                              phone_detected,
                              lambda p: os.path.isdir(p))
    else:
        print("  未自动找到（例如还没用坚果云同步过）。")
        phone_dir = _ask_path("  请输入手机词库目录路径", None, lambda p: os.path.isdir(p))

    ini_path = os.path.join(phone_dir, "ime.android.ini")
    sections = {}
    if os.path.isfile(ini_path):
        try:
            sections = fs.read_ini_sections(ini_path)
        except OSError:
            sections = {}
    webdav = dict(sections.get("webdav", {}))
    ime = sections.get("ime", {})

    # ---------- 3. WebDAV 设置 ----------
    print()
    print("[3/4] WebDAV 同步配置")
    found = {k: webdav.get(k, "") for k in ("server", "basedir", "username", "password")}
    use_existing = False
    if found["server"] and found["username"] and found["password"]:
        print("  检测到现有配置：")
        print("    server   =", found["server"])
        print("    basedir  =", found["basedir"] or "(空，默认用 ccfflypy 位置)")
        print("    username =", found["username"])
        print("    password = ******（已设置，%d 位）" % len(found["password"]))
        use_existing = _ask_yes("  沿用这份配置", True)

    if use_existing:
        server = found["server"]
        basedir = found["basedir"]
        username = found["username"]
        password = found["password"]
    else:
        server = _ask("  WebDAV 服务器地址", "https://dav.jianguoyun.com/dav/")
        basedir = _ask("  WebDAV 根目录名（小鹤音形会同步到它的「小鹤音形」子目录）",
                       found["basedir"] or "ccflypy")
        username = _ask("  WebDAV 账号（坚果云一般是邮箱）", found["username"] or "")
        while not username:
            print("  账号不能为空。")
            username = _ask("  WebDAV 账号", "")
        password = _ask("  WebDAV 密码/应用密码（坚果云用应用密码）", found["password"] or "")
        while not password:
            print("  密码不能为空。")
            password = _ask("  WebDAV 密码/应用密码", "")

    # 自动同步间隔（小时）：手机端 webdav-delay，默认 24；原版默认是关闭自动同步(auto=0)
    while True:
        delay_s = _ask("  自动同步间隔（小时）", "24")
        try:
            delay = int(delay_s)
            if delay <= 0:
                raise ValueError
            break
        except ValueError:
            print("  请输入正整数，例如 24。")

    # 手机端词库文件名：优先用 ime.android.ini 的值，否则用出厂默认
    user_file = ime.get("sysuserpath") or "2.3.用户词库.txt"
    auto_file = ime.get("sysautowordpath") or "sys-autoword.txt"
    print("  手机端用户词库文件：", user_file)
    print("  手机端自动造词文件：", auto_file)

    # pc词库 挂载槽位：按 ini 状况选空位；无 ini 时按原版默认空位 file5 / file11
    assist_slot = _pick_slot(sections.get("assist_3_mb", {}), 5, 9)
    assoc_slot = _pick_slot(sections.get("assoc_mb", {}), 11, 15)

    # ---------- 4. 写配置 + 生成手机端配置 ----------
    print()
    print("[4/4] 写入配置")
    conf_path = os.path.join(HERE, "flypy_sync.conf")
    conf = [
        "# 由 一键配置.py 生成；含 WebDAV 密码，请不要分享/提交到 git",
        "FLYPY_PC_ROOT=%s" % pc_root,
        "FLYPY_PHONE_DIR=%s" % phone_dir,
        "FLYPY_WEBDAV_SERVER=%s" % server,
        "FLYPY_WEBDAV_USER=%s" % username,
        "FLYPY_WEBDAV_PASSWORD=%s" % password,
        "FLYPY_WEBDAV_BASEDIR=%s" % basedir,
    ]
    with open(conf_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(conf) + "\n")
    print("  已写入：", conf_path)

    # 手机端一键配置：一行 $cmd(set(...)) + 直通码 olpv
    pairs = [
        ("webdav-basedir", basedir),
        ("webdav-server", server),
        ("webdav-username", username),
        ("webdav-password", password),
        ("webdav-upblockfilter", "binary-mbs|skins|.merge|.bak|.bin|files"),
        ("webdav-upwhitefilter",
         "*词库.txt|英文补全.txt|jp_sela.dict.txt|sys-reset.txt|ime.android.ini|sys-autoword.txt"),
        ("webdav-downblockfilter", "-win.txt|ime.android.ini"),
        ("webdav-downwhitefilter", "*.*"),
        ("webdav-auto", "1"),
        ("webdav-delay", str(delay)),
        ("assist_3_mb-%s" % assist_slot, "pc词库.txt"),
        ("assoc_mb-%s" % assoc_slot, "pc词库.txt"),
    ]
    settings = ";".join("%s=%s" % (k, v) for k, v in pairs)
    cmd_line = "$cmd(set(%s),[同步配置])\tolpv" % settings

    snippet_path = os.path.join(HERE, "手机端一键配置.txt")
    snippet = (
        "-- ===== 小鹤音形双端同步 · 一键配置（AI 生成）=====\n"
        "-- 用法：把下面以 $cmd 开头、以 olpv 结尾的那一行，复制到手机输入法用户词库文件的末尾保存，\n"
        "--       然后在手机输入法里依次打 oiz（重载词库）、olpv（选「同步配置」）。\n"
        "--       之后手机打 otbu 可立刻手动同步一次（或等自动同步）。\n"
        "-- 注意：本文件含 WebDAV 密码，不要发给别人。\n"
        + cmd_line + "\n"
    )
    with open(snippet_path, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(snippet)
    print("  已生成手机端配置：", snippet_path)
    print("    pc词库挂载位置：assist_3_mb-%s / assoc_mb-%s" % (assist_slot, assoc_slot))

    # 可选：创建计划任务
    bat_path = os.path.join(HERE, "同步.bat")
    if os.path.isfile(bat_path):
        print()
        if _ask_yes("创建计划任务（每天 09:30 自动同步，当前用户）", True):
            cmd = ["schtasks", "/Create", "/TN", "FlypyDictSync",
                   "/TR", '"%s" /quiet' % bat_path,
                   "/SC", "DAILY", "/ST", "09:30", "/RL", "LIMITED", "/F"]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="gbk", errors="replace", timeout=30)
                if r.returncode == 0:
                    print("  计划任务 FlypyDictSync 已创建。")
                else:
                    print("  创建计划任务失败：", (r.stdout or r.stderr or "").strip()[:200])
                    print("  可手动创建：在 cmd 里运行一次 同步.bat 测试通过后，用任务计划程序新建每天 09:30 运行")
                    print("  「%s /quiet」的任务。" % bat_path)
            except Exception as e:
                print("  创建计划任务失败：", e)
        else:
            print("  跳过计划任务。随时可双击 同步.bat 手动同步。")

    print()
    print("========== 配置完成 ==========")
    print("PC 端已就绪：以后双击 同步.bat 即可同步（或等每天 09:30 自动同步）。")
    print("手机端一次性操作：")
    print("  1. 把「手机端一键配置.txt」里以 $cmd 开头的那一行，复制到手机输入法用户词库文件末尾")
    print("     （出厂默认是内词库 2.3.用户词库.txt；用输入法自带的用户词库编辑入口也可以）")
    print("  2. 保存后，在手机输入法里打 oiz（重载词库）")
    print("  3. 再打 olpv，选择「同步配置」执行")
    print("  4. 手机端打 otbu 立刻同步一次（或等自动同步），然后电脑上双击 同步.bat 测试")
    print()
    input("按回车退出...")


if __name__ == "__main__":
    main()
