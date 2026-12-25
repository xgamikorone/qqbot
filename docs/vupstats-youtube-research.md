# VUPStats YouTube 接入调研

第一版提供群聊和频道共用的只读查询：`/yt 直播 [频道]`、
`/yt 预告 [频道]`，以及用于查找参数的 `/yt 频道 [关键词]`。不需要为第一版申请
YouTube API Key、改数据库或增加定时任务。

频道 ID、全称、`@handle` 和配置别名支持精确匹配；名称匹配忽略大小写和
全半角差异。没有精确命中时再找前缀和片段。多条匹配会列出候选；拼写相似
仅作为提示，不会自动查询。别名维护在
[`config/youtube_aliases.yaml`](../config/youtube_aliases.yaml)（数字别名需加引号）。
例如 `/yt 直播 樱巫女`、`/yt 直播 miko`、`/yt 频道 みこ`。
查询范围只限已监控频道；频道列表缓存五分钟，直播和预告按需查询。

## 公开接口

以下路径均相对于 `https://www.vupstats.moe/api`，方法为 GET。
参数及语义来自 [VUPStats OpenAPI 契约](https://www.vupstats.moe/api/openapi.json)。

| 路径 | 参数与含义 | Bot 用途 |
| --- | --- | --- |
| `/youtube/channels` | 已启用的监控频道，按监控顺序列出 | 显示频道名称、`@handle`、频道 ID；不能当成全站搜索 |
| `/youtube/live` | 可选 `channel_id`；只列最近五分钟检查过的启用场次 | 查询正在直播、标题、观众数 |
| `/youtube/upcoming` | 可选 `channel_id`；计划时间从早到晚 | 查询直播预告 |
| `/youtube/sessions` | 可选 `channel_id`、`video_id`、`status`；也包含停用或移除频道的保留记录 | 第二阶段做历史或按视频查询 |
| `/youtube/viewers` | 必传 `video_id`；返回 UTC 观众采样 | 第二阶段展示该场次的观众走势 |
| `/youtube/health` | 独立检查 YouTube 心跳 | 可选运维检查，不展示原始内部诊断字段 |

分页接口使用 `limit`（1–1000）和 `offset`（0–10000000）；默认每页
100 条，`viewers` 默认 1000。`channel_id` 是 `UC` 加 22 位字母、数字、
下划线或连字符；`video_id` 是相同字符集的 11 位标识。
`sessions.status` 可取 `live`、`upcoming`、`ended`、`unavailable`。

## 匿名实测与限制

不附带鉴权或自定义来源头，请求 [健康](https://www.vupstats.moe/api/youtube/health)、
[频道](https://www.vupstats.moe/api/youtube/channels?limit=1)、
[在播](https://www.vupstats.moe/api/youtube/live?limit=1)、
[预告](https://www.vupstats.moe/api/youtube/upcoming?limit=1)、
[场次](https://www.vupstats.moe/api/youtube/sessions?limit=1)，以及
用在播场次 `video_id` 请求 [观众采样](https://www.vupstats.moe/api/youtube/viewers?video_id=RNSWRjIMAWc&limit=1)，均返回 HTTP 200；本次都有数据。
另外，无匹配记录的观众采样查询返回 `200 []`，不是请求失败。
契约列出可选的 `authorization`、`http-origin` 请求头；匿名访问是本次
实测结果，不代表未来权限、调用频率或数据保留期有保证。

实测列表返回顶层 JSON 数组。频道记录包含 `channel_id`、`title`、
`handle`；场次记录包含 `video_id`、`channel_title`、`title`、`status`、
`scheduled_start_time`、`actual_start_time`、`actual_end_time`、
`concurrent_viewers` 与 `checked_at`；观众采样包含 `video_id`、
`sampled_at`、`viewers`。列表 Schema 没有逐一规定字段，客户端应容忍
空值与缺失字段，不把未知人数渲染成 0，不把监控样本当成实时数据。

根据契约，`/admin/youtube/*` 单独使用 `admin-authorization`，包括聊天
和会员事件、配额、监控名单修改和数据删除，不接入公开 bot 命令。
未尝试请求这些管理接口，也未使用任何生产凭据或向 QQ 发消息。

## 实现建议

- 新增 `integrations/vupstats_youtube.py`，固定外部 API 根地址和端点，
  不复用 `LIVE_MONITOR_API_TOKEN` 或向外站转发现有认证头。短超时、
  小分页、短缓存；分别处理无记录、超时、上游错误与响应格式异常。
- `commands/youtube.py` 复用 [`ImageQueryCommand`](../commands/image_query.py)
  的频道／群聊入口，使用仓库字体生成北京时间表格。每张最多 15 条，
  每次最多 3 张；在原命令末尾加 `-p 2` 查看第 46 条起的结果。
  直播和预告翻页会重新请求，场次变化时可能出现重复或遗漏。
- 历史、走势图及自动通知另做；第一版用离线替身测试参数、空数组、空字段、
  超时和两种消息场景，无需变更现有 B 站命令或服务配置。
