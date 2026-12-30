"""对独立 PostgreSQL 测试库执行集成测试，并输出教师可核对的测试记录。

运行示例：
python tests/test_system.py --database-url postgresql://douban_app@127.0.0.1:55439/new_douban_test
仅接受本机且名称以 test_ 开头或以 _test 结尾的数据库。
测试会清空该测试库的业务表，绝不使用演示库，也不使用 SQLite 或模拟数据库。
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
import tempfile
import traceback
import unittest
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "vendor"), str(ROOT)]

import psycopg2
from werkzeug.security import check_password_hash
from app import create_app


def case(number, name, steps, inputs, expected):
    def decorate(method):
        method.case_info = {
            "id": f"T{number:02d}", "name": name, "steps": steps,
            "input": inputs, "expected": expected,
        }
        return method
    return decorate


DATABASE_URL = ""
SCHEMA = ROOT / "schema.sql"


@contextmanager
def connection():
    conn = psycopg2.connect(DATABASE_URL)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def safety_check(url):
    parsed = urlparse(url)
    name = unquote(parsed.path.lstrip("/"))
    if parsed.scheme not in ("postgresql", "postgres"):
        raise ValueError("必须提供 PostgreSQL URL")
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("测试脚本只允许连接本机数据库")
    if not re.search(r"(^test_|_test$)", name):
        raise ValueError("安全限制：数据库名必须以 test_ 开头或以 _test 结尾")
    with psycopg2.connect(url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            if cur.fetchone()[0] != name:
                raise ValueError("连接后的数据库名与 URL 不一致")


class SystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        safety_check(DATABASE_URL)
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA.read_text(encoding="utf-8"))
        cls.app = create_app(DATABASE_URL)
        cls.app.config.update(TESTING=True)

    def setUp(self):
        self.observations = []
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute("TRUNCATE users, movies, tags RESTART IDENTITY CASCADE")
                ids = []
                for did, title, year, rating in [
                    ("test-001", "课堂测试电影甲", 2001, 9.8),
                    ("test-002", "课堂测试电影乙", 2002, 8.8),
                    ("test-003", "另一部测试片", 2003, 9.9),
                ]:
                    cur.execute(
                        "INSERT INTO movies(douban_id,title,year,director,summary,source_url,source_rating) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                        (did, title, year, "测试导演", "用于课堂验收的独立测试数据", "https://movie.douban.com/subject/" + did + "/", rating),
                    )
                    ids.append(cur.fetchone()[0])
                self.movie1, self.movie2, self.movie3 = ids
                cur.execute("INSERT INTO tags(name) VALUES ('剧情') RETURNING id")
                drama = cur.fetchone()[0]
                cur.execute("INSERT INTO tags(name) VALUES ('喜剧') RETURNING id")
                comedy = cur.fetchone()[0]
                for mid, tid in [(self.movie1, drama), (self.movie1, comedy), (self.movie2, drama)]:
                    cur.execute("INSERT INTO movie_tags(movie_id,tag_id) VALUES (%s,%s)", (mid, tid))
                cur.execute(
                    "INSERT INTO source_reviews(movie_id,author,content,rating,source_url) VALUES (%s,%s,%s,%s,%s)",
                    (self.movie1, "来源示例作者", "原站示例短评，不参与本站均分", 5, "https://movie.douban.com/subject/test-001/comments"),
                )
        self.alice = self.app.test_client()
        self.bob = self.app.test_client()
        self.carol = self.app.test_client()
        self.guest = self.app.test_client()
        self.a = self.register(self.alice, "test_alice", "甲同学")
        self.b = self.register(self.bob, "test_bob", "乙同学")
        self.c = self.register(self.carol, "test_carol", "丙同学")
        self.observations = []

    def register(self, client, username, nickname):
        result = self.call(client, "POST", "/api/register", {"username": username, "password": "DemoPass123!", "nickname": nickname})
        return result

    def call(self, client, method, url, payload=None, expected=200, query=None, headers=None):
        kwargs = {"headers": headers or {}}
        if payload is not None:
            kwargs["json"] = payload
        if query is not None:
            kwargs["query_string"] = query
        response = client.open(url, method=method, **kwargs)
        body = response.get_json(silent=True)
        self.observations.append({"method": method, "url": url, "input": payload if payload is not None else query,
                                  "status_code": response.status_code, "response": body})
        allowed = (200, 201) if expected == 200 else (expected,)
        self.assertIn(response.status_code, allowed, (method, url, body))
        self.assertIsInstance(body, dict, (method, url, response.data[:200]))
        self.assertEqual(body.get("ok"), expected < 400, body)
        if expected >= 400:
            self.assertTrue(body.get("error"), body)
            return body
        return body.get("data")

    def scalar(self, sql, params=()):
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                value = cur.fetchone()[0]
        self.observations.append({"sql": sql, "actual": value})
        return value

    def rejected_sql(self, sql, params, code):
        try:
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, params)
        except psycopg2.Error as exc:
            self.observations.append({"sql": sql, "input": list(params), "sqlstate": exc.pgcode})
            self.assertEqual(exc.pgcode, code, str(exc))
        else:
            self.fail("数据库没有拦截非法写入：" + sql)

    def review(self, client, movie_id, rating=5, content="测试短评"):
        return self.call(client, "POST", f"/api/movies/{movie_id}/reviews", {"rating": rating, "content": content})

    def detail(self, movie_id=None, client=None):
        return self.call(client or self.alice, "GET", f"/api/movies/{movie_id or self.movie1}")

    def collection(self):
        return self.call(self.alice, "POST", "/api/collections", {"name": "课堂片单", "description": "课程演示用片单"})

    @case(1, "示例电影与来源短评可查询", "读取作品列表、详情及标签", "独立测试库中3部电影、2个标签、1条来源短评", "作品3条；详情字段完整；来源评分与短评可见；本站评分人数为0")
    def test_01_seed_query(self):
        movies = self.call(self.guest, "GET", "/api/movies")
        self.assertEqual(len(movies), 3)
        detail = self.detail(client=self.guest)
        self.assertEqual(detail["movie"]["title"], "课堂测试电影甲")
        self.assertEqual(set(detail["movie"]["tags"]), {"剧情", "喜剧"})
        self.assertEqual(float(detail["movie"]["source_rating"]), 9.8)
        self.assertEqual(detail["movie"]["rating_count"], 0)
        self.assertIsNone(detail["movie"]["avg_rating"])
        self.assertEqual(len(detail["source_reviews"]), 1)
        self.assertEqual(set(self.call(self.guest, "GET", "/api/tags")), {"剧情", "喜剧"})

    @case(2, "注册、密码散列及登录状态", "注册新账号，读取当前身份并检查数据库", "用户名test_new、密码DemoPass123!、昵称新同学", "注册成功且自动登录；返回不含密码；数据库散列能校验原密码")
    def test_02_registration_and_hash(self):
        user = self.register(self.guest, "test_new", "新同学")
        self.assertEqual(user["username"], "test_new")
        self.assertNotIn("password_hash", user)
        self.assertNotIn("password", user)
        self.assertEqual(self.call(self.guest, "GET", "/api/me")["id"], user["id"])
        hashed = self.scalar("SELECT password_hash FROM users WHERE id=%s", (user["id"],))
        self.assertNotEqual(hashed, "DemoPass123!")
        self.assertTrue(check_password_hash(hashed, "DemoPass123!"))

    @case(3, "重复用户名拦截", "再次注册已有用户名", "test_alice", "HTTP409，数据库仍只有一个同名用户")
    def test_03_duplicate_username(self):
        self.call(self.guest, "POST", "/api/register", {"username": "test_alice", "password": "DemoPass123!", "nickname": "重名"}, expected=409)
        self.assertEqual(self.scalar("SELECT count(*) FROM users WHERE username='test_alice'"), 1)

    @case(4, "登录与退出登录", "先用错误密码登录，再正确登录，最后退出", "test_alice，错误密码及DemoPass123!", "错误密码401；正确登录成功；退出后me为空且写操作401")
    def test_04_login_logout(self):
        self.call(self.guest, "POST", "/api/login", {"username": "test_alice", "password": "wrong"}, expected=401)
        self.call(self.guest, "POST", "/api/login", {"username": "test_alice", "password": "DemoPass123!"})
        self.assertEqual(self.call(self.guest, "GET", "/api/me")["id"], self.a["id"])
        self.call(self.guest, "POST", "/api/logout")
        self.assertIsNone(self.call(self.guest, "GET", "/api/me"))
        self.call(self.guest, "PUT", f"/api/movies/{self.movie1}/status", {"status": "想看"}, expected=401)

    @case(5, "访客浏览与登录限制", "访客浏览电影，再尝试发表短评、建片单和读取动态", "无登录Cookie", "浏览200；需登录操作401")
    def test_05_guest_permissions(self):
        self.call(self.guest, "GET", "/api/movies")
        self.assertIsNone(self.call(self.guest, "GET", "/api/me"))
        self.call(self.guest, "POST", f"/api/movies/{self.movie1}/reviews", {"rating": 5, "content": "未登录"}, expected=401)
        self.call(self.guest, "POST", "/api/collections", {"name": "未登录片单", "description": ""}, expected=401)
        self.call(self.guest, "GET", "/api/feed", expected=401)

    @case(6, "名称搜索与标签筛选", "分别搜索标题、标签和组合条件", "q=电影乙；tag=喜剧；q=电影且tag=剧情", "分别命中乙1部、甲1部、甲乙2部；不存在关键词返回空列表")
    def test_06_search_and_tags(self):
        found = self.call(self.guest, "GET", "/api/movies", query={"q": "电影乙"})
        self.assertEqual([x["id"] for x in found], [self.movie2])
        found = self.call(self.guest, "GET", "/api/movies", query={"tag": "喜剧"})
        self.assertEqual([x["id"] for x in found], [self.movie1])
        self.assertEqual(len(self.call(self.guest, "GET", "/api/movies", query={"q": "电影", "tag": "剧情"})), 2)
        self.assertEqual(self.call(self.guest, "GET", "/api/movies", query={"q": "完全不存在的关键词"}), [])

    @case(7, "状态标记与评分相互独立", "依次设为想看、在看、看过，再移除状态", "3个合法状态", "状态每次正确读取；没有生成评分记录；移除后状态为空")
    def test_07_status_independent(self):
        for status in ["想看", "在看", "看过"]:
            self.call(self.alice, "PUT", f"/api/movies/{self.movie1}/status", {"status": status})
            detail = self.detail()
            self.assertEqual(detail["own_status"], status)
            self.assertEqual(detail["movie"]["rating_count"], 0)
        self.call(self.alice, "DELETE", f"/api/movies/{self.movie1}/status")
        self.assertIsNone(self.detail()["own_status"])
        self.assertEqual(self.scalar("SELECT count(*) FROM reviews"), 0)

    @case(8, "评分短评发表、修改、删除", "发表5星短评，修改为4星，再删除", "rating=5→4，content=初评→修改后", "作者与内容正确；均分5→4→空；评分人数1→1→0")
    def test_08_review_crud(self):
        review = self.review(self.alice, self.movie1, 5, "初评")
        self.assertEqual(review["user_id"], self.a["id"])
        self.assertEqual(self.detail()["own_review"]["content"], "初评")
        self.call(self.alice, "PUT", f"/api/reviews/{review['id']}", {"rating": 4, "content": "修改后"})
        self.assertEqual(self.detail()["own_review"]["content"], "修改后")
        self.assertEqual(float(self.detail()["movie"]["avg_rating"]), 4)
        self.call(self.alice, "DELETE", f"/api/reviews/{review['id']}")
        self.assertEqual(self.detail()["movie"]["rating_count"], 0)
        self.assertIsNone(self.detail()["own_review"])

    @case(9, "同用户同作品禁止重复评分", "同一账号连续两次创建评分", "同一电影先5星后1星", "第二次409；保留原5星且总人数1")
    def test_09_duplicate_review(self):
        self.review(self.alice, self.movie1, 5)
        self.call(self.alice, "POST", f"/api/movies/{self.movie1}/reviews", {"rating": 1, "content": "重复"}, expected=409)
        detail = self.detail()
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(float(detail["movie"]["avg_rating"]), 5)

    @case(10, "API拦截非法评分与空短评", "提交越界星级、非整数、布尔值及空内容", "rating=0、6、1.5、true；rating=null且content为空白", "全部400；数据库没有新增评分")
    def test_10_invalid_review_api(self):
        for value in [0, 6, 1.5, True]:
            self.call(self.alice, "POST", f"/api/movies/{self.movie1}/reviews", {"rating": value, "content": "非法星级"}, expected=400)
        self.call(self.alice, "POST", f"/api/movies/{self.movie1}/reviews", {"rating": None, "content": "   "}, expected=400)
        self.assertEqual(self.scalar("SELECT count(*) FROM reviews"), 0)

    @case(11, "仅短评不计入评分人数", "发表无评分短评，再由其他用户评分", "甲rating=null，乙rating=4", "短评数2；评分人数1；均分4；各星级人数合计1")
    def test_11_comment_without_rating(self):
        self.review(self.alice, self.movie1, None, "只写短评，不评分")
        detail = self.detail()
        self.assertEqual(detail["movie"]["rating_count"], 0)
        self.assertIsNone(detail["movie"]["avg_rating"])
        self.review(self.bob, self.movie1, 4)
        detail = self.detail()
        self.assertEqual(len(detail["reviews"]), 2)
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(float(detail["movie"]["avg_rating"]), 4)
        self.assertEqual(sum(detail["star_counts"].values()), 1)

    @case(12, "新增修改删除后的均分和星级分布", "甲打5星乙打3星，乙改1星，再删除乙评分", "5+3；5+1；仅5", "均分4→3→5，人数2→2→1，星级分布同步正确")
    def test_12_rating_statistics(self):
        self.review(self.alice, self.movie1, 5)
        review_b = self.review(self.bob, self.movie1, 3)
        detail = self.detail()
        self.assertEqual(float(detail["movie"]["avg_rating"]), 4)
        self.assertEqual(detail["movie"]["rating_count"], 2)
        self.assertEqual(detail["star_counts"], {"1": 0, "2": 0, "3": 1, "4": 0, "5": 1})
        self.call(self.bob, "PUT", f"/api/reviews/{review_b['id']}", {"rating": 1, "content": "改为1星"})
        detail = self.detail()
        self.assertEqual(float(detail["movie"]["avg_rating"]), 3)
        self.assertEqual(detail["movie"]["rating_count"], 2)
        self.assertEqual(detail["star_counts"], {"1": 1, "2": 0, "3": 0, "4": 0, "5": 1})
        self.call(self.bob, "DELETE", f"/api/reviews/{review_b['id']}")
        detail = self.detail()
        self.assertEqual(float(detail["movie"]["avg_rating"]), 5)
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(detail["star_counts"], {"1": 0, "2": 0, "3": 0, "4": 0, "5": 1})

    @case(13, "高分榜按本站评分排序", "分别为两部电影打3星和5星，读取高分榜", "甲电影3星、乙电影5星、另一部无本站评分", "乙排在甲前；原站高分不影响本站排序；标签关联不重复计算")
    def test_13_ranking(self):
        self.review(self.alice, self.movie1, 3)
        self.review(self.alice, self.movie2, 5)
        movies = self.call(self.guest, "GET", "/api/movies", query={"sort": "rating"})
        rated = [item for item in movies if item["rating_count"]]
        self.assertEqual([item["id"] for item in rated], [self.movie2, self.movie1])
        self.assertEqual([item["rating_count"] for item in rated], [1, 1])

    @case(14, "SQL直接写入非法星级被约束拦截", "绕过API直接插入rating为0和6的记录", "rating=0、6", "两次SQLSTATE23514；没有写入非法记录")
    def test_14_sql_rating_range(self):
        for value in [0, 6]:
            self.rejected_sql("INSERT INTO reviews(user_id,movie_id,rating,content) VALUES (%s,%s,%s,%s)", (self.a["id"], self.movie1, value, "直接SQL"), "23514")
        self.assertEqual(self.scalar("SELECT count(*) FROM reviews"), 0)

    @case(15, "SQL唯一约束与外键", "直接插入重复评分和不存在用户的评分", "同一user_id/movie_id；user_id=999999", "分别SQLSTATE23505和23503；现有记录不变")
    def test_15_sql_unique_and_foreign_key(self):
        self.review(self.alice, self.movie1)
        self.rejected_sql("INSERT INTO reviews(user_id,movie_id,rating,content) VALUES (%s,%s,%s,%s)", (self.a["id"], self.movie1, 2, "重复SQL"), "23505")
        self.rejected_sql("INSERT INTO reviews(user_id,movie_id,rating,content) VALUES (%s,%s,%s,%s)", (999999, self.movie1, 2, "外键SQL"), "23503")
        self.assertEqual(self.scalar("SELECT count(*) FROM reviews"), 1)

    @case(16, "点赞、重复点赞与本人点赞限制", "乙点赞甲短评，重复点赞，再尝试本人点赞", "同一短评两次点赞；作者给自己点赞", "首赞成功；重复409；本人点赞400；总数为1")
    def test_16_like_constraints(self):
        review = self.review(self.alice, self.movie1)
        url = f"/api/reviews/{review['id']}/like"
        self.call(self.bob, "POST", url)
        self.call(self.bob, "POST", url, expected=409)
        self.call(self.alice, "POST", url, expected=400)
        item = self.detail(client=self.bob)["reviews"][0]
        self.assertEqual(item["like_count"], 1)
        self.assertTrue(item["liked"])

    @case(17, "取消点赞后总数正确", "乙点赞后取消", "POST后DELETE同一like路径", "点赞数1→0；当前用户liked=false")
    def test_17_unlike(self):
        review = self.review(self.alice, self.movie1)
        url = f"/api/reviews/{review['id']}/like"
        self.call(self.bob, "POST", url)
        self.call(self.bob, "DELETE", url)
        item = self.detail(client=self.bob)["reviews"][0]
        self.assertEqual(item["like_count"], 0)
        self.assertFalse(item["liked"])

    @case(18, "删除短评级联清理点赞", "乙点赞甲短评后，由甲删除短评", "1条短评、1次点赞", "短评及其点赞均被删除，其他数据可正常查询")
    def test_18_delete_review_cascade(self):
        review = self.review(self.alice, self.movie1)
        self.call(self.bob, "POST", f"/api/reviews/{review['id']}/like")
        self.call(self.alice, "DELETE", f"/api/reviews/{review['id']}")
        self.assertEqual(self.scalar("SELECT count(*) FROM review_likes WHERE review_id=%s", (review["id"],)), 0)
        self.assertEqual(self.detail()["reviews"], [])

    @case(19, "关注与粉丝列表", "甲关注乙，读取用户列表和双方主页", "甲→乙", "甲following包含乙；乙followers包含甲；用户列表关注标记正确")
    def test_19_follow_lists(self):
        self.call(self.alice, "POST", f"/api/users/{self.b['id']}/follow")
        profile_a = self.call(self.alice, "GET", f"/api/users/{self.a['id']}")
        profile_b = self.call(self.alice, "GET", f"/api/users/{self.b['id']}")
        self.assertEqual([x["id"] for x in profile_a["following"]], [self.b["id"]])
        self.assertEqual([x["id"] for x in profile_b["followers"]], [self.a["id"]])
        users = self.call(self.alice, "GET", "/api/users")
        bob = next(u for u in users if u["id"] == self.b["id"])
        self.assertTrue(bob["is_following"])
        self.assertEqual(bob["follower_count"], 1)

    @case(20, "重复关注和自关注拦截", "甲关注乙两次，再关注自己", "甲→乙两次，甲→甲", "重复409；自关注400；数据库仅一条关系")
    def test_20_duplicate_and_self_follow(self):
        self.call(self.alice, "POST", f"/api/users/{self.b['id']}/follow")
        self.call(self.alice, "POST", f"/api/users/{self.b['id']}/follow", expected=409)
        self.call(self.alice, "POST", f"/api/users/{self.a['id']}/follow", expected=400)
        self.assertEqual(self.scalar("SELECT count(*) FROM follows"), 1)

    @case(21, "取消关注", "甲关注乙后取消，再读取双方列表", "POST后DELETE同一follow路径", "关注列表和粉丝列表恢复为空")
    def test_21_unfollow(self):
        url = f"/api/users/{self.b['id']}/follow"
        self.call(self.alice, "POST", url)
        self.call(self.alice, "DELETE", url)
        self.assertEqual(self.call(self.alice, "GET", f"/api/users/{self.a['id']}")["following"], [])
        self.assertEqual(self.call(self.bob, "GET", f"/api/users/{self.b['id']}")["followers"], [])

    @case(22, "关注用户近期动态", "甲关注乙，乙与丙分别发短评，读取甲的动态", "乙有两条记录、丙有一条；甲只关注乙", "动态只含乙的两条记录，并按发表时间倒序")
    def test_22_feed(self):
        self.call(self.alice, "POST", f"/api/users/{self.b['id']}/follow")
        self.review(self.bob, self.movie1, 4, "乙的第一条")
        last = self.review(self.bob, self.movie2, 5, "乙的第二条")
        self.review(self.carol, self.movie1, 1, "不应出现在甲动态中")
        feed = self.call(self.alice, "GET", "/api/feed")
        self.assertEqual(len(feed), 2)
        self.assertTrue(all(item["user_id"] == self.b["id"] for item in feed))
        self.assertEqual(feed[0]["id"], last["id"])

    @case(23, "片单创建修改及公开浏览", "甲创建片单并改名，乙和访客查看", "片单名称、简介", "名称简介正确保存；其他用户可查看；列表包含创建者")
    def test_23_collection_crud(self):
        collection = self.collection()
        url = f"/api/collections/{collection['id']}"
        self.call(self.alice, "PATCH", url, {"name": "修改后的课堂片单", "description": "修改简介"})
        detail = self.call(self.bob, "GET", url)
        self.assertEqual(detail["collection"]["name"], "修改后的课堂片单")
        self.assertEqual(detail["collection"]["description"], "修改简介")
        self.assertEqual(detail["items"], [])
        self.assertEqual(self.call(self.guest, "GET", "/api/collections")[0]["user_id"], self.a["id"])

    @case(24, "片单作品与推荐语增删", "向片单加入两部电影和推荐语，重复加入后移除一部", "movie1、movie2及各自note", "作品数2；推荐语保留；重复409；移除后剩1部")
    def test_24_collection_items(self):
        collection = self.collection()
        url = f"/api/collections/{collection['id']}"
        self.call(self.alice, "POST", url + "/items", {"movie_id": self.movie1, "note": "推荐理由甲"})
        self.call(self.alice, "POST", url + "/items", {"movie_id": self.movie2, "note": "推荐理由乙"})
        self.call(self.alice, "POST", url + "/items", {"movie_id": self.movie1, "note": "重复"}, expected=409)
        detail = self.call(self.bob, "GET", url)
        self.assertEqual(len(detail["items"]), 2)
        self.assertEqual(next(x for x in detail["items"] if x["movie_id"] == self.movie1)["note"], "推荐理由甲")
        self.call(self.alice, "DELETE", url + f"/items/{self.movie1}")
        self.assertEqual([x["movie_id"] for x in self.call(self.alice, "GET", url)["items"]], [self.movie2])

    @case(25, "删除片单级联清理条目", "片单加入电影后删除整个片单", "含一个条目的片单", "片单详情404；关联条目数0")
    def test_25_collection_delete_cascade(self):
        collection = self.collection()
        url = f"/api/collections/{collection['id']}"
        self.call(self.alice, "POST", url + "/items", {"movie_id": self.movie1, "note": "待清理"})
        self.call(self.alice, "DELETE", url)
        self.call(self.guest, "GET", url, expected=404)
        self.assertEqual(self.scalar("SELECT count(*) FROM collection_items WHERE collection_id=%s", (collection["id"],)), 0)

    @case(26, "评分短评所有权与身份伪造防护", "乙修改删除甲短评，再通过JSON伪造甲身份发表", "乙请求带user_id=甲", "修改删除均403；新短评作者仍为实际登录的乙")
    def test_26_review_ownership(self):
        review = self.review(self.alice, self.movie1, 5, "甲的内容")
        self.call(self.bob, "PUT", f"/api/reviews/{review['id']}", {"rating": 1, "content": "越权修改"}, expected=403)
        self.call(self.bob, "DELETE", f"/api/reviews/{review['id']}", expected=403)
        forged = self.call(self.bob, "POST", f"/api/movies/{self.movie2}/reviews", {"rating": 2, "content": "伪造用户字段", "user_id": self.a["id"]})
        self.assertEqual(forged["user_id"], self.b["id"])
        self.assertEqual(self.detail()["own_review"]["content"], "甲的内容")

    @case(27, "片单所有权校验", "乙尝试修改删除甲片单、添加或移除作品", "非所有者修改4种操作", "全部403；甲片单与作品保持不变")
    def test_27_collection_ownership(self):
        collection = self.collection()
        url = f"/api/collections/{collection['id']}"
        self.call(self.alice, "POST", url + "/items", {"movie_id": self.movie1, "note": "原推荐语"})
        self.call(self.bob, "PATCH", url, {"name": "越权", "description": ""}, expected=403)
        self.call(self.bob, "DELETE", url, expected=403)
        self.call(self.bob, "POST", url + "/items", {"movie_id": self.movie2, "note": "越权"}, expected=403)
        self.call(self.bob, "DELETE", url + f"/items/{self.movie1}", expected=403)
        detail = self.call(self.alice, "GET", url)
        self.assertEqual(detail["collection"]["name"], "课堂片单")
        self.assertEqual(len(detail["items"]), 1)

    @case(28, "个人记录查询", "甲标记电影、发表评论并创建片单，读取个人主页", "想看记录、5星短评、课堂片单各1条", "主页三类记录完整，且不包含他人的记录")
    def test_28_personal_records(self):
        self.call(self.alice, "PUT", f"/api/movies/{self.movie1}/status", {"status": "想看"})
        review = self.review(self.alice, self.movie2, 5, "个人记录")
        collection = self.collection()
        self.review(self.bob, self.movie1, 3, "别人的记录")
        profile = self.call(self.alice, "GET", f"/api/users/{self.a['id']}")
        self.assertEqual(len(profile["statuses"]), 1)
        self.assertEqual(profile["statuses"][0]["status"], "想看")
        self.assertEqual([x["id"] for x in profile["reviews"]], [review["id"]])
        self.assertEqual([x["id"] for x in profile["collections"]], [collection["id"]])

    @case(29, "跨站写请求拦截", "携带外部Origin尝试修改状态，再正常提交", "Origin=https://evil.example", "外部Origin403；无Origin的本地测试请求成功且数据仅修改一次")
    def test_29_cross_origin(self):
        self.call(self.alice, "PUT", f"/api/movies/{self.movie1}/status", {"status": "看过"}, expected=403, headers={"Origin": "https://evil.example"})
        self.assertIsNone(self.detail()["own_status"])
        self.call(self.alice, "PUT", f"/api/movies/{self.movie1}/status", {"status": "看过"})
        self.assertEqual(self.detail()["own_status"], "看过")

    @case(30, "缺失资源与非法状态", "查询不存在电影用户片单；提交未知状态", "id=999999；status=不存在的状态", "资源404；状态400；数据库未保存未知状态")
    def test_30_not_found_and_invalid_status(self):
        for url in ["/api/movies/999999", "/api/users/999999", "/api/collections/999999"]:
            self.call(self.guest, "GET", url, expected=404)
        self.call(self.alice, "PUT", f"/api/movies/{self.movie1}/status", {"status": "不存在的状态"}, expected=400)
        self.assertEqual(self.scalar("SELECT count(*) FROM user_movie_status"), 0)

    @case(31, "建表脚本可重复执行", "保存一条评分后，再执行schema.sql并查询", "重复执行相同建表脚本", "执行成功；用户电影及原评分保留，统计仍为5星1人")
    def test_31_schema_idempotency(self):
        self.review(self.alice, self.movie1, 5)
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA.read_text(encoding="utf-8"))
        detail = self.detail()
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(float(detail["movie"]["avg_rating"]), 5)
        self.assertEqual(self.scalar("SELECT count(*) FROM users"), 3)

    @case(32, "SQL直接验证社区互动约束", "先完成点赞、关注、片单加片，再绕过API重复插入及自关注", "重复点赞、重复关注、自关注、重复片单条目", "重复写入SQLSTATE23505；自关注23514；原关系各保留一条")
    def test_32_sql_community_constraints(self):
        review = self.review(self.alice, self.movie1)
        self.call(self.bob, "POST", f"/api/reviews/{review['id']}/like")
        self.call(self.alice, "POST", f"/api/users/{self.b['id']}/follow")
        collection = self.collection()
        self.call(self.alice, "POST", f"/api/collections/{collection['id']}/items", {"movie_id": self.movie1, "note": "唯一条目"})
        self.rejected_sql("INSERT INTO review_likes(user_id,review_id) VALUES (%s,%s)", (self.b["id"], review["id"]), "23505")
        self.rejected_sql("INSERT INTO follows(follower_id,followee_id) VALUES (%s,%s)", (self.a["id"], self.b["id"]), "23505")
        self.rejected_sql("INSERT INTO follows(follower_id,followee_id) VALUES (%s,%s)", (self.a["id"], self.a["id"]), "23514")
        self.rejected_sql("INSERT INTO collection_items(collection_id,movie_id,note) VALUES (%s,%s,%s)", (collection["id"], self.movie1, "重复"), "23505")
        for table in ["review_likes", "follows", "collection_items"]:
            self.assertEqual(self.scalar("SELECT count(*) FROM " + table), 1)

    @case(33, "清洗数据重复导入且保留本站评分", "对已有作品连续两次运行导入函数，再检查作品、标签、来源短评和本站评分", "1部与测试库douban_id相同的清洗JSON记录", "导入两次均成功；作品不重复；标签关联与来源短评各一份；本站5星评分保留")
    def test_33_import_idempotency(self):
        from scripts.import_data import import_data
        self.review(self.alice, self.movie1, 5, "导入后仍须保留")
        fetched = "2026-12-11T22:00:00+08:00"
        records = [{
            "douban_id": "test-001", "title": "课堂测试电影甲", "year": 2001,
            "director": "测试导演", "summary": "重新导入的简介", "source_rating": 9.8,
            "source_url": "https://movie.douban.com/subject/test-001/", "fetched_at": fetched,
            "tags": ["剧情", "喜剧"], "source_reviews": [{
                "author": "来源示例作者", "content": "重新导入的来源短评", "rating": 5,
                "source_url": "https://movie.douban.com/subject/test-001/comments", "fetched_at": fetched,
            }],
        }]
        with tempfile.TemporaryDirectory(prefix="douban_import_test_") as temp_dir:
            filename = Path(temp_dir) / "fixture.json"
            filename.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(import_data(DATABASE_URL, filename), 1)
            self.assertEqual(import_data(DATABASE_URL, filename), 1)
        self.observations.append({"step": "清洗JSON连续导入两次", "actual": "每次返回1部作品"})
        self.assertEqual(self.scalar("SELECT count(*) FROM movies"), 3)
        self.assertEqual(self.scalar("SELECT count(*) FROM movie_tags WHERE movie_id=%s", (self.movie1,)), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM source_reviews WHERE movie_id=%s", (self.movie1,)), 1)
        detail = self.detail()
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(float(detail["movie"]["avg_rating"]), 5)
        self.assertEqual(detail["own_review"]["content"], "导入后仍须保留")

    @case(34, "纯评分记录不提供短评点赞", "甲仅打5星不写短评，乙尝试点赞", "rating=5，content为空字符串", "评分成功并计入统计；点赞400；点赞记录数0")
    def test_34_rating_without_comment_like(self):
        review = self.review(self.alice, self.movie1, 5, "")
        self.call(self.bob, "POST", f"/api/reviews/{review['id']}/like", expected=400)
        detail = self.detail(client=self.bob)
        self.assertEqual(detail["movie"]["rating_count"], 1)
        self.assertEqual(float(detail["movie"]["avg_rating"]), 5)
        self.assertEqual(detail["reviews"][0]["like_count"], 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM review_likes"), 0)


def summarize_actual(observations, status):
    """从已经执行的响应生成简短实测摘要，不以预期值代替实际值。"""
    if status != "PASS":
        return "未满足预期，见异常及执行明细"
    parts = []
    codes = Counter(item["status_code"] for item in observations if "status_code" in item)
    if codes:
        parts.append("HTTP状态：" + "、".join(f"{code}×{count}" for code, count in sorted(codes.items())))
    stats, states, query_values = [], [], []
    for item in observations:
        payload = (item.get("response") or {}).get("data")
        if isinstance(payload, dict) and isinstance(payload.get("movie"), dict):
            movie = payload["movie"]
            state = (movie.get("avg_rating"), movie.get("rating_count"))
            if not stats or stats[-1] != state:
                stats.append(state)
        if "sqlstate" in item:
            states.append(item["sqlstate"])
        if "sql" in item and "actual" in item:
            value = item["actual"]
            if "password_hash" in item["sql"]:
                value = "已生成密码散列并通过原密码校验"
            query_values.append(str(value))
    if stats:
        parts.append("本站统计实测(均分/人数)：" + " → ".join(f"{average if average is not None else '无'}/{count}" for average, count in stats))
    if states:
        parts.append("SQLSTATE：" + "、".join(states))
    if query_values:
        parts.append("SQL查询值：" + "、".join(query_values))
    return "；".join(parts) + "；全部断言通过。"


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []

    def record(self, test, status, error=None):
        method = getattr(test, getattr(test, "_testMethodName", ""), None)
        info = getattr(method, "case_info", {"id": "SETUP", "name": str(test), "steps": "初始化", "input": "独立PostgreSQL测试库", "expected": "成功初始化"}).copy()
        observations = getattr(test, "observations", [])
        info.update({"status": status, "actual": summarize_actual(observations, status), "details": observations})
        if error:
            info["exception"] = "".join(traceback.format_exception(*error))
        self.records.append(info)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.record(test, "PASS")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.record(test, "FAIL", err)

    def addError(self, test, err):
        super().addError(test, err)
        self.record(test, "ERROR", err)


def main():
    global DATABASE_URL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True, help="名称以test_开头或以_test结尾的本机PostgreSQL库")
    parser.add_argument("--output", type=Path, default=ROOT.parent / "docs" / "test-results.json")
    args = parser.parse_args()
    DATABASE_URL = args.database_url
    safety_check(DATABASE_URL)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SystemTests)
    runner = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult)
    started = datetime.now(timezone(timedelta(hours=8)))
    result = runner.run(suite)
    finished = datetime.now(timezone(timedelta(hours=8)))
    report = {
        "started_at": started.isoformat(timespec="seconds"), "finished_at": finished.isoformat(timespec="seconds"),
        "database": unquote(urlparse(DATABASE_URL).path.lstrip("/")),
        "engine": "PostgreSQL，Flask test_client执行真实SQL，未使用SQLite或模拟数据库",
        "summary": {"total": result.testsRun, "passed": sum(x["status"] == "PASS" for x in result.records),
                    "failed": len(result.failures), "errors": len(result.errors), "successful": result.wasSuccessful()},
        "cases": result.records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("测试记录已保存：", args.output)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
