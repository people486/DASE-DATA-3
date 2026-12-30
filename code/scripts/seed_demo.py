"""Clearly labelled local demonstration accounts/content, not scraped identities."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'vendor')]
from db import connect
from werkzeug.security import generate_password_hash

def seed(database_url=None):
    with connect(database_url) as conn:
        with conn.cursor() as cur:
            users=[]
            for username,nickname in [('student_a','小林（演示账号）'),('student_b','小周（演示账号）')]:
                cur.execute('INSERT INTO users(username,password_hash,nickname) VALUES(%s,%s,%s) ON CONFLICT(username) DO NOTHING',
                    (username,generate_password_hash('Demo12345',method='pbkdf2:sha256:600000'),nickname))
                cur.execute('SELECT id FROM users WHERE username=%s',(username,)); users.append(cur.fetchone()['id'])
            cur.execute('SELECT id FROM movies ORDER BY id LIMIT 3'); movies=[r['id'] for r in cur.fetchall()]
            if len(movies)<3: raise ValueError('请先导入至少3部电影')
            a,b=users
            for uid,mid,rate,text in [(a,movies[0],5,'演示短评：对自由与希望的表达令人印象深刻。'),(b,movies[0],4,'演示短评：故事完整，适合在课堂展示评分统计。'),(a,movies[1],5,'演示短评：人物命运和时代背景值得思考。'),(b,movies[2],4,'演示短评：情感与场景结合得很好。')]:
                cur.execute('INSERT INTO reviews(user_id,movie_id,rating,content) VALUES(%s,%s,%s,%s) ON CONFLICT(user_id,movie_id) DO NOTHING',(uid,mid,rate,text))
            for uid,mid,status in [(a,movies[0],'看过'),(a,movies[2],'想看'),(b,movies[0],'看过')]:
                cur.execute('INSERT INTO user_movie_status(user_id,movie_id,status) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(uid,mid,status))
            cur.execute('SELECT id FROM collections WHERE user_id=%s AND name=%s',(a,'课堂演示片单'))
            row=cur.fetchone()
            if not row:
                cur.execute('INSERT INTO collections(user_id,name,description) VALUES(%s,%s,%s) RETURNING id',(a,'课堂演示片单','用于演示多对多关联、推荐语和片单管理。'))
                cid=cur.fetchone()['id']
                for mid in movies[:2]:
                    cur.execute('INSERT INTO collection_items(collection_id,movie_id,note) VALUES(%s,%s,%s)',(cid,mid,'演示推荐语：值得细看的一部作品。'))
            cur.execute('INSERT INTO follows(follower_id,followee_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(b,a))
            cur.execute('INSERT INTO review_likes(user_id,review_id) SELECT %s,id FROM reviews WHERE user_id=%s AND movie_id=%s ON CONFLICT DO NOTHING',(b,a,movies[0]))
    print('演示账号 student_a / student_b，密码均为 Demo12345。演示内容已明确标注。')

if __name__=='__main__': seed()
