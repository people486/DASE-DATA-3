# 核心 API 说明

本系统使用 Python Flask、参数化 SQL 和 PostgreSQL。页面入口为 `http://127.0.0.1:8765/`。接口路径与前端 `code/static/app.js` 对应；业务数据及登录会话均保存在 PostgreSQL 中。

## 1. 通用约定

请求正文采用 JSON，设置 `Content-Type: application/json`。成功响应为 `{"ok":true,"data":...}`，失败响应为 `{"ok":false,"error":"中文说明"}`。日期时间返回带时区的 ISO 8601 字符串；评分均分为 JSON 数字，无有效评分时为 `null`。列表接口的 `data` 是数组，不是分页对象。

注册或登录后，浏览器收到 `new_douban_session` Cookie。Cookie 设置 `HttpOnly`、`SameSite=Lax`，有效期 7 天。服务端只在 `sessions` 表中保存令牌的 SHA-256 散列，并检查到期时间；退出登录删除对应会话。密码由 Werkzeug 使用 PBKDF2 散列保存，不在响应中返回。服务默认绑定 `127.0.0.1`，本课程本地 HTTP 演示未开启 Secure Cookie。

写请求如果带有 Origin，必须与请求的协议、主机和端口完全一致；不接受跨站写入。不带 Origin 的 SQL/API 验证工具可正常测试。接口以当前会话确定用户身份，不能通过正文中的 `user_id` 冒充他人。

| 状态码 | 含义 |
| --- | --- |
| 200 / 201 | 查询、修改、删除成功；新建记录通常返回 201 |
| 400 | 输入类型、长度、星级、业务条件或数据库 CHECK 约束不合法 |
| 401 | 需要登录，或用户名、密码不正确 |
| 403 | 试图修改他人内容，或跨来源写入 |
| 404 | 指定记录、页面或接口不存在 |
| 409 | 用户名、同用户同电影评分、点赞、关注或片单条目重复 |
| 413 | 请求正文超过 64 KiB |
| 503 | PostgreSQL 未运行、连接配置错误，或数据库尚未初始化 |

## 2. 用户账号

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| GET `/api/me` | 无 | 当前公开用户对象；未登录为 `null` |
| POST `/api/register` | `username,password,nickname` | 新用户对象并自动登录；用户名唯一，重复返回 409 |
| POST `/api/login` | `username,password` | 用户对象并建立新会话；账号密码错误为 401 |
| POST `/api/logout` | 无 | `null`；删除服务端会话和 Cookie |

用户名为 3—32 个字母、数字、下划线或汉字；密码为 6—128 个字符；昵称为 1—40 个字符。公开用户字段为 `id,username,nickname,created_at`。用户列表和个人详情额外提供 `follower_count,following_count,is_following`。

## 3. 电影浏览、检索和统计

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| GET `/api/tags` | 无 | 标签名称字符串数组 |
| GET `/api/movies` | 可选查询参数 `q,tag,sort` | 电影数组；q 按名称关键词匹配，tag 按完整标签名筛选；可组合使用 |
| GET `/api/movies?sort=rating` | 同上 | 本站均分降序，再按评分人数降序，最后按 ID；无评分电影排在末尾 |
| GET `/api/movies/<id>` | 电影 ID | 电影详情、星级分布、本站短评、来源短评和当前用户记录 |

电影对象字段为 `id,douban_id,title,year,director,summary,source_url,source_rating,fetched_at,tags,avg_rating,rating_count`。`tags` 为字符串数组。`source_rating` 是豆瓣来源 10 分制评分，仅作来源信息展示；`avg_rating` 是本站 1—5 星评分均值。

详情响应 `data` 包含：

| 字段 | 内容 |
| --- | --- |
| `movie` | 上述电影对象 |
| `star_counts` | `{"1":人数,"2":人数,"3":人数,"4":人数,"5":人数}` |
| `reviews` | 当前电影全部本站评分短评记录，按发表时间倒序 |
| `source_reviews` | `author,content,rating,source_url` 数组；来源短评单列展示，不参加本站均分或点赞 |
| `own_status` | 当前用户的“想看/在看/看过”，未标记或未登录为 `null` |
| `own_review` | 当前用户的评分短评记录，没有记录或未登录为 `null` |

普通视图 `movie_rating_stats` 实时计算均分、人数和星级分布。`COUNT(rating)` 仅计非空评分，只有短评的记录不增加评分人数；未评分作品显示 `null` 均分与 0 人数。标签、点赞数分别查询，避免多表联结把评分记录扩增后重复计数。

关键词中的 `%`、`_` 和反斜杠按照普通字符处理，所有数据参数均通过 psycopg2 参数绑定。当前小规模数据采用 `ILIKE '%关键词%'`；普通作品名 B-tree 索引适用于等值查询，不声称能加速任意包含式模糊搜索。

## 4. 状态标记、评分和短评

以下所有写接口均须登录。

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| PUT `/api/movies/<id>/status` | `status` 为“想看/在看/看过” | `null`；存在则更新，不存在则新增 |
| DELETE `/api/movies/<id>/status` | 无 | `null`；仅删除自己的状态，重复取消可成功 |
| POST `/api/movies/<id>/reviews` | `rating,content` | 新评分短评对象；同一用户对同一电影重复新增返回 409 |
| PUT `/api/reviews/<id>` | `rating,content` | 修改后的对象；仅允许作者操作 |
| DELETE `/api/reviews/<id>` | 无 | `null`；仅允许作者操作，同时由外键级联删除该短评的点赞 |

`rating` 必须为 JSON 整数 1—5 或 `null`，不能用布尔值、字符串或小数代替。`content` 是最多 2000 字符的文本，评分与有效短评至少存在一项。状态表独立，标记“想看”无须评分。PUT 按传入正文替换这条记录的评分和内容；想保留某项时应一同发送。

评分短评对象字段为 `id,user_id,movie_id,rating,content,created_at,updated_at,username,nickname,movie_title,like_count,liked`。

示例：

```json
{"rating":5,"content":"人物塑造很完整，值得重看。"}
```

## 5. 短评点赞

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| POST `/api/reviews/<id>/like` | 无 | `null`；须登录，只能点赞他人的非空短评，重复为 409 |
| DELETE `/api/reviews/<id>/like` | 无 | `null`；取消自己的点赞，重复取消可成功 |

点赞总数来自 `review_likes` 的实际记录，不冗余保存到 reviews 表。复合主键 `(user_id,review_id)` 防止同用户重复点赞。只有评分、没有文字短评的记录不能点赞。

## 6. 用户关注与动态

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| GET `/api/users` | 无 | 用户数组，含关注数、粉丝数和当前用户是否已关注 |
| GET `/api/users/<id>` | 用户 ID | `{user,statuses,reviews,collections,followers,following}` |
| POST `/api/users/<id>/follow` | 无 | `null`；须登录，重复关注为 409，关注自己为 400 |
| DELETE `/api/users/<id>/follow` | 无 | `null`；取消关注，重复取消可成功 |
| GET `/api/feed` | 无 | 须登录；所关注用户最近发表的评分短评，按发表时间及 ID 倒序，最多 100 条 |

个人记录中的状态项包含 `movie_id,title,status,updated_at`；followers 与 following 均为公开用户数组。系统为公开兴趣社区原型，其他用户也可以查看公开观影记录和片单。动态不复制一份业务数据，而是通过 follows 和 reviews 查询，删除评论后相应动态自然消失。

## 7. 片单管理

| 方法和路径 | 输入 | 输出和规则 |
| --- | --- | --- |
| GET `/api/collections` | 无 | 所有公开片单数组 |
| POST `/api/collections` | `name,description` | 新片单对象；须登录 |
| GET `/api/collections/<id>` | 片单 ID | `{collection,items}` |
| PATCH `/api/collections/<id>` | 可选 `name,description` | 修改后片单对象；仅所有者可操作，省略字段保留原值 |
| DELETE `/api/collections/<id>` | 无 | `null`；仅所有者可操作，级联清除片单条目 |
| POST `/api/collections/<id>/items` | `movie_id,note` | `null`；仅所有者可添加；重复电影为 409 |
| DELETE `/api/collections/<id>/items/<movie_id>` | 无 | `null`；仅所有者可移除；条目不存在为 404 |

片单名称为 1—100 字符；简介、推荐语各最多 2000 字符。片单对象字段为 `id,user_id,name,description,created_at,username,nickname,item_count`。条目字段为 `movie_id,title,year,note,added_at`。同一电影可以进入不同片单，同一片单内不能重复。

## 8. 事务与权限说明

每个请求使用独立 PostgreSQL 连接。成功响应前提交事务；失败时回滚并关闭连接。修改或删除评分、片单时，先锁定目标行并检查 `user_id` 是否为当前会话用户；所有写入采用参数化 SQL。数据库还通过主外键、唯一约束、非空和取值范围约束兜底，业务层不能代替这些约束。

本系统提供本地课程演示所需的注册、登录和操作权限。未实现邮箱找回、网站部署和管理员审查功能，这些不在本次 PDF 的必做范围中。
