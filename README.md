# 微信群聊娱乐中心（GroupFun）

[![CI](https://github.com/yishuizhe/dow-group-fun/actions/workflows/ci.yml/badge.svg)](https://github.com/yishuizhe/dow-group-fun/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/yishuizhe/dow-group-fun)](https://github.com/yishuizhe/dow-group-fun/releases/latest)

面向 [Dream-Moments-Dify](https://github.com/yishuizhe/Dream-Moments-Dify) 的群聊娱乐插件，提供水王排行、梗百科和个人成就。插件仅使用 Python 标准库与 SQLite，不需要额外安装依赖。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Dream Plugin](https://img.shields.io/badge/Dream_Plugin-v4.0.0-8b5cf6.svg)](manifest.json)

> `v4.0.0` 已从旧版机器人插件接口迁移到 Dream 的 `dream_plugin.py` 接口。旧版 `GroupFun.py` 源码仍保留用于项目沿革参考，但当前维护与测试目标是 Dream-Moments-Dify。

## 功能

| 功能 | 命令 | 说明 |
| --- | --- | --- |
| 今日水王 | `今日水王` | 查看当天发言排行 |
| 本周水王 | `本周水王` | 查看本周发言排行 |
| 本月水王 | `本月水王` | 查看本月发言排行 |
| 梗百科 | `梗百科` / `梗排行榜` | 查看由多名不同成员共同使用的群聊流行语 |
| 我的成就 | `我的成就` | 查看水王、夜猫子、早起鸟和梗王成就 |
| 帮助 | `娱乐帮助` | 查看命令说明 |

插件命令在群聊中**不需要 `@机器人`**。普通群消息会被本地记录用于统计，但只有命令会产生插件回复；没有命中插件命令时，Dream 会继续使用原有的 AI 触发规则。

## 安装

先安装并配置 Dream-Moments-Dify，然后在 Dream 项目根目录执行：

```powershell
New-Item -ItemType Directory -Force plugins | Out-Null
git clone https://github.com/yishuizhe/dow-group-fun.git plugins/GroupFun
Copy-Item plugins\GroupFun\config.json.template plugins\GroupFun\config.json
python run.py
```

Dream 启动时会扫描：

```text
plugins/*/dream_plugin.py
```

插件只会收到 Dream `LISTEN_LIST` 白名单中的群聊消息。修改插件代码或配置后，请重启 Dream。

## 配置

本地配置文件：

```text
plugins/GroupFun/config.json
```

可用字段：

```json
{
  "enabled": true,
  "database_path": "data/fun_center.db",
  "max_record_days": 30,
  "top_limit": 3,
  "meme_min_users": 3,
  "meme_max_length": 50,
  "water_king_threshold": 50,
  "night_owl_threshold": 3,
  "early_bird_threshold": 3,
  "command_prefix": ""
}
```

- `meme_min_users`：同一句短文本至少被多少名**不同成员**使用后才进入梗百科。
- `command_prefix`：可选命令前缀，例如设为 `/` 后使用 `/今日水王`。
- `max_record_days`：聊天统计和时段统计的保留天数。
- `database_path`：相对路径以插件目录为基准。

`config.json` 已加入 `.gitignore`，不要把私人设置提交到公开仓库。

## 数据与隐私

默认数据库位置：

```text
plugins/GroupFun/data/fun_center.db
```

为了计算排行、梗和成就，插件会在本机 SQLite 中保存：群名、发送者昵称或 ID、文本内容和消息时间。数据不会由插件主动上传，但调用 Dream 的 AI 功能仍受所配置模型服务商的隐私条款约束。

建议：

- 仅在成员知情的自用群或测试群中启用；
- 不提交 `config.json`、`data/`、数据库、日志或聊天截图；
- 备份时只复制本地数据库，不要公开发布；
- 重置统计时，先停止 Dream，再删除 `plugins/GroupFun/data/fun_center.db*`。

## 使用示例

以下截图保留自早期版本，并已永久替换其中的个人标识。当前 `v4.0.0` 的文字格式可能略有差异。

### 今日水王

![今日水王（已脱敏）](doc/img/1.png)

### 本周水王

![本周水王（已脱敏）](doc/img/2.png)

### 梗百科

![梗百科（已脱敏）](doc/img/3.png)

### 我的成就

![我的成就（已脱敏）](doc/img/4.png)

## 开发接口

Dream 通过以下入口加载插件：

```python
create_plugin(plugin_dir, logger=None)
plugin.handle_message(message)  # -> str | None
```

`handle_message()` 返回非空文本时，Dream 会直接发送该回复并跳过本次 LLM 处理；返回 `None` 时继续原流程。插件异常由 Dream 隔离，不应导致主机器人退出。

运行测试：

```powershell
python -m unittest discover -s tests -v
python -m compileall -q group_fun dream_plugin.py tests
```

## 已知限制

- Dream 当前没有稳定的微信成员账号 ID 时，会使用成员昵称作为统计 ID；成员改名后可能被视为新用户。
- 微信 UI 只提供当前可见消息，插件只能统计 Dream 启动后实际监听到的新消息。
- 文本完全相同才会归为同一个梗；图片、语音、文件和动画表情不会进入梗统计。
- 旧 Git 历史中可能仍保留早期未脱敏截图；当前分支没有重写历史或强制推送。

## 许可证与来源

本插件继续采用 [MIT License](LICENSE)。原项目作者、历史贡献者和截图版权归各自权利人所有。

Dream-Moments-Dify 及其上游项目使用 GPLv3；本仓库的 MIT 插件通过公开插件接口独立加载。使用时还应遵守微信、模型服务商和所在地法律法规。
