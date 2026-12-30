# 集成测试

测试使用真实 PostgreSQL 和 Flask test_client。test_client 通过本进程调用HTTP路由，路由实际连接 PostgreSQL；没有用 SQLite、内存业务数据库或模拟 SQL。

## 运行

先按根目录 README 准备 PostgreSQL 和 Python 依赖，再单独创建测试数据库 `new_douban_test`。在 code 目录执行：

```powershell
python tests/test_system.py --database-url postgresql://douban_app:change-me@127.0.0.1:5432/new_douban_test
```

请将示例中的用户名、口令和端口替换为实际连接信息。使用仓库外的便携辅助环境时，也可以直接运行其 `运行测试.cmd`。

可用 `--output` 指定结果 JSON 路径；默认写入提交文件夹的 `docs/test-results.json`。

安全检查只允许本机 PostgreSQL，数据库名必须以 `test_` 开头或以 `_test` 结尾。每项测试前清空测试库的用户、作品及关联表并创建自己的测试数据，不能将演示数据库作为测试数据库。脚本不会创建、删除整个数据库，也不会修改演示库。

## 测试范围

34项覆盖：示例查询、注册登录退出、密码散列、访客权限、名称搜索、标签筛选、独立状态标记、评分短评增改删、重复评分、非法星级、仅短评的统计口径、均分与星级分布变化、高分榜、SQL范围/唯一/外键约束、点赞取消及删除级联、关注粉丝与动态、片单管理及推荐语、越权与身份伪造、跨站写请求、缺失资源、建表幂等、直接SQL社区约束、清洗数据重复导入并保留本站评分、纯评分记录不允许短评点赞。

每条结果包含名称、步骤、输入、预期、实际、状态及实际HTTP响应/SQLSTATE明细。执行时间和数据库名自动写入结果。依赖下载或连接错误不计作功能测试通过。
