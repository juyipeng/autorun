# sjtu-autorun-ultra

交我办**校园跑**批量自动化工具：在雷电模拟器里自动修改系统时间，从而一次性跑完一整个学期的任务（默认 4 周 × 5 次 = 20 场），全程无需人工干预。

本项目基于 [SJTU_AutoRun](https://github.com/cwlm/SJTU_AutoRun)（PyPI 包名 `sjtuautorun`）改造：

- **不再需要 `pip install sjtuautorun`**：上游包的源码已经完整内置在仓库的 `sjtuautorun/` 目录里，随项目一起分发；
- 删除了原版启动时联网检查更新、甚至替你执行 `pip install --upgrade` 然后 `sys.exit()` 的行为；
- 修复了原版及后续改动中的一批缺陷（见下文[已修复的问题](#已修复的问题)）；
- 新增学期时间表、进度记录（断点续跑）、命令行参数、dry-run 预览、日志落盘到项目目录等。

> ⚠️ 仅供个人学习研究，请遵守学校关于校园跑的相关规定，风险自负。

---

## 目录结构

```
sjtu-autorun-ultra/
├── main.py                 # 入口：python main.py
├── settings.yaml           # 配置文件（模拟器 / 计划 / 学期安排）
├── plans/                  # 跑步计划
│   ├── default.yaml        #   默认参数（所有计划的基础）
│   ├── 光体.yaml           #   光明体育场绕圈
│   ├── 宣怀大道.yaml
│   └── 召唤阵.yaml         #   仅供演示
├── autorun_app/            # 本项目的业务逻辑
│   ├── cli.py              #   命令行
│   ├── wizard.py           #   配置向导（上次配置 / 默认配置 / 重新配置）
│   ├── prompt.py           #   交互提问（inquirer TUI，可退化为纯文本）
│   ├── profile.py          #   跑步配置（周次/起始日/星期/时刻/路线）与校验
│   ├── semester.py         #   按校历自动检测「本学期开始日」
│   ├── sjtu_semester.py    #   校历接口客户端（SJTU open API）
│   ├── settings_writer.py  #   把配置写回 settings.yaml（保留注释）
│   ├── settings.py         #   配置解析与校验
│   ├── schedule.py         #   学期日期表
│   ├── plans.py            #   路线摘要 / 耗时估算
│   ├── emulator_clock.py   #   修改模拟器系统时间
│   ├── state.py            #   进度记录（state.json）
│   ├── runner.py           #   批量执行
│   ├── ui.py               #   控制台界面（进度条 / 分步提示）
│   └── errors.py           #   把异常翻译成中文说明 + 排查建议
├── sjtuautorun/            # 内置的跑步能力（上游包的本地副本）
│   ├── config.py           #   配置加载、路径解析、注册表查模拟器
│   ├── runtime.py          #   配置 + 日志的运行时容器
│   ├── controller/         #   模拟器 / adb / 图像识别
│   ├── mygo/run_plan.py    #   跑步计划执行器
│   ├── constants/          #   异常、路径、图像模板
│   ├── utils/              #   io / 日志 / 数学
│   └── data/               #   内置图像模板与默认配置
├── tests/selftest.py       # 离线自检（不需要模拟器）
├── requirements.txt
└── log/                    # 运行日志（自动生成）
```

---

## 环境准备

### 1. 模拟器

1. 安装 [雷电模拟器 9](https://www.ldmnq.com/)（默认安装在 `E:\Programmes\leidian\LDPlayer9`，脚本会自动从注册表读取路径）；
2. 在模拟器里安装 **交我办 3.4.3**（安装包：仓库根目录的 `交我办.apk`，也可以直接拖进去安装）；
3. 打开交我办，登录 JAccount，进入「智慧体育 → 运动健康 → 跑步」确认可以正常跑步；
4. 首次运行时脚本会把模拟器分辨率改成 `1080x1920 (480dpi)`（与内置图像模板匹配）。

### 2. Python 环境

推荐直接使用已经配好的 conda 环境 `autorun`：

```bat
conda activate autorun
```

如果换了新环境，需要装第三方依赖（**不需要装 sjtuautorun**）：

```bat
pip install -r requirements.txt
```

---

## 快速开始

```bat
cd E:\code\personal_projects\sjtu-autorun-ultra
conda activate autorun

python main.py                # 交互式向导 -> 展示时间表 -> 确认后开跑
python main.py --dry-run      # 只看时间表，不碰模拟器、不进向导
```

### 配置向导

直接运行 `python main.py` 会先进入向导：

1. **自动检测学期**：启动时按上海交通大学校历接口（`api.sjtu.edu.cn`）查出
   「本学期第 1 周是哪天」，作为**默认配置**的起始日。检测失败（没网 / 校历未发布）
   会明确提示，并退回上次配置里的日期；
2. **展示配置**：先显示「上次配置」（`settings.yaml` 当前内容）和「默认配置」；
   两者完全一致时只展示一次，并注明「上次配置与默认配置一致」；
3. **选择**：直接使用上次配置 / 使用默认配置 / 重新配置；
4. **重新配置**时逐项询问（方向键 + 空格多选，回车确认）：

   | 选项 | 说明 |
   | --- | --- |
   | 教学周 | 第 1~20 周里勾选，例如选 1、2、3、4 |
   | 第 1 周起始日 | **默认就是校历检测出来的日期**，直接回车即可；也可以手输 `YYYY-MM-DD`，填的不是周一会自动对齐并回显实际范围 |
   | 星期 | 周一~周日里勾选要跑哪几天 |
   | 开跑时刻 | `HH:MM` 或 `HH:MM:SS`，默认 10:30 |
   | 跑步路线 | 直接列出 `plans/*.yaml`，选中即可（不需要、也不支持手动编写路线） |

4. **校验**：勾选的周数 × 天数必须 **≥ 20 场**（约 80 公里）。
   不满足会提示

   ```
   ✗ 3 周 × 3 天 = 9 场，约 36.9 km，总长度小于 80 公里（至少需要 20 场）
     请重新配置（下面的默认值沿用刚才的选择）。
   ```

   并**回到配置第一项重来**（上一轮的选择会变成默认值）；
5. 配置确认后会写回 `settings.yaml`（保留文件里的中文注释），下次运行即成为「上次配置」。

> 没有安装 `inquirer` 或输出被重定向时，向导会自动退化成纯文本问答（输入序号），
> 功能完全一致。用 `--no-wizard` 可以跳过向导，直接用 `settings.yaml` 里的配置；
> 用 `--no-semester-check` 可以不联网、直接用已保存的起始日。

`--dry-run` 的输出示例：

```
项目目录      : E:\code\personal_projects\sjtu-autorun-ultra
配置文件      : ...\settings.yaml
模拟器目录    : E:\Programmes\leidian\LDPlayer9
模拟器实例    : 0
跑步路线      : 光体（可选: 光体, 召唤阵, 宣怀大道）
日志级别      : INFO
教学周        : [1, 2, 3, 4]
第 1 周起始日 : 2026-03-03
星期          : ['周一', '周二', '周三', '周四', '周五']
开跑时刻      : 10:30:00
合计场次      : 20 场
计划 光体: 模式 circular，目标 4100 m，配速 3.4~3.6 min/km，途径点 10 个，预计单次耗时约 14 分钟

  #  日期        星期  时刻      计划
---  ----------  ----  --------  ------
  1  2026-03-02  周一  10:30:00  光体
  ...
 20  2026-03-27  周五  10:30:00  光体

共 20 场，按平均配速估算总耗时约 5 小时 27 分
（--dry-run：未启动模拟器）
```

---

## 配置说明（`settings.yaml`）

| 配置项 | 说明 |
| --- | --- |
| `emulator.emulator_dir` | 雷电安装目录。留空 = 自动从注册表读取；也可以写 `dnplayer.exe` 的完整路径 |
| `emulator.emulator_index` | 多开器中的实例编号，默认 `0` |
| `emulator.serial` | adb 设备名。留空 = 自动推断（`emulator-5554`），连不上会再试 `127.0.0.1:5555` |
| `emulator.close_on_finish` | 每场跑完是否关闭模拟器。`true` 最稳（下次启动系统时间自动回到真实时间）；`false` 更快，脚本会在每场开始前手动把时钟拨回来 |
| `DELAY` | 每次点击/操作的基础延时（秒）。模拟器卡顿时调大（如 `2.5`） |
| `PLAN_ROOT` / `plan` | 跑步路线目录与当前路线（由向导写入） |
| `LOG_PATH` / `log_level` | 日志目录与级别（排查问题用 `DEBUG`） |
| `SHOW_ANDROID_INPUT` | 是否打印每次点击的坐标 |
| `schedule.weeks` | 要跑的教学周，**从 1 开始计数**，例如 `[1, 2]` 表示第 1、2 周 |
| `schedule.semester_start` | 第 1 周的日期（标准写法是「第 1 周周一」） |
| `schedule.weekdays` | 每周跑哪几天，`0`=周一 … `6`=周日 |
| `schedule.run_time` | 每场把模拟器时间设置成当天的哪个时刻 |

> `plan`、`schedule` 这几项由向导写入；想改就直接 `python main.py` 重新走进导，
> 比手动编辑更不容易出错（校验会自动拦下不足 20 场之类的配置）。

> **关于 `semester_start`**：它表示「第 1 周是哪一周」。填的不是周一也没关系——脚本会自动对齐到那一周的周一，并在启动时打印实际使用的起始日；`weekdays` 里的 `0` 永远表示周一。

---

## 跑步路线（`plans/*.yaml`）

路线不需要手写配置，向导里会直接把这些文件列出来供选择：

- `光体.yaml` —— 光明体育场绕圈（默认）
- `宣怀大道.yaml` —— 宣怀大道单程
- `召唤阵.yaml` —— 仅供演示，请勿使用

每个文件的字段（想微调距离/配速时才需要动）：

| 字段 | 说明 |
| --- | --- |
| `points` | 途径点列表 `[经度, 纬度]`，至少两个，第一个是起点 |
| `mode` | `single_trip`（单程）/ `circular`（循环）/ `back-and-forth`（往返） |
| `distance` | 目标距离（米）。最后一段会**按比例截断**，精确停在目标值上 |
| `speed` | 配速区间 `[min/km, min/km]`，每跑一段随机取一个值 |
| `locating_error` | 定位随机化误差，单位 `1e-6` 度（`10` ≈ ±1 米） |
| `update_interval` | 定位推送间隔（秒），一般不用改 |

`plans/default.yaml` 提供所有默认值，具体路线只需写要覆盖的字段。

---

## 常用命令

```bat
python main.py                           # 进向导
python main.py --dry-run                 # 只看时间表
python main.py --no-wizard               # 跳过向导，直接用已保存的配置
python main.py --no-wizard -y            # 不问确认，直接开跑
python main.py --weeks 3,4               # 非交互：临时只跑第 3、4 周
python main.py --plan 宣怀大道            # 非交互：换一条路线
python main.py --resume                  # 跳过 state.json 里已完成的场次
python main.py --from 12                 # 从时间表第 12 场开始
python main.py --continue-on-error       # 某一场失败后继续后面的场次
python main.py --list-plans              # 列出可选路线
python main.py --log-level DEBUG         # 排查问题时打开详细日志
```

> 只要显式给了 `--weeks/--start/--weekdays/--run-time/--plan` 中任意一个，
> 就会跳过向导（按命令行参数跑），方便脚本化调用。

## 运行时的界面

控制台只显示人看的进度（进度条 + 步骤 + 结论），详细过程与堆栈写进
`log/<时间戳>/console.log`：

```
 【第 3/20 场】 2026-09-16 周三 10:30:00
   · 启动（或复用）模拟器、打开交我办，这一步通常要 20~60 秒
   ✓ 交我办已就绪（用时 0:23）
   · 把模拟器时间改成 2026-09-16 10:30
   ✓ 模拟器时间 → 2026-09-16 10:30（用时 0:01）
   · 点击「开始跑步」并等待进入跑步界面
   跑步中  ████████████░░░░░░░░░░░░  52%  2130/4100 m  7:21
   ✓ 本场完成，用时 14:38，进度已保存
   ▸ 总进度：3/20 场 · 成功 3 · 累计 12.3 km · 已用 44:12 · 预计还需 4 小时 12 分
```

出错时不会甩 traceback，而是说清楚「发生了什么 + 怎么办」：

```
   ✗ 没能打开交我办的「去跑步」页面
      脚本反复尝试把交我办带到跑步入口，都没成功。
      可以这样排查：
        1. 在模拟器里手动打开交我办，确认：已登录 JAccount、首页能看到搜索框、
           搜索「去跑步」后能看到蓝色跑步图标
        2. 确认交我办版本是 3.4.3（内置截图就是照这个版本做的，安装包在项目根目录）
        3. 如果交我办刚自动更新过，请卸载后重装 3.4.3 再试
      详细日志：log\2026-11-27_02-08-19\console.log
```

（进度条在真实终端里是原地刷新的一行；输出被重定向时自动改成每 10% 打一行。）

### 断点续跑
每完成一场，进度会写入项目根目录的 `state.json`。中途关掉（或崩溃）后：

```bat
python main.py --resume
```

就会自动跳过已完成的场次。想重跑全部，删掉 `state.json` 即可（或改 `--weeks`）。

---

## 工作原理

1. 启动（或复用）模拟器，连接 adb；
2. 打开交我办，搜索「去跑步」并进入跑步页 —— **此时用的是真实时间**，保证正常联网、登录态有效；
3. 把模拟器系统时间改成「第 N 周周 X 的 10:30」；
4. 按计划推送虚拟定位，匀速「跑」满目标距离；
5. 暂停 → 长按结束 → 点掉「上传数据 / 完成」等弹窗，把记录提交到对应周；
6. 循环下一场。

> 顺序很关键：**先开交我办、后改时间**。反过来会因为时钟跳变导致证书校验/登录失败。

---

## 已修复的问题

| 原版问题 | 后果 | 现在 |
| --- | --- | --- |
| 异常类继承自 `BaseException` | `except Exception` 抓不到，脚本直接崩且没有日志 | 改为继承 `Exception` |
| `is_android_online()` 拿 `"...\n"` 和 `"running"` 比较 | 永远判定「未运行」，每次白白重启一次模拟器 | `strip()` 后比较 |
| `os.popen` 拼接命令行 | 安装路径带空格就失效（原代码自己留着 TODO） | 统一 `subprocess` 参数列表 + 隐藏控制台窗口 |
| `run()` 的 `break` 只跳出 `for` | 最后总会多跑一整段（可达上百米） | 最后一段按比例截断，精确停在 `distance` |
| `location_update_index >= random.randint(0, 9)` | 条件恒真，随机化形同虚设 | 明确每步推送，代码与行为一致 |
| `wait_image` 超时返回 `False`、`get_image_position` 返回 `None` | 调用处用 `pos == False` 判断，命中坐标 `(0,0)` 会被当成失败 | 统一返回 `None` |
| 模板图片每次匹配都重新读盘解码 | 识别循环里 0.15s 一次的无谓 IO | 解码后缓存 |
| `make_dir_templates` 里 `os.path.isdir(file)` | 对相对文件名永远返回 `False`，过滤逻辑失效 | 用绝对路径 + 后缀判断 |
| `Timer.start()` 递归且不递增计数 | 更新弹窗反复出现时 `RecursionError` | 有界重试循环 |
| 用固定 `sleep(15)` 等模拟器启动 | 冷启动慢时误判失败 | 轮询 `sys.boot_completed` |
| 用 `pidof` 判断应用是否在运行 | 应用没开时 `pidof` 返回 1，被 airtest 当成异常，**「启动交我办」直接失败** | 探测类命令改成 `pidof … \|\| true`，失败也不抛异常 |
| 默认用 minicap / minitouch | 雷电上装不上，每次连接白等 5 秒并刷一堆错误日志 | 指定 `cap_method=javacap&touch_method=adb`（连接 1 秒、截图 0.15 秒） |
| 控制台打印 `[INFO 01:52:15] …` 日志 | 满屏机器风格，关键信息淹没其中 | 控制台改成人话进度条，日志只落文件 |
| 日志目录相对**包目录**解析 | 日志写进 `site-packages`，卸载包就丢 | 写到项目 `log/` |
| 启动时联网检查更新并可能 `pip install --upgrade` | 破坏环境、可能反复弹交互 | 已彻底移除 |
| 周数从 0 开始、要改源码里的 `runweeks` | 容易数错周 | 配置项 `schedule.weeks`，从 1 开始 |
| 没有进度记录 | 中断后只能靠人数 | `state.json` + `--resume` |

---

## 从旧版本迁移

旧版根目录下的 `settime.py`、`calculate_dates.py`、`default.yaml`、`光体.yaml` 已删除，对应能力搬到：

| 旧文件/写法 | 新位置 |
| --- | --- |
| `settime.py::set_simulator_time` | `autorun_app/emulator_clock.py`（自动校验是否设置成功） |
| `calculate_dates.py::runweeks = [0,1,2,3]` | `settings.yaml` 的 `schedule.weeks: [1,2,3,4]`（**从 1 开始**） |
| `calculate_dates.py::str_SemesterStartTime` | `settings.yaml` 的 `schedule.semester_start`（默认由校历自动检测） |
| 根目录 `光体.yaml` / `default.yaml` | `plans/光体.yaml` / `plans/default.yaml` |
| `main.py` 里写死的 `root = 'E:\\...\\LDPlayer9'` | 自动读取注册表，或在 `emulator.emulator_dir` 指定 |

旧版硬编码的日期是 `2025-02-20`（后改为 `2026-03-03`），第 1、2、3、4 周 → 新版 `weeks: [1,2,3,4]`。

---

## 常见问题

**Q：提示「无法定位雷电模拟器」**
在 `settings.yaml` 里把 `emulator.emulator_dir` 填成安装目录，例如 `E:\Programmes\leidian\LDPlayer9`。

**Q：提示「没能打开交我办的『去跑步』页面」**
按提示逐条排查：交我办是否登录、版本是否 3.4.3、界面里是否有弹窗挡住。
脚本自己会重试 3 次；3 次都失败才会报这个错。

**Q：默认配置里的起始日和我上次填的不一样？**
默认配置每天都按校历接口重新检测，所以新学期会自动变；
「上次配置」是你上次实际使用的，两者不同时向导会把两份都列出来让你选。

**Q：不想联网检测校历**
加 `--no-semester-check`，直接用已保存的起始日。

**Q：提示「连接模拟器失败」**
1. 手动启动一次模拟器，确认能进桌面；
2. 运行 `E:\Programmes\leidian\LDPlayer9\ldconsole.exe isrunning --index 0`，应输出 `running`；
3. 若装了多个模拟器，确认 `emulator.emulator_index` 与实际实例编号一致；
4. 端口冲突时，把 `emulator.serial` 显式写成 `emulator-5554` 或 `127.0.0.1:5555`。

**Q：日志里出现「无法把模拟器时间设置为 …」，然后这一场中止**
说明 `ldconsole adb --command "shell su -c 'date ...'"` 没有生效。改用 `--log-level DEBUG` 看详细输出；确认模拟器是雷电 9 且支持 `su`。

**Q：跑完了但记录出现在错误的周**
时间没设置成功却继续跑了。新版遇到这种情况会**中止本场**而不是继续，请按上一条排查。

**Q：图像识别失败 / 找不到「去跑步」**
多半是分辨率或字体不对。脚本启动时会把分辨率调整为 `1080x1920 (480dpi)`；另外确认交我办版本是 **3.4.3**（内置模板就是照这个版本截的）。

**Q：想先验证代码没问题，又不想动模拟器**
```bat
python tests/selftest.py   :: 31 项离线检查：模板/配置/向导/校历/报错/进度条/跑步循环/命令行
python tests/flow_sim.py   :: 端到端流程模拟：用「会画界面的假设备」把整条链路跑一遍
```

`flow_sim.py` 不会碰模拟器：它用一个假设备提供截图（把真实模板贴到虚拟屏幕上），
因此 **真实的 OpenCV 模板匹配、坐标换算、点击/长按、弹窗确认、时间设置命令** 都会被执行，
只有 adb 和模拟器本身是假的。改动 UI 流程后跑一下，能立刻发现流程断在哪里。

---

## 免责声明

本项目仅用于学习 Python 自动化与图像识别。使用它可能违反学校的体育课程规定，由此产生的一切后果由使用者自行承担。
