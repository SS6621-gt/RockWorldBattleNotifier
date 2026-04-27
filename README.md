# 洛克王国世界战斗提醒工具

这是一个面向 `Windows` 的挂机战斗提醒工具，当前针对 `洛克王国世界` 的常见 `16:9` 分辨率窗口做检测。

程序启动时会请求 `管理员权限`，用于提升窗口聚焦和自动点击的成功率。

## 功能

- 选择一个可见游戏窗口并开始监控
- 每 `0.5` 秒抓取一次窗口画面
- 识别 `挂机/大世界`、`疑似进入战斗`、`战斗中`
- 进入战斗时右下角弹窗提醒
- 战斗未结束时每 `3` 秒重复提醒
- 战斗结束回到大世界后再提醒一次
- 可选自动退出：检测到战斗后自动点击战斗界面的逃跑按钮
- 若出现确认退出弹窗，会自动点击第二次“是”
- 可选牵手状态检测：仅在大世界状态下判断右下角是否出现牵手图标
- 可选自动聚能：检测到进入战斗后持续点击左下角聚能，直到战斗结束回到大世界
- 自动聚能与自动退出互斥，GUI 中开启其中一个会关闭另一个
- 自动点击使用 `SendInput`，行为更接近系统级鼠标输入
- 记录运行日志到 `logs/`

## 当前约束

- 只支持 `1` 个窗口
- 支持常见 `16:9` 分辨率，例如 `1280x720`、`1600x900`、`1920x1080`
- 游戏窗口必须 `可见` 且 `未最小化`
- 当前默认采用 `屏幕抓图（稳定模式）`
- 自动退出当前默认实现为点击 `1600x900` 战斗界面里的逃跑按钮
- 若按钮位置变化，可调整 `config/default_config.json` 里的 `exit_button_point`
- 若确认按钮位置变化，可调整 `config/default_config.json` 里的 `confirm_button_point`
- 确认退出弹窗会优先动态定位“是”按钮，固定确认坐标仅作为兜底
- 牵手状态检测默认关闭，需要在 GUI 里手动勾选
- 自动聚能默认关闭，需要在 GUI 里手动勾选；战斗中会按 `charge_retry_sec` 持续重试，若聚能按钮定位失败，会回退到 `charge_button_point`

## 当前窗口支持范围

- 支持：窗口可见
- 不支持：窗口最小化

如果监控过程中把游戏最小化，程序会暂停识别并弹窗提示恢复窗口。

## 抓图模式

配置位于 [default_config.json](C:/Users/honor/Desktop/op/config/default_config.json)：

```json
"capture": {
  "mode": "screen"
}
```

支持的模式：

- `screen`：旧版稳定模式，使用屏幕抓图，识别最接近当前样本
- `direct`：只使用窗口直抓实验模式
- `direct_preferred`：优先窗口直抓，失败时在窗口可见状态下退回屏幕抓图

## 运行方式

```powershell
python app.py
```

启动后会先弹出 `UAC` 管理员授权窗口，允许后才会进入主界面。

## 打包 exe

推荐使用项目内脚本打包：

```powershell
.\build_exe.ps1
```

打包产物目录：

- `dist\RockWorldBattleNotifier\`
- `RockWorldBattleNotifier_dist.zip`

该目录需要整体发送给别人，不能只发里面单独的 `exe`，因为程序还依赖旁边的：

- `config\`
- `samples\`

## 依赖

如果当前环境没装依赖，可以执行：

```powershell
python -m pip install -r requirements.txt
```

## 文件说明

- `app.py`：程序入口
- `battle_notifier/`：核心代码
- `config/default_config.json`：ROI、阈值和轮询参数
- `samples/`：当前识别用的参考样本
- `tests/test_detector.py`：样本分类测试

## 后续可扩展

- 增加声音提醒
- 增加托盘运行
- 增加自动退出战斗
- 支持从界面重新录制模板区域
