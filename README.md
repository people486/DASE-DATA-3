# 新豆瓣电影评分与兴趣社区

基于 PostgreSQL、Python 和 Flask 的本地课程项目。全部业务数据存储在 PostgreSQL，包含电影检索、观看状态、评分短评、统计榜单、片单、点赞、关注与动态。

本目录作为 GitHub 仓库根目录，保留源码、SQL、清洗数据、来源清单、设计与测试文档、演示截图，以及可编辑 Word 实验报告。便携运行环境、离线依赖、运行数据库、原始采集响应和验收辅助材料放在仓库外的同级文件夹“大作业二_本地辅助”，不需要上传 GitHub。

## 目录

| 位置 | 内容 |
|---|---|
| `code/app.py`、`code/db.py` | 后端接口与 PostgreSQL 连接 |
| `code/schema.sql` | 建表、约束、索引和评分统计视图 |
| `code/static/` | 简易中文页面 |
| `code/scripts/` | 采集、清洗、导入和演示数据脚本 |
| `code/data/movies.json` | 20部电影、40条来源短评的清洗数据 |
| `code/data/source_manifest.json` | 来源请求地址、采集元数据、原始文件名及摘要 |
| `code/tests/` | 34项真实 PostgreSQL 集成测试及运行说明 |
| `docs/数据库设计说明.md`、`docs/ER图.png` | 完整 ER、字段、约束、索引与统计设计 |
| `docs/API.md` | 核心 API 说明 |
| `docs/AI使用日志.md` | 技术相关 AI 使用过程与总结 |
| `docs/测试用例与结果.md`、`docs/test-results.json` | 测试步骤、输入、预期与实际结果 |
| `docs/screenshots/` | 7张实际界面截图 |
| `报告/项目完成报告_可修改.docx` | 可编辑实验报告 |

## 安装依赖

准备 Python 3.9 或更高版本、PostgreSQL 14 或更高版本。验证使用 Python 3.9 与 PostgreSQL 14。先在 `code` 目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Linux/macOS 可使用 `source .venv/bin/activate` 激活虚拟环境。GitHub 仓库不包含 Python、PostgreSQL 二进制和平台相关的离线依赖。

## 建库、导入与启动

以下为自备 PostgreSQL 的示例。使用本机数据库管理员账号创建专用账号和数据库；`change-me` 是示例口令，应替换为自己的实际口令。

```powershell
psql -U postgres -c "CREATE ROLE douban_app LOGIN PASSWORD 'change-me';"
psql -U postgres -c "CREATE DATABASE new_douban OWNER douban_app ENCODING 'UTF8';"

# 仍在 code 目录；按自己的用户名、口令、端口修改连接信息。
$env:DATABASE_URL='postgresql://douban_app:change-me@127.0.0.1:5432/new_douban'
psql "$env:DATABASE_URL" -v ON_ERROR_STOP=1 -f schema.sql
python scripts/import_data.py
python scripts/seed_demo.py
python app.py
```

打开 http://127.0.0.1:8765 。配置示例见 `code/.env.example`；运行前需把配置设置到环境变量中，程序不自动读取 `.env`。已有同名账号或数据库时，无须重复创建，应核对所有者和连接信息。

演示账号 `student_a`、`student_b`，密码均为 `Demo12345`；也可以自行注册。演示账号和演示评论均有明确标注。密码使用带随机盐的 PBKDF2 哈希，不保存明文。`seed_demo.py` 用于初始化或主动恢复演示记录，日常启动直接运行 `app.py`，不会重新播种演示内容。

## 运行测试

单独创建测试数据库，禁止使用演示库或已有业务库代替：

```powershell
psql -U postgres -c "CREATE DATABASE new_douban_test OWNER douban_app ENCODING 'UTF8';"
python tests/test_system.py --database-url postgresql://douban_app:change-me@127.0.0.1:5432/new_douban_test
```

测试脚本只允许本机、名称以 `test_` 开头或以 `_test` 结尾的数据库。每项测试会清空独立测试库的测试表并创建自己的样本，不修改 `new_douban`。默认更新 `docs/test-results.json`，可通过 `--output` 指定其他输出位置。静态 Word 报告不会随测试重跑自动更新。

正式记录为34项通过，覆盖账号、检索、评分短评增改删、星级统计、SQL约束、社区互动、操作权限和重复导入。完整步骤和实际输出见测试文档及 JSON。

## 数据采集与来源

仓库已包含可离线导入的清洗文件 `code/data/movies.json`。来源信息保存在 `code/data/source_manifest.json`；其中原始文件名和摘要用于追溯采集，原始响应不属于仓库上传内容，本地副本保存在“大作业二_本地辅助/原始采集数据”。

需要重新采集时，在 `code` 目录执行：

```powershell
python scripts/crawl.py --limit 20 --delay 1.2
python scripts/clean_data.py
python scripts/import_data.py
```

采集脚本从豆瓣 Top250 获取少量电影 ID，再使用公开移动页面 JSON 接口取得字段及每部至多两条公开短评，不登录。重跑后在 `code/data/raw/` 生成新的原始响应和 `manifest.json`，该目录已由 `.gitignore` 排除。清洗脚本读取此新目录；首次复现已有系统无需重跑采集，直接导入仓库中的清洗数据即可。

简介和短评只保留少量摘录并保留来源链接。豆瓣来源评分为10分制，本站评分为1—5星；来源短评与本站评论独立保存，来源评分不参与本站榜单或星级统计。

## 本地便携辅助环境

若保留了同级“大作业二_本地辅助”，可以在该文件夹双击 `启动系统.cmd`。它通过随带 Python、离线依赖和 PostgreSQL 运行本仓库源码；双击 `停止系统.cmd` 关闭本作业实例，双击 `运行测试.cmd` 在独立测试库验证。

辅助启动入口通过 `PYTHONPATH` 加载辅助依赖，通过 `DOUBAN_STATE_DIR` 指向“大作业二_本地辅助/本地数据”，避免把本地数据库和日志写入提交目录。辅助文件夹需要与本仓库文件夹保持同级；从 GitHub 单独克隆源码时，按上面的安装、建库和启动步骤运行即可。

`run_local.py` 是可选的本地 PostgreSQL 实例管理源码；可用 `PG_BIN` 指定 PostgreSQL 的 `bin` 目录，`PGPORT`、`APP_PORT` 指定端口。PostgreSQL 14 中文安装路径兼容处理、便携运行检查和本地数据说明见辅助文件夹中的验收资料。

## 演示与报告

可按“电影搜索与标签筛选 → 查看来源信息和本站统计 → 登录并评分短评 → 修改评分核对统计 → 片单与推荐语 → 点赞与关注动态”的顺序展示。README、数据库设计和测试记录都位于仓库中，可以对应具体表、约束和结果说明。

Word 报告首页的姓名、学号、实际仓库地址由本人补充。修改完成后自行导出 PDF 并上传水杉。
