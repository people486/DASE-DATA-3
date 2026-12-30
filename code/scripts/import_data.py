"""Idempotent import of cleaned data; preserve local user reviews on re-import."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'vendor'))
sys.path.insert(0,str(ROOT))
from db import connect

def import_data(database_url=None, filename=None):
    records=json.loads(Path(filename or ROOT/'data'/'movies.json').read_text('utf-8'))
    with connect(database_url) as connection:
        with connection.cursor() as cur:
            for m in records:
                cur.execute('''INSERT INTO movies(douban_id,title,year,director,summary,source_url,source_rating,fetched_at)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(douban_id) DO UPDATE SET
                  title=EXCLUDED.title,year=EXCLUDED.year,director=EXCLUDED.director,summary=EXCLUDED.summary,
                  source_url=EXCLUDED.source_url,source_rating=EXCLUDED.source_rating,fetched_at=EXCLUDED.fetched_at RETURNING id''',
                  tuple(m[k] for k in ['douban_id','title','year','director','summary','source_url','source_rating','fetched_at']))
                mid=cur.fetchone()['id']
                cur.execute('DELETE FROM movie_tags WHERE movie_id=%s',(mid,))
                for tag in m['tags']:
                    cur.execute('INSERT INTO tags(name) VALUES(%s) ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name RETURNING id',(tag,))
                    tid=cur.fetchone()['id']
                    cur.execute('INSERT INTO movie_tags(movie_id,tag_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(mid,tid))
                cur.execute('DELETE FROM source_reviews WHERE movie_id=%s',(mid,))
                for r in m['source_reviews']:
                    cur.execute('INSERT INTO source_reviews(movie_id,author,content,rating,source_url,fetched_at) VALUES(%s,%s,%s,%s,%s,%s)',
                      (mid,r['author'],r['content'],r['rating'],r['source_url'],r['fetched_at']))
    print('导入',len(records),'部电影；重复导入不重复创建作品，不修改本站用户评分。')
    return len(records)

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--database-url'); parser.add_argument('--file')
    args=parser.parse_args(); import_data(args.database_url,args.file)
