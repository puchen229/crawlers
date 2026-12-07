# /opt/crawlers — 4 个轻量爬虫

面向 1 核 / 950MB 小内存服务器，只使用 `requests + beautifulsoup4`（无 Selenium / Playwright / 无头浏览器），按计划抓取内容，有新内容时通过 Telegram Bot 推送中文消息。

## 目录结构

```
/opt/crawlers
├── config.json          # token、关键词、数据源、限额
├── common.py            # HTTP（UA/15s 超时/重试 1 次/请求间 sleep）、RSS/RDF 解析、文本清洗、单实例锁、并发抓取
├── keywords.py          # 统一关键词匹配（含排除词）：中文子串 / 英文词边界 / open source、ai 别名
├── notify.py            # send_telegram()：HTML、inline 按钮、4096 字符分段、dry-run
├── charts.py            # 推送附带统计条形图（Pillow，未安装时自动跳过）
├── state.py             # 每个爬虫一个 seen 文件，最多 500 条，按链接/ID 去重
├── vps_deals.py         # VPS 优惠监控
├── github_trending.py   # GitHub 热门项目
├── ai_news.py           # AI / 科技资讯
├── video_trending.py    # B 站热榜
├── run_all.py           # 依次运行全部 4 个
├── tests/               # pytest 单元测试
├── requirements.txt     # 依赖：requests、beautifulsoup4
├── data/                # *_seen.json 去重记录
├── logs/                # 日志（自动按 5MB×3 轮转）
└── venv/                # 项目内 Python 3.14 虚拟环境
```

## 数据源与运行频率（北京时间）

| 脚本 | 频率 | 数据源 | 说明 |
|---|---|---|---|
| `vps_deals.py` | 每 30 分钟 | VPS大玩家 RSS、Hostloc 美国 VPS 版块、LowEndTalk RSS、LowEndBox RSS | 4 源并发抓取；单源失败跳过；命中关键词且未命中排除词才推送 |
| `github_trending.py` | 每天 08:05 | GitHub Search API（`created:>昨天 stars:>50`） | 失败时回退解析 `github.com/trending?since=daily`；推送 AI 相关前 5 + 总榜前 5 |
| `ai_news.py` | 每天 08:10 | HN Algolia front_page（回退 Firebase topstories）、arXiv API、量子位 RSS、Solidot RSS | 四源并发，一次请求约 1–2 秒；汇总推送：HN 前 8、arXiv 前 5、量子位前 5、Solidot 前 5 |
| `video_trending.py` | 每天 18:00 | B 站排行榜 API、热门 API、入站必刷 API | 三接口并发；科技区前 10 + 全站热门前 10 + 入站必刷前 10 |

## 推送增强

- **inline 按钮**：每条内容的链接转为消息底部按钮（每条消息最多 16 个），正文更干净
- **统计图表**：推送后附带一张按来源/板块统计的条形图（需 `pip install Pillow`，未安装时自动跳过、不影响推送）；配置顶层 `"charts": false` 可关闭
- **排除词**：`vps_deals.exclude_keywords` 命中即不推送，用于过滤误报（如"游戏/小说/影视"）

`vps_deals.py` 关键词：`CN2、GIA、香港、HK、1TB、1024G、流量、优惠、促销、特价、$5、5美元、美元`（可在 `config.json` 的 `vps_deals.keywords` 调整）。

## 填写 Telegram Token / Chat ID

编辑 `/opt/crawlers/config.json`：

```json
{
  "TELEGRAM_BOT_TOKEN": "123456:ABC...",
  "TELEGRAM_CHAT_ID": "123456789"
}
```

也支持同名环境变量覆盖（优先级更高）。

获取方法：
1. 在 Telegram 找 `@BotFather`，`/newbot` 创建机器人，拿到 token。
2. 先给机器人发一条消息，然后浏览器访问
   `https://api.telegram.org/bot<TOKEN>/getUpdates`，在 `message.chat.id` 里取 chat_id。
3. 群聊的 chat_id 通常是负数，需要先把机器人拉进群并发言。

> token 为空或 chat_id 为空时自动进入 **dry-run**：只把消息打印到 stdout，不发送请求，也**不写入 seen 记录**，所以填好 token 后首次运行会正常推送当前内容。

## 手动测试

```bash
cd /opt/crawlers

# 单个爬虫（dry-run，token 为空即可）
./venv/bin/python vps_deals.py
./venv/bin/python github_trending.py
./venv/bin/python ai_news.py
./venv/bin/python video_trending.py

# 全部依次运行
./venv/bin/python run_all.py

# 清空某个爬虫的去重记录（会重新推送当前内容）
rm data/vps_deals_seen.json
```

## 定时任务

已安装到 root 的 crontab（`crontab -l` 查看）：

```cron
*/30 * * * * /opt/crawlers/venv/bin/python /opt/crawlers/vps_deals.py >> /opt/crawlers/logs/vps_deals.log 2>&1
5 8 * * * /opt/crawlers/venv/bin/python /opt/crawlers/github_trending.py >> /opt/crawlers/logs/github_trending.log 2>&1
10 8 * * * /opt/crawlers/venv/bin/python /opt/crawlers/ai_news.py >> /opt/crawlers/logs/ai_news.log 2>&1
0 18 * * * /opt/crawlers/venv/bin/python /opt/crawlers/video_trending.py >> /opt/crawlers/logs/video_trending.log 2>&1
```

服务器系统时区已设为 `Asia/Shanghai`，以上时间即北京时间。日志由 cron 追加写入 `logs/`，不会自动轮转，长期运行可定期清理或加 logrotate。

## 已知限制

- **YouTube 不爬**：这台服务器的数据中心 IP 已被 YouTube 屏蔽，访问会要求登录验证，因此只做 B 站。
- **Hostloc 匿名受限**：未登录访问版块会返回 Discuz 提示页，解析不到帖子列表时跳过，不会报错退出。
- **LowEndTalk 可能被 Cloudflare 拦截**：当前可正常获取 RSS；若后续返回挑战页，会自动跳过。
- **B 站分区号**：需求原文写的是 `rid=36`，但 B 站 36 实际是「知识区」，科技区是 `188`。为符合“科技区排行榜”的目标，`config.json` 里使用 `ranking_rid: 188`；如需改回 36，改这一项即可。
- **GitHub API 限额**：未认证每小时 60 次；本任务每天只调用 1 次，足够。API 失败会自动回退到 trending 页面。
- **关键词过滤偏宽**：`vps_deals` 按需求用关键词命中即推送，可能包含“美元/优惠”等非 VPS 内容；想收紧就删减 `config.json` 里的关键词。
- **资源占用**：公共 API（HN/GitHub/B 站）已不限速，RSS/网页仍串行限速；各来源之间并发抓取。单进程峰值内存约 40–60MB，适合 1 核 950MB 环境。`ai_news.py` 单次运行约 1–2 秒。
- **B 站「每周必看」接口需要 wbi 签名**，故改用免签名的「入站必刷」接口。
- **统计图表依赖 Pillow**：服务器 venv 需 `pip install Pillow`（可选）；无中文字体时图表标签自动回退英文。
- **去重容量**：每个爬虫保留最近 500 条记录；超出后最旧的记录被淘汰，极端情况下很久以前的内容可能再次推送。
- **防重入**：每个爬虫入口有 flock 单实例锁，上一个 cron 周期未结束时本次直接退出，不会重叠运行。
- **日志轮转**：日志同时写入 `logs/<脚本名>.log`，按 5MB×3 自动轮转；cron 里的 `>> logs/*.log` 重定向仍可保留，也可移除。
