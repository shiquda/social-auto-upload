# Fork 维护说明

本目录是 [`shiquda/social-auto-upload`](https://github.com/shiquda/social-auto-upload) 的工作副本，upstream 是 [`dreammis/social-auto-upload`](https://github.com/dreammis/social-auto-upload)。本地 `main` 带着抖音相关补丁，同时定期合并上游新功能。

本文档记录远端关系、同步流程、补丁清单、合并后检查、安装与回滚方式。命令都在仓库根目录执行。

## 远端与分支

| 远端 | URL | 用途 |
| --- | --- | --- |
| `origin` | `https://github.com/shiquda/social-auto-upload.git` | 我们的 fork，日常 push 目标 |
| `upstream` | `https://github.com/dreammis/social-auto-upload.git` | 上游主仓，只 fetch、不 push |

`main` 跟踪 `origin/main`。分支策略：

- `main` 是发布线，也是唯一长期分支；本地补丁和上游合并都落在这里。
- 功能分支从 `main` 切出，命名 `feat/<主题>` 或 `fix/<主题>`，验证后再合回 `main`。
- 不允许 force-push、不允许改写已推送历史、不允许删除远端分支、不允许向 `upstream` 推送、不允许未经要求打标签。
- 合并上游用普通 merge，保留合并节点，不用 rebase 把本地补丁摊到上游提交上。

## 定期同步上游

频率：每周一次；上游发版、或抖音/公众号链路报错时立即执行。

```bash
git fetch upstream
git log --oneline main..upstream/main      # 待合并的上游提交
git diff --stat main...upstream/main       # 涉及文件
git merge upstream/main                    # 生成合并节点
git push origin main
```

冲突处理规则：

1. 本地行为修复优先：抖音登录、预填、发布链路的既有行为不被上游覆盖。
2. 上游新增功能全收：新平台、新命令、新文档按上游原样合并，不裁剪。
3. 上游已包含等价修复时，删除本地重复实现，并在该合并提交的说明里写清「上游 #<编号> 已覆盖，移除本地 <提交> 的对应逻辑」，同时更新下面的补丁清单。
4. 依赖冲突以 `pyproject.toml` 为准。改完执行 `uv lock` 更新 `uv.lock` 并一起提交；不顺手升级无关包。
5. 合并后必须先跑完「合并后检查」再推送。

## 本地补丁清单

截至 2026-12-01，`main` 的合并节点是 `516b260`，上游基线是 `ea11309`（2026-11-27）。上游关联项按主题人工核对，状态为 GitHub 上的实际状态。

| 提交 | 内容 | 理由 | 上游关联 |
| --- | --- | --- | --- |
| `b50cb09` | 抖音 `upload-video --prepare-only` 人工预填；会话校验改为等页面就绪再判定 | 平台把自动提交判为异常操作；固定延时校验会误判已登录 | #294（账户 profile 隔离与发布加固，open）、#224（headless 登录被判自动化，open） |
| `7b33263` | 定时发布时间用 fill 覆写并回读；发布点击循环上限 40 次；简介自带 `#话题` 去重 | macOS 上 `Control+KeyA` 不是全选，会把新时间追加到默认值后；平台拒绝表单时旧实现无限空转 | #294 |
| `fa10711` | 登录完成与 `check` 统一走创作者用户信息 API（`status_code=0`）；移除阻塞文档加载的 stealth 初始化脚本；二维码选择器兜底、扫码页签按需点击、失效二维码按新 src 刷新、临时 PNG 全路径清理；新增 15 项登录回归测试 | 原实现的 URL/Cookie/上传控件判定在慢加载和二次验证下误判；旧 stealth 脚本让 `creator.douyin.com` 卡在 DOMContentLoaded | #230（2026 Q2 创作者中心改版后 `sau douyin login` 全链路失败，open）、#224、#311（移除 blocking 的 stealth 注入，open） |
| `cc45d21` | `uv.lock` 补 tinycss2 1.5.1 与 webencodings 0.6.1 | `pyproject.toml` 已声明 `tinycss2`，锁文件未同步 | 无，上游补锁文件后自然消失 |

补丁退场：

- 逐项对照上表「上游关联」。上游合并等价实现后，删掉本地对应逻辑（保留测试），在该提交说明里记录来源，然后从本表删除该行。
- 退场判断以实际行为为准，不只以 issue/PR 标题为准：合并后按「合并后检查」验证登录、`check` 与出码，再跑一次预填路径。
- 上游长期不动而本地实现已稳定的补丁，可以向上游提 PR，接受与否不影响本地继续持有。

## 合并后检查

```bash
cd /Users/jim/repo/social-auto-upload

# 1. 单元测试
.venv/bin/python -m unittest tests.test_douyin_login -v     # 15 项
.venv/bin/python -m unittest tests.test_wechat_uploader      # 上游公众号单元测试 9 项

# 2. CLI 入口
sau --help
sau douyin --help
# 期望：平台列表里同时有 douyin 与 wechat

# 3. 真实会话只读校验（不改 cookie）
sau douyin check --account video_main                        # 期望输出 valid
```

登录出码 smoke（不扫码、只验证二维码能保存、进程进入等待）：

```bash
cd /Users/jim/repo/social-auto-upload
rm -f cookies/*login_probe*
sau douyin login --account login_probe --headless &
login_pid=$!
sleep 20
ls cookies/douyin_login_probe_login_qrcode_*.png   # 20 秒内应已保存二维码
kill "$login_pid"                                   # 本步骤不扫码，直接结束
wait "$login_pid" 2>/dev/null
rm -f cookies/*login_probe*
```

判定标准：20 秒内出现 PNG，且日志有「请扫码，小人正在耐心等待登录完成」；缺任一项即为出码失败，先查登录链路再考虑合并。杀掉进程不会留下浏览器残留，正常退出时临时 PNG 也会自清理。

`sau douyin check --account video_main` 依赖本机已存在的 `cookies/douyin_video_main.json`；没有这个账号时换成任一可用账号，只读校验不写 cookie。

上传/发布路径只在改动涉及它们时才验：`sau douyin upload-video --prepare-only --headed`，在浏览器里核对预填结果后直接关闭，不点发布；登录 smoke 与预填都只用探测账号，不碰 `video_main` 的正式会话。

任何一项不通过就不要推 `main`。

## CLI 安装与更新

- 虚拟环境在 `.venv`，项目以可编辑方式安装（PEP 660），源码改动立即生效。
- `sau` 入口：`~/.local/bin/sau` → `./.venv/bin/sau`，console script 的 shebang 指向 `.venv/bin/python3`。

只有 `pyproject.toml` 的入口或打包配置变化时才需要重装：

```bash
uv pip install --python .venv/bin/python3 --no-deps -e .
```

依赖按锁文件同步：

```bash
uv lock     # 改了 pyproject.toml 后刷新锁
uv sync     # 按 uv.lock 装齐依赖
```

`--no-deps` 的安装方式只刷新项目本身，不会动现有依赖、配置和 `cookies/`；因此不要用 `pip install` 直装到 `.venv` 造成版本漂移。浏览器驱动仍是 `patchright install chromium`，升级 Chromium 与合并上游分开做。

## 回滚

`main` 只前进，不回退、不重写。两种回滚：

- 已推送的问题提交：`git revert <提交>` 后按正常流程 push，保留历史。
- 只想让本机先跑旧代码：切到该提交或开临时分支

```bash
git switch -c rollback/2026-12-01 <good-commit>
# 若那次改动动了入口或打包配置，再执行：
uv pip install --python .venv/bin/python3 --no-deps -e .
```

因为 `sau` 执行的是当前工作副本，切分支即切换 CLI 版本；处理完切回 `main`。账号文件在 `cookies/`（已 gitignore），切分支不会影响。回滚后同样跑一遍「合并后检查」。

## 发布与打标签

- 只有用户明确要求时才打标签：`git tag -a vX.Y.Z -m "..."`，然后 `git push origin vX.Y.Z`。
- 标签只打在 `main` 上，已推送的标签不改写、不删除。
- 日常合并先在 `CHANGELOG.md` 的 `Unreleased` 下记录，发布时再复制到 Release notes。

## 已知风险

- 抖音创作者中心改版会再次打断登录；每次合并后先跑登录 smoke。
- `uploader/douyin_uploader/main.py` 是上游与本地改动重叠最多的文件，也是最可能的冲突点；上游合并 #294、#311 后按补丁清单退场。
- #224 未关闭：无头登录仍可能被平台判为自动化。出码 smoke 只证明二维码可保存，不代表扫码后一定可用；正式登录建议 `--headed`。
- 公众号模块是上游新功能，本地只有上游自带的 9 项单元测试覆盖，没有真实发表验收记录。
