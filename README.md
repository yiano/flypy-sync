# flypy-sync —— 小鹤音形双端词库同步

> **AI 生成声明**：本仓库的脚本与文档由 AI（大语言模型）辅助编写，并经发布者本机实际测试。
> 请自行审阅代码、先做备份再使用；因使用本工具造成的任何数据丢失或其他损失，作者不承担责任。

把 **手机端小鹤音形（安卓版）** 与 **PC 端清风输入法便携版（小鹤音形方案）** 的用户词库做双向同步：
手机上加/删/置顶的词能进到 PC，PC 上加/删/置顶的词也能回到手机。

- 零第三方依赖：只用 Python 标准库（`urllib` 直连 WebDAV）。
- 不依赖坚果云客户端：直接用手机端 `ime.android.ini` 里现成的 WebDAV 账号读写云端。
- 支持热生效：写完 PC 词库后自动调用 `wind_input.exe dict import --sections userWords,shadow`，不用重启输入法。

## 前提条件

| 端 | 要求 |
|---|---|
| PC | 清风输入法便携版，使用「小鹤音形」方案；词库数据在 `WindInput\userdata\data\flypy\` |
| 手机 | 小鹤音形安卓版，开启了 WebDAV 同步（坚果云等）；`ime.android.ini` 的 `sysuserpath` / `sysautowordpath` 指向的词库文件在同步目录里 |
| 运行环境 | Windows + Python 3.8+ |
| 云端 | 一个 WebDAV 空间（如坚果云）；凭据放在手机端的 `ime.android.ini` 的 `[webdav]` 段 |

> 只适用于上述两端与相应文件格式。其他输入法、其他方案（如纯拼音/Rime）不适用。

## 手机端词库文件名（重要）

脚本读取的手机端两个文件**不是写死的名字**，而是每次从 `ime.android.ini` 的 `[ime]` 段读取：

| 配置项 | 作用 | 小鹤音形安卓版出厂默认 |
|---|---|---|
| `sysuserpath` | 用户词库（规则加删词的目标文件） | `2.3.用户词库.txt` |
| `sysautowordpath` | 自动造词文件 | `sys-autoword.txt` |

如果这两个文件名被改过（例如改成 `手动词库.txt`、`自动词库.txt`），**只要 `ime.android.ini` 里的这两行跟着改了，脚本就会自动读到，不用改脚本**：

```ini
[ime]
sysuserpath=手动词库.txt
sysautowordpath=自动词库.txt
```

> 注意：`小鹤用户词库.txt` 是**外词库**（`$userpath$/小鹤用户词库.txt`，见 `[assist_3_mb]` 的 `file3`），不是默认的 `sysuserpath`。如果要用外词库当规则加词目标，需要把 `sysuserpath` 设成 `$userpath$/小鹤用户词库.txt`，并且该文件要能被 WebDAV 同步到脚本读取的目录。脚本按「同步目录下的文件名」读取，建议保持 `sysuserpath` 为同步目录里的纯文件名。

脚本读不到 `ime.android.ini` 时会退回出厂默认名 `2.3.用户词库.txt` / `sys-autoword.txt`。

## 自定义要同步的手机端词库文件

除了 `sysuserpath` / `sysautowordpath` 两个文件，也可以把其他想同步的词库（例如 `小鹤专用词库.txt`、`小鹤引导词库.txt`）加进来。有三种方式，优先级从高到低：

**方式一：改脚本顶部的变量**（适合不懂环境变量的人，改完直接双击/计划任务跑）

```python
# 在 flypy_sync.py 顶部
PHONE_SYNC_FILES = ["手动词库.txt", "自动词库.txt", "小鹤专用词库.txt"]
```

留空 `[]` 表示自动使用 `ime.android.ini` 里的 `sysuserpath` / `sysautowordpath`。设了显式清单后，`--extra-file` 和 `--no-auto` 不再参与追加/过滤。

**方式二：环境变量** `FLYPY_PHONE_FILES`（逗号分隔）——同样覆盖自动读取：

```cmd
setx FLYPY_PHONE_FILES "手动词库.txt,自动词库.txt,小鹤专用词库.txt"
```

**方式三：在自动清单上追加**（不想覆盖自动读取时）：

```cmd
python flypy_sync.py sync --remote --extra-file 小鹤专用词库.txt
```

或环境变量 `FLYPY_PHONE_EXTRA_FILES=小鹤专用词库.txt`。

这些文件都从同一目录读取（本地坚果云镜像目录，或 `--remote` 时的云端下载缓存）。文件不存在会显示「文件不存在，跳过」，不会报错。**不开自动造词的人**天然兼容：`sys-autoword.txt` 不存在时自动跳过，也可以直接用方式一定制清单或者加 `--no-auto`。

注意：这几份手机端文件都是 **手机 → PC** 的只读来源，PC 的改动仍然只写进 `pc词库.txt` 这一个文件；`pc词库.txt` 名字固定，不要跟上面清单混在一起。

## WebDAV 上传/下载白名单（过滤器）

脚本自己用 WebDAV 直连上传下载（`--remote`），**不受手机端过滤器影响**；过滤器管的是**手机 App 自己**的云同步，决定了：

1. **手机端词库能不能上传到云端**（否则 PC 拉不到手机的新词）→ 看 `upwhitefilter`
2. **手机端能不能下载到 `pc词库.txt`**（否则 PC 推过去手机看不到）→ 看 `downwhitefilter` / `downblockfilter`

小鹤音形安卓版出厂默认值（示例，来自一份旧版 `ime.android.ini` 备份）：

```ini
upblockfilter=binary-mbs|skins|.merge|.bak
upwhitefilter=词库.txt
downblockfilter=-win.txt
downwhitefilter=.
```

脚本每次 `--remote` 会打印一行提示，列出当前清单以及 `upwhitefilter` / `downwhitefilter` 需要放行的文件；若云端缺少某个清单文件，也会提示去检查 `upwhitefilter`。

需要保证：

| 部分 | 要求 |
|---|---|
| `upwhitefilter` | 要包含**当前要同步的全部手机端词库文件名**（用户词库、自动词库、以及你加进清单的其他词库）。`词库.txt` 这类后缀写法通常能覆盖 `2.3.用户词库.txt`、`手动词库.txt`，但**默认名 `sys-autoword.txt` 不以「词库」结尾**，可能传不上去 —— 要么把自动造词文件改名成以 `词库.txt` 结尾（如 `自动词库.txt`），要么把它加入 `upwhitefilter`；额外加进清单的文件同理。 |
| `downwhitefilter` | 要让 `pc词库.txt` 能下载。默认的 `.` 含义不明确；若手机端没收到 `pc词库.txt`，请改成 `*.*` 或显式写 `pc词库.txt`。 |
| `downblockfilter` | 不能挡住 `pc词库.txt`。默认 `-win.txt` 只挡 `-win.txt` 结尾的文件，不影响 `pc词库.txt`。 |
| 文件名含「词库」 | 用户词库改名后也要以 `词库.txt` 结尾，或同步更新 `upwhitefilter`。 |

一个可用的配置示例（`pc词库.txt` 要被手机下载，词库要被上传）：

```ini
upwhitefilter=*词库.txt|英文补全.txt|jp_sela.dict.txt|sys-reset.txt|ime.android.ini
downblockfilter=-win.txt|ime.android.ini
downwhitefilter=*.*
```

## 文件对照

| 方向 | 来源 | 写入 |
|---|---|---|
| 手机 → PC | 手机端用户词库（`sysuserpath`）、自动词库（`sysautowordpath`） | `user.dict.yaml`（加词）、`shadow.dict.yaml`（删词/置顶） |
| PC → 手机 | `user.dict.yaml`、`shadow.dict.yaml` | 云端 `pc词库.txt`（手机端作为辅助词库加载） |

手机端词库标记：

- `词条<TAB>编码` —— 加词
- `词条<TAB>编码#固` —— 置顶（同时是加词）
- `词条<TAB>编码#删` —— 删词

PC 端 `shadow.dict.yaml` 中动作字面量是 `delete` / `pin`（注意不是 `del`）。

**两边的文件各写各的**：PC 只读手机端用户词库、只写 `pc词库.txt`；手机只写用户词库、只读 `pc词库.txt`，不会互相覆盖。

## 安装

1. 安装 Python 3（Windows 上建议勾选“添加到 PATH”）。
2. 下载本仓库的 `flypy_sync.py` 和 `同步.bat`，放到同一个目录（Windows）。
3. 告诉脚本两端的路径（见下一节）。

## 路径配置

脚本优先读环境变量；找不到时会尝试从脚本所在目录向上自动探测（`WindInput` 或 `小鹤音形_清风便携版*\WindInput`），手机端目录会尝试按坚果云默认位置探测。

建议直接设置环境变量（在 cmd/PowerShell 中）：

```cmd
setx FLYPY_PC_ROOT "D:\你的路径\小鹤音形_清风便携版\WindInput"
setx FLYPY_PHONE_DIR "C:\Users\你的用户名\Nutstore\1\ccflypy\小鹤音形"
```

| 环境变量 | 说明 |
|---|---|
| `FLYPY_PC_ROOT` | 清风便携版的 `WindInput` 目录（其下有 `userdata\data\flypy\`） |
| `FLYPY_PC_DATA` | 直接指向 `userdata\data\flypy` 目录（可替代上一项） |
| `FLYPY_PHONE_DIR` | 手机端词库的本地目录（坚果云同步的「小鹤音形」目录） |
| `FLYPY_WEBDAV_INI` | 手机端 `ime.android.ini` 的路径（读 `[webdav]` 凭据和 `[ime]` 词库文件名） |
| `FLYPY_PHONE_FILES` | 要同步的手机端词库文件完整清单，逗号分隔（设了就覆盖自动读取与追加） |
| `FLYPY_PHONE_EXTRA_FILES` | 在自动清单基础上追加的词库文件名，逗号分隔 |
| `FLYPY_CLOUD_SUBDIR` | 云端词库子目录名，默认「小鹤音形」 |

WebDAV 凭据不在脚本里，而是运行时从 `ime.android.ini` 的 `[webdav]` 段读取（`server`、`username`、`password`，以及可选的 `basedir`）。可用 `--ini` 指定文件路径。

## 手机端一次性设置

1. 在 `ime.android.ini` 的 `[assist_3_mb]` 段加上：

   ```ini
   file7=pc词库.txt
   ```

   （可选：在 `[assoc_mb]` 段加 `file13=pc词库.txt` 作为联想辅助。）

2. 确认 `[ime]` 的 `sysuserpath` / `sysautowordpath` 指向你想同步的文件（见上面「手机端词库文件名」）。
3. 确保 WebDAV 同步开着（`[webdav]` 段的 `auto=1`），且 `upwhitefilter` / `downwhitefilter` 放行相应文件（见上面「WebDAV 白名单」）。
4. 手机端首次同步后，云端会收到 PC 推送的 `pc词库.txt`。

## 用法

```text
python flypy_sync.py status     查看两端词条数量与差异（只读，不写文件）
python flypy_sync.py pull       手机 -> PC
python flypy_sync.py push       PC -> 手机（写 pc词库.txt 并上传）
python flypy_sync.py sync       pull + push 一次做完
```

参数：

| 参数 | 说明 |
|---|---|
| `--remote` | 直连 WebDAV 云端（推荐）：不依赖坚果云客户端，读到的总是云端最新版本 |
| `--ini <路径>` | 指定 `ime.android.ini` |
| `--dry-run` | 只报告，不落盘 |
| `--report <文件>` | 把详细清单写到 UTF-8 文件（Windows 终端代码页不是 UTF-8 时中文易乱码） |
| `--no-backup` | 跳过写前的自动备份（默认备份到脚本目录 `_backup/`） |
| `--no-auto` | 忽略自动读取的 `sysautowordpath` 文件（自动清单模式下有效） |
| `--extra-file <文件名>` | 额外追加一个手机端词库文件，可重复；或环境变量 `FLYPY_PHONE_EXTRA_FILES` |

Windows 下可直接双击 `同步.bat`（等价于 `sync --remote`）；加 `/quiet` 可用于计划任务：

```cmd
定时任务示例（每天 09:30）：
schtasks /Create /TN "FlypyDictSync" /TR "\"D:\你的脚本目录\同步.bat\" /quiet" /SC DAILY /ST 09:30 /RL LIMITED /F
```

`同步.bat` 默认使用 PATH 里的 `python`；如你的 Python 装在别处，设置环境变量 `FLYPY_PY` 或在 bat 里改 `set PY=...` 一行。

## 工作方式（简要）

- `pull`：从云端下载手机端用户词库与自动词库（`--remote`），解析加词/删词/置顶，合并写入 PC 的 `user.dict.yaml`、`shadow.dict.yaml`，再调用 `wind_input.exe dict import` 热生效。
- `push`：对比 PC 与手机端状态，**只推差异**：手机端没有的加词、手机端没删的删词、手机端没置顶的置顶，写入 `pc词库.txt` 并 PUT 到云端。
- `status`：只读统计差异（注意它目前只按加词表算「仅 PC 端」，未扣掉 shadow，数字可能偏大——仅作参考）。

## 注意事项与已知限制

1. **不要把 `ime.android.ini`、任何 `*.txt` 词库、`_backup/`、`_cloud/`、`_logs/` 放进 git**：它们包含你的账号凭据或私人词库，`.gitignore` 已做默认排除。
2. **不要打 `odr`**（清风内置的直通命令）：它会导入示例文件并 `--replace`，可能把你的用户词库覆盖掉。本脚本不依赖它。
3. **加词面板的自动编码可能出错**：当词中包含「出简让全」的字时，面板可能退回全拼码（如「柯南」变成 `kena` 而不是 `kenj`）。在加词面板里 `Ctrl+Enter` 手动改码，或临时开启「初学词库」。
4. **PC 端 `shadow.dict.yaml` 的删除字面量必须是 `delete`**（`del` 无效）。
5. **`pc词库.txt` 的 `#删`/`#固` 标记**依赖手机端辅助词库对该标记的支持，已在当前版本实测可用；不同手机版本可能行为不同。
7. 额外加进清单的手机端词库文件只用于读取（手机 → PC）；它们没有被推送回手机，避免覆盖手机端自己的文件。
6. 脚本目前针对 Windows；`同步.bat` 和热生效调用的是 Windows 上的 `wind_input.exe`。

## 许可

MIT，见 [LICENSE](LICENSE)。
