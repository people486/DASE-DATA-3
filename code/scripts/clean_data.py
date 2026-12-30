"""Normalize captured public JSON into a small, attributed PostgreSQL import file."""
import datetime as dt
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]

def clean():
    raw=ROOT/'data'/'raw'
    manifest=json.loads((raw/'manifest.json').read_text('utf-8'))
    result=[]
    for record in manifest['records']:
        mid=record['douban_id']
        data=json.loads((raw/f'{mid}.json').read_text('utf-8'))
        comments=json.loads((raw/f'{mid}_comments.json').read_text('utf-8'))
        year=int(re.search(r'\d{4}',str(data['year'])).group())
        movie={'douban_id':mid,'title':data['title'].strip(),'year':year,
               'director':' / '.join(x['name'].strip() for x in data.get('directors',[])),
               'summary':re.sub(r'\s+',' ',data['intro']).strip()[:220],
               'tags':list(dict.fromkeys(x.strip() for x in data.get('genres',[]) if x.strip())),
               'source_rating':data.get('rating',{}).get('value'),
               'source_url':f'https://movie.douban.com/subject/{mid}/',
               'fetched_at':manifest['collected_at'],'source_reviews':[]}
        for item in comments.get('interests',[])[:2]:
            content=re.sub(r'\s+',' ',item.get('comment','')).strip()[:100]
            if content:
                movie['source_reviews'].append({'author':item.get('user',{}).get('name','豆瓣用户'),
                  'content':content,'rating':(item.get('rating') or {}).get('value'),
                  'source_url':item.get('sharing_url',movie['source_url']+'comments'),
                  'fetched_at':manifest['collected_at']})
        assert movie['title'] and movie['director'] and movie['tags'] and movie['summary']
        assert 1800<=year<=2100 and movie['source_rating'] is not None
        result.append(movie)
    assert len({m['douban_id'] for m in result})==len(result)
    output=ROOT/'data'/'movies.json'
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('清洗作品',len(result),'来源短评',sum(len(m['source_reviews']) for m in result))
    return result

if __name__=='__main__':
    clean()
