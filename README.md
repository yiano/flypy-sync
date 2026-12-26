# flypy-sync —— 小鹤音形双端词库同步

> **AI 生成声明**：本仓库的脚本与文档由 AI（大语言模型）辅助编写，并经发布者本机实际测试。
> 请自行审阅代码、先做备份再使用；因使用本工具造成的任何数据丢失或其他损失，作者不承担责任。

把 **手机端小鹤音形（安卓版）** 和 **PC 端清风输入法便携版（小鹤音形方案）** 的用户词库双向同步：
手机上添加、删除或置顶的词会进入 PC，PC 上添加、删除或置顶的词也会回到手机。
不依赖坚果云客户端（脚本直接用 WebDAV 读写云端），只用 Python 标准库；写 PC 词库后会自动热生效，无需重启输入法。

---

## 快速开始（最简单的方式）

没什么特殊需求的话可直接开始，如果有多个词库需要同步请看下方自定义设置。

### 1. 电脑上：双击 `一键配置.bat`

按提示操作：

**开始前先准备手机上的 `ime.android.ini`（重要）**：向导需要它来查看你已占用的词库槽位（`assist_3_mb` / `assoc_mb`），否则不知道 `pc词库.txt` 该挂在哪，可能覆盖你已有的词库设置。

- 原版默认上传白名单只有 `词库.txt`，所以**默认的坚果云同步目录里通常没有 `ime.android.ini`**（除非你之前把它加进白名单上传过）
- 首次使用一般需要手动把手机上的 `ime.android.ini` 发到电脑（数据线、QQ、微信、网盘均可）。手机上的位置通常在：
  `Android/data/cc.flypy.input/files/ime/小鹤音形/ime.android.ini`
- 向导会让你输入这个文件（或所在目录）的路径；如果是全新安装、没改过词库槽位，可以直接跳过按默认空位 `assist_3_mb-file5` / `assoc_mb-file11` 写入；改过槽位就必须提供 ini，否则会覆盖原有设置

按提示操作：

- 自动找清风输入法
- 提供上面的 `ime.android.ini`（本地同步目录已有会自动检测到）
- 填 **WebDAV 地址、账号和「应用密码」**（坚果云为例：在坚果云网页「设置 → 安全选项 → 第三方应用管理 → 添加应用密码」；不是登录密码；服务器地址默认 `https://dav.jianguoyun.com/dav/`，根目录默认 `ccflypy`；用其他 WebDAV 服务就填对应的地址和目录），向导会现场测试连通性
- 手机端自动同步间隔（小时）：默认 **24**，直接回车即可
- 计划任务问是否创建：回车创建，可自定义每天运行时间（默认 **09:30**；检测到 `pythonw.exe` 时会自动采用无黑框静默运行）

它会：

- 写 `flypy_sync.conf`（保存路径和 WebDAV，以后双击 `同步.bat` 就同步，不用设任何环境变量）
- 生成 `手机端一键配置.txt`

> 需要本机已安装 Python 3，且 `python` 在 PATH 里。没有的话先装 Python。

### 2. 手机上：把那行配置粘进用户词库

把 `手机端一键配置.txt` 里以 `$cmd` 开头、以 `olpv` 结尾的那一行，复制到手机输入法用户词库末尾保存。

- 出厂默认的用户词库是 **内词库 `2.3.用户词库.txt`**（如果你改过 `sysuserpath`，就用你那个文件）
- 那一行会把 WebDAV 地址账号密码、上传/下载白名单、自动同步、以及 `pc词库.txt` 的加载位置一次性写好
- 该文件含 WebDAV 密码，别发给别人

### 3. 手机上：重载并打直通

在手机输入法里依次打：

1. **`oiz`** —— 重载词库
2. **`olpv`** —— 选择「同步配置」执行

然后手机打 **`otbu`** 立刻同步一次（或等自动同步），电脑上双击 `同步.bat` 验证一下。之后每天会在设定时间自动同步。

> 说明：`$cmd(...)` 那行执行后，配置已经写入 `ime.android.ini`，这行留着或删掉都可以。`手机端一键配置.txt`、`flypy_sync.conf`、`ime.android.ini` 都含明文 WebDAV 密码（本来就在 ini 里），不要发给别人或提交到 git。

做完这三步就配好了。如果哪一步不顺利，看下面的详细说明或反馈。

---

## 注意事项与已知限制（重要）

1. **别把 `ime.android.ini`、词库 `*.txt`、`flypy_sync.conf`、`手机端一键配置.txt`、`_backup/`、`_cloud/`、`_logs/` 提交到 git**：含账号凭据或私人词库；`.gitignore` 已排除。
2. **pc端不要打 `odr`**（清风内置直通命令）：会导入示例文件并 `--replace` 覆盖用户词库。本脚本不依赖它。
3. **pc端清风加词面板的自动编码可能出错，需要注意（不是此脚本的问题）**：词里有「出简让全」的字时可能退回全拼码（如「柯南」变成 `kena` 而不是 `kenj`）。需要在面板里 `Ctrl+Enter` 手动改码，或临时开「初学词库」。
4. 用户词库里的 `--` 注释、`$` 开头的指令/动态宏（如 `$cmd(...)`、`$ddcmd(...)`、`$date`）、`[...]` 模板行以及 `#\` 替换快符行会被同步脚本**跳过，不会进 PC 词库**；脚本也从不会改写你的手机用户词库。但**任何普通的 `词条<TAB>编码` 行**（包括快捷短语、邮箱、手机号）都会被当成词条同步到 PC 用户词库。
5. `pc词库.txt` 的 `#删`/`#固` 标记依赖手机辅助词库支持，当前版本实测可用。PC 端已有词条的权重（`weight`）以及已有置顶词条的位置（`position`）与 `cand_id` 会在 `pull` 时原样保留；若两端无变更，脚本会自动跳过写盘、备份、热生效与上传。
6. 限 Windows（`同步.bat` 和热生效调用 `wind_input.exe`）。
7. 只适用于「清风输入法便携版（小鹤音形方案）+ 小鹤音形安卓版」；其他输入法/方案不适用。

---

## 工作原理（简要）

| 方向 | 读取 | 写入 |
|---|---|---|
| 手机 → PC | 手机端用户词库（`sysuserpath`）、自动词库（`sysautowordpath`）及自定义清单 | PC 的 `user.dict.yaml`（加词）、`shadow.dict.yaml`（删词/置顶） |
| PC → 手机 | PC 的 `user.dict.yaml`、`shadow.dict.yaml` | 云端 `pc词库.txt`（手机端加载为辅助词库后生效） |

手机端词库标记：`词条<TAB>编码` 加词、`词条<TAB>编码#固` 置顶、`词条<TAB>编码#删` 删词。
PC 的 `shadow.dict.yaml` 动作字面量必须是 `delete` / `pin`（不是 `del`）。

PC 只读手机端用户词库、只写 `pc词库.txt`；手机只写用户词库、只读 `pc词库.txt`，两边各写各的文件，不互相覆盖。

---

## 详细配置与自定义

### 文件说明

| 文件/变量 | 说明 |
|---|---|
| `flypy_sync.py` | 同步主脚本 |
| `同步.bat` | 同步入口（等价 `python flypy_sync.py sync --remote`） |
| `flypy_setup.py` / `一键配置.bat` | PC 配置向导（`一键配置.bat` 是双击入口，内部调用 `flypy_setup.py`） |
| `flypy_sync.conf` | 一键配置生成的本地配置（KEY=VALUE 的 `FLYPY_*`，含密码；已 gitignore） |
| `手机端一键配置.txt` | 向导生成的手机用 `$cmd` 行（含密码；已 gitignore） |
| `_backup/` `_cloud/` `_logs/` | 自动生成的备份/云端缓存/日志 |

### PC 路径与 WebDAV 配置

脚本优先级：**环境变量 > `flypy_sync.conf` > 自动探测**。

自动探测：从脚本所在目录向上找 `WindInput` 或 `小鹤音形_清风便携版*\WindInput`。手机本地目录是可选的：按 `~\Nutstore\*\ccflypy\小鹤音形` 查找（还要有 `ime.android.ini`），只用于读取已有的配置/文件名；**没有本地目录也能用**（`--remote` 模式直接用 `flypy_sync.conf` 里的 WebDAV 信息，不需要本地镜像）。

| 环境变量（也可写进 `flypy_sync.conf`） | 说明 |
|---|---|
| `FLYPY_PC_ROOT` | 清风便携版的 `WindInput` 目录（下有 `userdata\data\flypy`） |
| `FLYPY_PC_DATA` | 直接指向 `userdata\data\flypy`（可替代上一项） |
| `FLYPY_PHONE_DIR` | 手机端词库本地目录（可选；有坚果云同步目录时填，`--remote` 模式下不填也能用） |
| `FLYPY_WEBDAV_INI` | 手机端 `ime.android.ini` 路径（读 `[webdav]` 段和 `[ime]` 词库文件名） |
| `FLYPY_WEBDAV_SERVER` / `_USER` / `_PASSWORD` / `_BASEDIR` | WebDAV 参数（存在时优先于 ini；没有 ini 也可用） |
| `FLYPY_CLOUD_SUBDIR` | 云端词库子目录名，默认 `小鹤音形` |
| `FLYPY_PHONE_FILES` | 要同步的手机端词库完整清单（逗号分隔）；设了就覆盖自动读取与追加 |
| `FLYPY_PHONE_EXTRA_FILES` | 在自动清单基础上追加的词库文件名（逗号分隔） |
| `FLYPY_BACKUP_KEEP` | `_backup/` 自动保留的备份份数，默认 `30`（`0` 表示不自动清理） |
| `FLYPY_PIN_POS` | 手机端新增 `#固` 写入 PC `shadow.dict.yaml` 的默认位置，默认 `0`（页内下标，0=首选；PC 已有置顶会保留原位置） |

`flypy_sync.conf` 就是一个 `FLYPY_*` 的 KEY=VALUE 文本，例如：

```
FLYPY_PC_ROOT=D:\你的路径\小鹤音形_清风便携版\WindInput
FLYPY_PHONE_DIR=C:\Users\你的用户名\Nutstore\1\ccflypy\小鹤音形
FLYPY_WEBDAV_SERVER=https://dav.jianguoyun.com/dav/
FLYPY_WEBDAV_USER=你的账号
FLYPY_WEBDAV_PASSWORD=你的应用密码
FLYPY_WEBDAV_BASEDIR=ccflypy
```

### 手机端词库文件名（默认值 & 改名）

脚本读取的手机端文件不是写死的，是每次从 `ime.android.ini` 的 `[ime]` 段读：

| 配置项 | 作用 | 出厂默认 |
|---|---|---|
| `sysuserpath` | 用户词库（规则加删词的目标文件） | `2.3.用户词库.txt` |
| `sysautowordpath` | 自动造词文件 | `sys-autoword.txt` |

改过文件名（如 `手动词库.txt`、`自动词库.txt`）没关系，只要 `ime.android.ini` 里这两行跟着改了，脚本会自动读到。读不到 ini 时退回出厂默认。

> `小鹤用户词库.txt` 是**外词库**（`$userpath$/小鹤用户词库.txt`），不是默认的 `sysuserpath`。

> 如果电脑上没有 `ime.android.ini`，脚本会按出厂默认名（`2.3.用户词库.txt` / `sys-autoword.txt`）读取；如果你改过这两个文件名，请在 `flypy_sync.conf` 或环境变量里设 `FLYPY_PHONE_FILES=手动词库.txt,自动词库.txt`（详细见下一节）。

### 自定义要同步的词库文件

除了默认两个文件，可以把其他词库（例如 `小鹤专用词库.txt`）加进来，三种方式优先级从高到低：

1. **环境变量 / `flypy_sync.conf`** `FLYPY_PHONE_FILES=手动词库.txt,自动词库.txt`
2. **脚本顶部变量**（改 [flypy_sync.py](flypy_sync.py)）：

   ```python
   PHONE_SYNC_FILES = ["手动词库.txt", "自动词库.txt", "小鹤专用词库.txt"]
   ```

   留空 `[]` 表示自动读取 ini 里的 `sysuserpath` / `sysautowordpath`。只要通过第 1 或第 2 种方式设了显式清单，`--extra-file` / `--no-auto` 不再参与追加/过滤。

3. **追加**：`--extra-file 小鹤专用词库.txt` 或环境变量 `FLYPY_PHONE_EXTRA_FILES=...`

这些文件从同一目录读（本地坚果云镜像目录，或 `--remote` 的云端缓存）；不存在会显示「文件不存在，跳过」，不报错。**不开自动造词的人**天然兼容。

额外词库只作为「手机 → PC」只读来源，不会写回手机（避免覆盖手机上的文件）。

### 手机端加载 `pc词库.txt`

在 `ime.android.ini` 的 `[assist_3_mb]` 里把 `pc词库.txt` 加到一个空槽位。默认原版 ini 的空位：

- `assist_3_mb-file5=pc词库.txt`（原版 `[assist_3_mb]` 只有 file0~file4，file5 是空的）
- 可选联想：`[assoc_mb]` 的 `assoc_mb-file11=pc词库.txt`（原版 `[assoc_mb]` 到 file10 为止）
- 一键配置生成的 `$cmd` 行会自动带上这两项；如果你本机 ini 这些槽位已有别的东西，向导会找第一个空位或沿用已配置的槽位。

### WebDAV 上传/下载白名单

> 说明：原版 `ime.android.ini` 的 WebDAV 自动同步默认是关闭的（`auto=0`），一键配置生成的那行会设置 `webdav-auto=1` 打开它；自动同步间隔在向导里询问，默认 24 小时（`webdav-delay=24`）。

脚本自己直连 WebDAV，不受手机端过滤器影响；过滤器管的是**手机 App 自己的同步**：

一键配置会读取 `ime.android.ini` 里现有的 `upwhitefilter` / `downwhitefilter`（没有 ini 时按原版默认值），**保留你原来的条目**，只把尚未被现有规则覆盖的脚本所需文件追加进去：

| 配置 | 脚本需要什么 | 一键配置怎么处理 |
|---|---|---|
| `upwhitefilter`（上传白名单） | 手机能上传当前要同步的词库文件（`sysuserpath`、`sysautowordpath`），以及 `ime.android.ini`（方便电脑之后读取配置） | 追加：用户词库文件名、自动词库文件名、`ime.android.ini`；已有规则（如 `词库.txt` 或 `*词库.txt`）已覆盖的不会重复加 |
| `downwhitefilter`（下载白名单） | 手机能下载 `pc词库.txt` | 追加 `pc词库.txt`；已有规则（如 `.` 或 `*.*`）已覆盖时不变 |
| `downblockfilter`（下载黑名单） | 不要挡住 `pc词库.txt` | **不改**；若挡住了会提示你手动调整 |
| `upblockfilter`（上传黑名单） | 不要挡住上面要上传的文件 | **不改**；若挡住了会提示你手动调整 |

> 原版默认上传白名单只有 `词库.txt`（默认自动词库名 `sys-autoword.txt` 可能匹配不上），一键配置会自动补齐；原版自动同步默认关闭（`auto=0`），一键配置会设置 `webdav-auto=1`，间隔默认 24 小时。

如果你之后用 `--extra-file` 或 `FLYPY_PHONE_FILES` 添加了其他手机端词库文件，记得自己把这些文件名加进 `upwhitefilter`（脚本不会去改手机端 ini 的黑白名单）。

每次 `--remote` 运行时脚本都会打印一行提示，列出当前清单与需要放行的文件；云端缺少清单里的文件时，会提示检查 `upwhitefilter`。

### 命令行用法

```text
python flypy_sync.py status     只读查看两端词条数量与差异
python flypy_sync.py pull       手机 -> PC
python flypy_sync.py push       PC -> 手机（写 pc词库.txt 并上传）
python flypy_sync.py sync       pull + push
```

| 参数 | 说明 |
|---|---|
| `--remote` | 直连 WebDAV 云端（推荐） |
| `--ini <路径>` | 指定 `ime.android.ini` |
| `--dry-run` | 只报告，不落盘/不上传（`--remote` 时会只读拉取云端到临时目录做真实比对） |
| `--report <文件>` | 把详细清单写到 UTF-8 文件（Windows 终端非 UTF-8 时中文易乱码） |
| `--log-dir <目录>` | 把本次运行日志与 `last-report.txt` 写到该目录并自动保留最近 30 份 |
| `-v` / `--verbose` | `status` 时在终端输出详细差异清单（默认只在 `--report` 中记录明细） |
| `--no-backup` | 跳过写前自动备份（默认备份到 `_backup/` 并保留最近 30 份） |
| `--no-auto` | 忽略自动读取的 `sysautowordpath` 文件（自动清单模式有效） |
| `--extra-file <文件名>` | 追加手机端词库文件，可重复 |

`同步.bat` 默认用 PATH 里的 `python`（支持带空格路径，可用环境变量 `FLYPY_PY` 覆盖），也支持传子命令和参数，例如 `同步.bat status`、`同步.bat --dry-run`、`同步.bat /quiet`。

### 运行单元测试

```cmd
python -m unittest discover -s tests -v
```

计划任务命令（向导会自动建，也可手动）：

```cmd
schtasks /Create /TN "FlypyDictSync" /TR "\"D:\你的脚本目录\同步.bat\" /quiet" /SC DAILY /ST 09:30 /RL LIMITED /F
```

## 许可

MIT，见 [LICENSE](LICENSE)。
