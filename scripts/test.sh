#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Shebang：告诉操作系统用哪个解释器执行本文件。
#
#   #!/usr/bin/env bash
#   等价于「在 PATH 里找 bash，然后用它来跑下面这些行」。
#   比写死 #!/bin/bash 更可移植（不同系统 bash 路径可能不同）。
#
#   前提：文件必须有可执行权限（chmod +x scripts/test.sh），
#   这样才能直接敲 scripts/test.sh 而不是 bash scripts/test.sh。
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail
# ─────────────────────────────────────────────────────────────────────────────
# 严格模式三件套。一旦违反，脚本立刻非 0 退出，不会默默继续跑下去。
#
#   -e  errexit     : 任何一条命令返回非 0，脚本立刻终止。
#                     好处：pytest 挂了，脚本就不会继续往下执行脏操作。
#                     注意：管道、&&、if 条件里的命令有例外，见 pipefail。
#
#   -u  nounset     : 引用未定义的变量就报错退出。
#                     防手滑：$PAHT 拼错会立刻报错，而不是默默当成空串。
#                     特例：${VAR:-默认}、${VAR+x} 这类写法安全，不会触发。
#
#   -o pipefail     : 管道 a | b | c 的退出码取「第一个失败的那段」。
#                     默认 bash 只看最后一段（c）的退出码，
#                     前面的 a、b 挂了也发现不了。开了这个才能抓到。
#
#   三个合起来是 shell 脚本的「最佳实践默认值」。
# ─────────────────────────────────────────────────────────────────────────────

cd "$(dirname "$0")/.."
# ─────────────────────────────────────────────────────────────────────────────
# 切到项目根目录，保证后面所有相对路径都指向正确的地方。
#
#   $0           : 脚本自己的路径，比如 scripts/test.sh
#                  （取决于你怎么调用，可能是 ./scripts/test.sh，
#                    也可能是 /home/fwb/.../scripts/test.sh）
#
#   dirname "$0" : 取目录部分 → scripts
#                  （加双引号是防路径里有空格，例如 "my project/scripts"）
#
#   scripts/..   : 上一级 → 项目根目录
#                  （这里是 ~/文档/Trae-CN/default）
#
#   cd           : 切过去。此后再用 "." 指的就是项目根。
#
#   为什么要切？
#     下一行 PYTHONPATH=. 里的「.」是「当前目录」。
#     不切的话，「.」可能指向你敲命令时所在的目录，
#     Python 就 import 不到 browser_use_mcp 这类模块。
#
#   用 "$(dirname "$0")" 而不是写死路径：
#     不管你在哪个目录敲脚本、脚本被移到哪里，都能正确定位项目根。
# ─────────────────────────────────────────────────────────────────────────────

exec env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python -m pytest "$@"
# ─────────────────────────────────────────────────────────────────────────────
# 一行里塞了好几层，从外往里拆：
#
#   exec
#   ────
#     用后面的命令「替换」当前 bash 进程本身。
#     不 exec 的话：bash → fork → pytest 子进程（两层进程，bash 等子进程跑完
#     再退出，退出码转发一次）。
#     用 exec 的话：bash 直接变成 pytest（一层进程，退出码直接冒到终端，
#     Ctrl+C 信号也直达 pytest 不用中转）。
#     省一层进程，代码更干净。不是必须，属于最佳实践。
#
#   env
#   ───
#     临时修改环境变量，只对后面跟着的这条命令生效，
#     不会污染你当前终端的 shell 环境。
#     用法：env [-u NAME]... [NAME=VALUE]... COMMAND [ARGS...]
#
#   -u LD_PRELOAD
#   ─────────────
#     在启动 pytest 之前，把环境变量 LD_PRELOAD 删掉（unset）。
#     LD_PRELOAD 会让动态链接器在加载任何程序前强制先加载指定 .so，
#     常用于 hook/mock，但也会让程序加载到不兼容的库而崩。
#     「-u」删除一个不存在的变量是幂等的，不会报错 → 写了也零成本。
#
#   -u LD_LIBRARY_PATH
#   ───────────────────
#     在启动 pytest 之前，把环境变量 LD_LIBRARY_PATH 删掉。
#     LD_LIBRARY_PATH 是 .so 的搜索路径，优先级高于系统默认路径。
#     Trae / 某些 IDE / conda 会往这里塞自己的库路径，
#     导致 Python 的 sqlite3 模块加载到不兼容的 libsqlite3，
#     报 undefined symbol: sqlite3_deserialize。
#     清掉它，pytest 就能正常加载系统 sqlite3。
#
#     ── 只在本次调用生效，不影响你其他终端，也不改 .bashrc。
#
#   PYTHONPATH=.
#   ───────────
#     把 PYTHONPATH 设成「当前目录」（前面 cd 过，就是项目根）。
#     Python import 时除了标准库和 venv 的 site-packages，
#     还会往 PYTHONPATH 里找。这样 pytest 才能 import 到
#     browser_use_mcp 等本项目模块。
#
#   .venv/bin/python
#   ─────────────────
#     用虚拟环境里的 Python 解释器（绝对路径），
#     不是系统 Python，也不依赖你是否激活了 venv。
#     当前 shell 提示符里的 (.venv) 前缀只是「PATH 里 venv 优先」的
#     指示，脚本不依赖它。
#
#   -m pytest
#   ─────────
#     以「模块」方式运行 pytest，相当于「python -m pytest」。
#     比直接调 pytest 可执行文件更可靠：
#       - 用的是当前这个 Python 对应的 pytest
#       - sys.path 会包含当前工作目录，便于导入项目代码
#     不依赖 PATH 里有没有 pytest。
#
#   "$@"
#   ────
#     把脚本收到的所有参数「原样」传给 pytest。
#     这里的双引号很关键：它保证每个参数保持完整，
#     即使参数里有空格也不会被拆开。
#
#     举例：
#       scripts/test.sh -q
#         → "$@" 展开为 -q
#         → 最终：... python -m pytest -q
#         （-q 是 pytest 的 quiet，少输出）
#
#       scripts/test.sh -q tests/test_smoke.py
#         → 最终：... python -m pytest -q tests/test_smoke.py
#
#       scripts/test.sh -k "store"
#         → 最终：... python -m pytest -k "store"
#         （-k 是 pytest 的按名字过滤，"store" 因为带引号所以是一个整体参数）
#
#     脚本本身不解析参数，纯透传 —— 你想传给 pytest 什么就传什么。
# ─────────────────────────────────────────────────────────────────────────────