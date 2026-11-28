---
title: "Godot 无头自检**永远不出结果行**，进程一直活着，只能手动 kill PID： `ps` 能看到 Godot 一直在跑，等 90 秒也没用。出问题的调用"
domain: "dsh"
tags:
  - "ps"
  - "dir.call-run_manager"
  - "run_manager"
status: "published"
evidence_level: "E1"
created: "2026-11-28"
updated: "2026-11-28"
source: "intake-5892"
summary_plain: "Godot 无头自检**永远不出结果行**，进程一直活着，只能手动 kill PID： ``` $ godot --headless --path ."
trigger: "GDScript runtime error aborts function headless hang SCRIPT ERROR _init quit never runs"
verify: "正常路径：有结果行且进程自己退出（exit 0）。故障路径：故意在 `_init` 里插一个不存在的方法 → 60 秒内看门狗打印超时、失败数 ≥1、退出码 2，CI 报明确失败而不是超时。 正常路径有结果行且 exit 0；在 _init 注入不存在的方法后 60s 内看门狗报超时、失败数≥1、exit 2"
provenance:
  issue: "#5892"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

Godot 无头自检**永远不出结果行**，进程一直活着，只能手动 kill PID：

```
$ godot --headless --path . --script res://.tools/test_run_director.gd
── setup / start_run ──
  [ok] ...
── 结算 → 回拓扑 → 进下一站 ──
  [ok] 自动进了下一站（实际 n_card）
SCRIPT ERROR: Invalid call. Nonexistent function 'run_manager (via call)' in base 'Node (RunDirector.gd)'.
   at: _init (res://.tools/test_run_director.gd:48)
（然后就没有然后了 —— 进程还活着，日志不再增长）
```

`ps` 能看到 Godot 一直在跑，等 90 秒也没用。出问题的调用是把属性当方法：`dir.call("run_manager")`，而 `run_manager` 是 `var` 不是 `func`。日志里已经打了一堆 `[ok]`，看起来"快跑完了"，很容易误判成性能问题。

## Root Cause

GDScript 没有异常。运行时错误（无效调用、空引用、类型不符）只做两件事：在 stderr 打一行 `SCRIPT ERROR` + backtrace，然后**中止当前函数**，把控制权还给调用者（引擎主循环）。它不向上传播、不终止进程、也不触发任何"失败"路径。

所以 `extends SceneTree` 的自检里，`_init` 中 `await _run()` 之后那行 `_finish()` 永远执行不到 —— 而 `quit()` 和结果行都在 `_finish()` 里。`quit()` 永不执行 → SceneTree 继续迭代 → 进程永驻。这是**假挂起**：不是死循环、不是死锁，而是退出路径被跳过了，因此 CI 只看到超时，看不到一条红。

## Fix

第一层改对写错的调用（`dir.call(...)` → `dir.get(...)`），只防这一处；第二层给自检架装看门狗，让"没跑完"一定变成明确失败：

```gdscript
func _init() -> void:
	_arm_watchdog()          # 必须在任何可能出错的语句之前
	await process_frame
	await _run()

func _arm_watchdog() -> void:
	var t := create_timer(60.0, true)
	t.timeout.connect(func() -> void:
		if _finished: return
		_finished = true
		print("!! 看门狗超时：自检没跑完（多半是中途 SCRIPT ERROR 中断了 _init）")
		print("==== 结果：%d 通过 / %d 失败 ====" % [_ok, _fail + 1])  # 超时计入失败
		quit(2))
```

三条要点：看门狗要挂在被测逻辑之前（否则 `_init` 一断它也没机会建）；超时必须计入失败（打 `0 失败` 会让 CI 把挂起当成功）；打印一句可诊断的原因，否则下一个人只知道超时。

## Verification

正常路径：有结果行且进程自己退出（exit 0）。故障路径：故意在 `_init` 里插一个不存在的方法 → 60 秒内看门狗打印超时、失败数 ≥1、退出码 2，CI 报明确失败而不是超时。

正常路径有结果行且 exit 0；在 _init 注入不存在的方法后 60s 内看门狗报超时、失败数≥1、exit 2
