"""Low-frequency collection of public Douban movie metadata; no login required."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data' / 'raw'

def get(url, path, referer=None):
    headers = {'User-Agent':'Mozilla/5.0 (classroom data collection)'}
    if referer:
        headers['Referer'] = referer
    # Windows curl uses OS TLS; urllib is the cross-platform fallback.
    if shutil.which('curl.exe'):
        cmd = ['curl.exe','-fLsS','--max-time','25','-A',headers['User-Agent']]
        if referer:
            cmd += ['-H','Referer: '+referer]
        subprocess.run(cmd+[url,'-o',str(path)],check=True)
    else:
        with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=25) as response:
            path.write_bytes(response.read())
    return path.read_bytes()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--limit',type=int,default=20)
    parser.add_argument('--delay',type=float,default=1.2)
    args=parser.parse_args()
    if not 1<=args.limit<=25 or args.delay<1:
        parser.error('本课程样本限制 1–25 条，请求间隔至少 1 秒')
    RAW.mkdir(parents=True,exist_ok=True)
    top='https://movie.douban.com/top250'
    page=RAW/'top250.html'
    get(top,page)
    ids=list(dict.fromkeys(re.findall(r'https://movie.douban.com/subject/(\d+)/',page.read_text('utf-8'))))[:args.limit]
    manifest={'collected_at':dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
              'method':'豆瓣公开移动网页 JSON 接口，低频采集；不登录、不采集账号信息',
              'index_url':top,'records':[],'errors':[]}
    for movie_id in ids:
        ref=f'https://m.douban.com/movie/subject/{movie_id}/'
        item={'douban_id':movie_id,'requests':[]}
        try:
            for suffix,name in [('',f'{movie_id}.json'),('/interests?count=2&start=0&order_by=hot',f'{movie_id}_comments.json')]:
                time.sleep(args.delay)
                url=f'https://m.douban.com/rexxar/api/v2/movie/{movie_id}{suffix}'
                path=RAW/name
                get(url,path,ref)
                data=json.loads(path.read_text('utf-8'))
                if suffix:
                    assert 'interests' in data,'未返回短评字段'
                else:
                    assert data.get('title') and data.get('intro'),'未返回作品字段'
                item['requests'].append({'url':url,'file':name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
            manifest['records'].append(item)
            print(movie_id,'OK',flush=True)
        except Exception as exc:
            manifest['errors'].append({'douban_id':movie_id,'error':str(exc)})
            print(movie_id,'FAILED',str(exc),flush=True)
        (RAW/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('成功',len(manifest['records']),'失败',len(manifest['errors']))
    if not manifest['records']:
        raise SystemExit('采集未成功，不生成虚构数据')

if __name__=='__main__':
    main()
