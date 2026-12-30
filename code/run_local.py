"""Windows classroom launcher: isolated PostgreSQL, offline data and Flask server."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import webbrowser

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'vendor'),str(ROOT),str(ROOT/'scripts')]
STATE=Path(os.environ.get('DOUBAN_STATE_DIR',str(ROOT/'.runtime'))).resolve()
DATA=STATE/'pgdata'; STOP=STATE/'stop.request'
PGPORT=int(os.environ.get('PGPORT','55439'))
APPPORT=int(os.environ.get('APP_PORT','8765'))
URL=f'postgresql://douban_app@127.0.0.1:{PGPORT}/new_douban'
HIDE={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}

def pg_bin():
    candidates=[os.environ.get('PG_BIN',''),str(ROOT.parent/'runtime'/'pgsql'/'bin'),r'C:\Program Files\PostgreSQL\14\bin']
    executable='pg_ctl.exe' if os.name=='nt' else 'pg_ctl'
    for candidate in candidates:
        if candidate and (Path(candidate)/executable).is_file():
            location=Path(candidate).resolve()
            # PostgreSQL 14 initdb on Windows cannot reliably use a non-ASCII
            # installation path with UTF8. Cache only the binaries in TEMP;
            # business data remains in this assignment's .runtime/pgdata.
            if os.name=='nt' and not str(location).isascii():
                key=hashlib.sha256(str(location).encode('utf-8')).hexdigest()[:12]
                cache=Path(tempfile.gettempdir())/('new_douban_pg14_'+key)
                if not str(cache).isascii():
                    raise RuntimeError('PostgreSQL 14 需要英文运行环境路径，请把整个提交文件夹放到 C:\\NewDouban 后再启动。')
                if not (cache/'.complete').exists():
                    print('首次准备 PostgreSQL 临时运行环境，请稍候。',flush=True)
                    shutil.copytree(location.parent,cache,dirs_exist_ok=True)
                    (cache/'.complete').write_text('PostgreSQL 14 local classroom runtime',encoding='ascii')
                return cache/'bin'
            return location
    found=shutil.which('pg_ctl')
    if found: return Path(found).parent
    raise RuntimeError('找不到 PostgreSQL。请保留 runtime/pgsql，或设置 PG_BIN。')

def pg(command,*args,check=True):
    name=command+('.exe' if os.name=='nt' else '')
    return subprocess.run([str(pg_bin()/name),*map(str,args)],check=check,**HIDE)

def ensure_cluster():
    STATE.mkdir(exist_ok=True)
    if not (DATA/'PG_VERSION').exists():
        pg('initdb','-D',DATA,'-U','douban_app','-A','trust','--encoding=UTF8','--locale=C')
    status=subprocess.run([str(pg_bin()/('pg_ctl.exe' if os.name=='nt' else 'pg_ctl')),'-D',str(DATA),'status'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**HIDE)
    if status.returncode:
        pg('pg_ctl','-D',DATA,'-l',STATE/'postgres.log','-o',f'-h 127.0.0.1 -p {PGPORT}','-w','start')
    # The cluster is dedicated to this assignment. Database names are fixed.
    import psycopg2
    from psycopg2 import sql
    conn=psycopg2.connect(host='127.0.0.1',port=PGPORT,user='douban_app',dbname='postgres')
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            for name in ['new_douban','new_douban_test']:
                cur.execute('SELECT 1 FROM pg_database WHERE datname=%s',(name,))
                if not cur.fetchone(): cur.execute(sql.SQL('CREATE DATABASE {} ENCODING \'UTF8\'').format(sql.Identifier(name)))
    finally: conn.close()

def setup():
    ensure_cluster()
    from db import connect
    conn=connect(URL)
    try:
        with conn.cursor() as cur: cur.execute((ROOT/'schema.sql').read_text('utf-8'))
        conn.commit()
    finally: conn.close()
    from import_data import import_data
    from seed_demo import seed
    import_data(URL)
    # Do not restore a teacher's deliberately deleted demo review on restart.
    if not (STATE/'demo_seeded').exists():
        seed(URL)
        (STATE/'demo_seeded').write_text('seeded once',encoding='ascii')

def start(no_browser=False):
    setup()
    STOP.unlink(missing_ok=True)
    from app import create_app
    from werkzeug.serving import make_server
    server=make_server('127.0.0.1',APPPORT,create_app(URL),threaded=True)
    server.timeout=.5
    address=f'http://127.0.0.1:{APPPORT}'
    print('\n新豆瓣已启动：'+address+'\n演示账号 student_a / student_b，密码 Demo12345\n关闭窗口后，可双击“停止系统.cmd”关闭数据库。',flush=True)
    if not no_browser: threading.Timer(1,lambda:webbrowser.open(address)).start()
    try:
        while not STOP.exists(): server.handle_request()
    except KeyboardInterrupt: pass
    finally: server.server_close()

def stop():
    STATE.mkdir(exist_ok=True); STOP.write_text('stop',encoding='utf-8')
    time.sleep(1)
    if (DATA/'PG_VERSION').exists(): pg('pg_ctl','-D',DATA,'-m','fast','-w','stop',check=False)
    print('已停止本作业实例，数据保留。')

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('command',choices=['setup','start','stop','test'],nargs='?',default='start'); parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    if args.command=='start': start(args.no_browser)
    elif args.command=='stop': stop()
    elif args.command=='setup': setup()
    else:
        ensure_cluster()
        subprocess.run([sys.executable,str(ROOT/'tests'/'test_system.py'),'--database-url',URL.replace('/new_douban','/new_douban_test')],check=True)

if __name__=='__main__':
    try: main()
    except Exception as exc:
        print('运行失败：'+str(exc),file=sys.stderr)
        raise SystemExit(1)
