---
disable-model-invocation: true
description: 撤销最近一次接回(接回后没再写过东西时)
---
这条命令由 volume-breath 的 UserPromptSubmit 钩子直接办理(不经过你)。
这个命令要你自己在输入框里敲，模型替你调看不到结果。如果你已经自己敲了、还看到这段说明，说明钩子没生效：请检查插件是否启用、是不是在 tmux 里运行，不要自己去改会话文件。
