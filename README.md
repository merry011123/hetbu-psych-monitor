# 河北师大心理系学术讲座监控

监控 [河北师范大学心理系官网](https://psych.hebtu.edu.cn/) 首页的【学术动态】栏目，
发现新的讲座/学术报告时通过 Server酱（方糖）推送到微信。跑在 GitHub Actions 上，免费、免服务器。

## 它怎么判断"一条新讲座"

1. **定位列表**：首页上有两个 `<ul class="tzgg-ul">`，一个是【通知公告】、一个是【学术动态】。
   前者日期形如 `03/13 + 2026`，后者形如 `26 + 2026.11`——脚本用"span 里带点"这一点精准锁定学术动态，
   不会把招聘/免试/答辩抓进来。
2. **标题过滤**：标题含 `招聘 / 免试 / 答辩 / 调剂 / 复试 / 录取 / 公示 / 名单 / 考试` 直接丢弃。
3. **正文判定**：请求详情页 `<div class="con">`，正文含 `主讲人 / 讲座 / 报告` 任一关键词才算讲座。
4. **去重**：`seen.json` 记录已推送过的详情页 URL，只推新的。
5. **首次运行静默归档**：`seen.json` 是空的时候，只把现有讲座记进去，不推送，避免一上手被 3 条旧消息轰。

## 部署（3 步）

1. 新建一个 GitHub 仓库（Public/Private 都行），把本目录全部文件传上去。
   注意 `seen.json` 必须在**仓库根目录**，`.github/workflows/check_notices.yml` 路径不能改。
2. 仓库 → Settings → Secrets and variables → Actions → **New repository secret**
   - Name：`SERVERCHAN_SENDKEY`
   - Value：你的方糖 SendKey（形如 `SCTxxxxxxxx`，在 [sct.ftqq.com](https://sct.ftqq.com) 登录后取）
3. 仓库 → Actions → 左侧选「河北师大心理系学术讲座监控」→ 右上 **Run workflow** → 勾上 `test_push` → Run。
   微信收到「【测试】河北师大心理系讲座监控」就说明配好了。

之后脚本按 cron 自动跑：**北京时间 08:00–22:30，每 30 分钟一次**（UTC `0,30 0-14 * * *`）。

## 本地调试

```bash
pip install -r requirements.txt

# 只看判定结果：不推送、不写 seen.json
SERVERCHAN_SENDKEY=xxx python check_notices.py --dry-run

# 只测推送通道
SERVERCHAN_SENDKEY=xxx python check_notices.py --test
```

Windows PowerShell 下用 `$env:SERVERCHAN_SENDKEY="xxx"; python check_notices.py --dry-run`。

期望输出（正常情况）：

```
[info] 列表共 4 条，本轮检查前 4 条
[hit ] 命中讲座: 启心讲坛（第31期）· 学理系列：从物质富足走向精神富有...
[hit ] 命中讲座: 启心讲坛（第29期）· 学理系列：Functions of the Mind...
[skip] 非讲座: 学术动态：心理学系举办2026年研究生真知文化节…
[hit ] 命中讲座: 启心讲坛 （第28期）· 学理系列：远方并不远…
[dry-run] 首次运行，将静默归档 3 条，不推送
```

## 状态文件 seen.json

```json
{
  "seen": ["https://...详情页 URL..."],
  "updated_at": "2026-11-27T20:30:00"
}
```

- **只有真的推送了新讲座才会改写它**，没有新增时脚本直接退出，不产生 commit。
- 上限 300 条，超出自动丢最早的。
- 想让某条重新推送：从 `seen` 数组里删掉那个 URL 即可（别整文件删——整个删掉等于"首次运行"，只会静默归档，不会重推）。

## 注意事项

- **微信通知不显眼**：Server酱消息落在「方糖」服务号里。在微信里把该服务号设为置顶 / 开启消息提醒能明显改善。
  想要更强提醒，Server酱 Turbo 版支持自定义通道（企业微信机器人、钉钉、飞书），只需替换 `push()` 函数实现。
- **额度**：Server酱免费版每天 5 条。本脚本只在有新增时推送，正常够用。
- **抓取失败的排查**：GitHub runner 在海外，如果校园网封境外 IP，日志会显示 `[error] 首页抓取失败`。
  这种情况脚本以退出码 1 结束，Actions 会标红，不会给你推垃圾消息。
  备选方案：把同一个脚本丢到自己电脑 / VPS 上用 cron 跑，或给 runner 配代理。
- **官网改版的排查**：如果日志显示 `未解析到【学术动态】条目`，说明 `ul.tzgg-ul` / `date-tz` 结构变了，
  改 `parse_list()` 里的选择器即可，其余逻辑不用动。
- **GitHub 定时任务的脾气**：cron 有 5–20 分钟随机延迟，偶尔漏跑，属平台行为。
  另外仓库连续 60 天没有任何 commit 会被自动停用 schedule——本方案只在有新讲座时提交，
  如果某个假期长时间没讲座，手动进 Actions 点一次 Run workflow 即可保活。

## 文件说明

| 文件 | 作用 |
|---|---|
| `check_notices.py` | 主脚本，抓取 + 判定 + 推送 + 状态维护 |
| `seen.json` | 去重状态，必须随仓库提交 |
| `.github/workflows/check_notices.yml` | 定时触发、跑脚本、回写状态 |
| `requirements.txt` | requests + beautifulsoup4 |
