"""A small locally runnable PostgreSQL movie community for a course project."""
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from hashlib import sha256
from pathlib import Path
import os
import re
import secrets
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'vendor'))
from flask import Flask, current_app, g, jsonify, request
import psycopg2
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash
from db import connect, DEFAULT_DATABASE_URL

COOKIE_NAME = 'new_douban_session'
SESSION_SECONDS = 7 * 24 * 60 * 60


class APIError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


def json_value(value):
    if isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def success(data=None, status=200):
    return jsonify(ok=True, data=json_value(data)), status


def get_db():
    if 'database' not in g:
        g.database = connect(current_app.config['DATABASE_URL'])
    return g.database


def query(statement, params=(), one=False):
    with get_db().cursor() as cursor:
        cursor.execute(statement, params)
        if cursor.description is None:
            return None
        return cursor.fetchone() if one else cursor.fetchall()


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError('请求正文必须是 JSON 对象。')
    return data


def text_field(data, name, max_length, required=False, default=''):
    value = data.get(name, default)
    if not isinstance(value, str):
        raise APIError(f'{name} 必须是文本。')
    value = value.strip()
    if required and not value:
        raise APIError(f'{name} 不能为空。')
    if len(value) > max_length:
        raise APIError(f'{name} 不能超过 {max_length} 个字符。')
    return value


def integer(value, label='编号'):
    if type(value) is not int or not 1 <= value <= 9223372036854775807:
        raise APIError(f'{label} 必须是正整数。')
    return value


def current_user():
    if 'user' not in g:
        token = request.cookies.get(COOKIE_NAME, '')
        g.user = None
        if token and len(token) <= 200:
            token_hash = sha256(token.encode('utf-8')).hexdigest()
            g.user = query(
                'SELECT u.id,u.username,u.nickname,u.created_at '
                'FROM sessions s JOIN users u ON u.id=s.user_id '
                'WHERE s.token_hash=%s AND s.expires_at>CURRENT_TIMESTAMP',
                (token_hash,), one=True,
            )
    return g.user


def viewer_id():
    user = current_user()
    return user['id'] if user else 0


def login_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            raise APIError('请先登录。', 401)
        return function(*args, **kwargs)
    return wrapped


def entity(table, entity_id, lock=False):
    # Identifiers are selected internally, never taken from request data.
    if table not in {'movies', 'reviews', 'users', 'collections'}:
        raise ValueError('Unknown entity')
    integer(entity_id)
    row = query(f'SELECT * FROM {table} WHERE id=%s' + (' FOR UPDATE' if lock else ''),
                (entity_id,), one=True)
    if row is None:
        raise APIError('指定的记录不存在。', 404)
    return row


def owned(table, entity_id):
    row = entity(table, entity_id, lock=True)
    if row['user_id'] != viewer_id():
        raise APIError('只能修改或删除自己的内容。', 403)
    return row


MOVIE_SELECT = '''
SELECT m.*,s.avg_rating,s.rating_count,
       ARRAY(SELECT t.name FROM movie_tags mt JOIN tags t ON t.id=mt.tag_id
             WHERE mt.movie_id=m.id ORDER BY t.name) AS tags
FROM movies m JOIN movie_rating_stats s ON s.movie_id=m.id
'''


def movie_data(movie_id):
    integer(movie_id)
    movie = query(MOVIE_SELECT + ' WHERE m.id=%s', (movie_id,), one=True)
    if movie is None:
        raise APIError('电影不存在。', 404)
    return movie


def reviews_data(where='TRUE', params=(), limit=None):
    statement = '''
    SELECT r.*,u.username,u.nickname,m.title AS movie_title,
           (SELECT count(*)::INTEGER FROM review_likes rl WHERE rl.review_id=r.id) AS like_count,
           EXISTS(SELECT 1 FROM review_likes rl WHERE rl.review_id=r.id AND rl.user_id=%s) AS liked
    FROM reviews r JOIN users u ON u.id=r.user_id JOIN movies m ON m.id=r.movie_id
    WHERE ''' + where + ' ORDER BY r.created_at DESC,r.id DESC'
    values = (viewer_id(),) + tuple(params)
    if limit is not None:
        statement += ' LIMIT %s'
        values += (limit,)
    return query(statement, values)


def collection_data(where='TRUE', params=()):
    return query('''
        SELECT c.*,u.username,u.nickname,
               (SELECT count(*)::INTEGER FROM collection_items ci WHERE ci.collection_id=c.id) AS item_count
        FROM collections c JOIN users u ON u.id=c.user_id WHERE ''' + where +
                 ' ORDER BY c.created_at DESC,c.id DESC', params)


def public_user_list(where='TRUE', params=()):
    return query('''
        SELECT u.id,u.username,u.nickname,u.created_at,
               (SELECT count(*)::INTEGER FROM follows f WHERE f.followee_id=u.id) AS follower_count,
               (SELECT count(*)::INTEGER FROM follows f WHERE f.follower_id=u.id) AS following_count,
               EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=%s AND f.followee_id=u.id) AS is_following
        FROM users u WHERE ''' + where + ' ORDER BY u.id', (viewer_id(),) + tuple(params))


def validate_review(data):
    rating = data.get('rating')
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 5):
        raise APIError('评分必须是 1 到 5 的整数，也可以留空。')
    content = text_field(data, 'content', 2000)
    if rating is None and not content:
        raise APIError('评分和短评至少填写一项。')
    return rating, content


def new_session(user):
    # Rotate any existing browser token rather than keep the old login alive.
    previous = request.cookies.get(COOKIE_NAME, '')
    if previous:
        query('DELETE FROM sessions WHERE token_hash=%s',
              (sha256(previous.encode('utf-8')).hexdigest(),))
    query('DELETE FROM sessions WHERE expires_at<=CURRENT_TIMESTAMP')
    token = secrets.token_urlsafe(32)
    query('INSERT INTO sessions(token_hash,user_id,expires_at) '
          "VALUES(%s,%s,CURRENT_TIMESTAMP+INTERVAL '7 days')",
          (sha256(token.encode('utf-8')).hexdigest(), user['id']))
    response = jsonify(ok=True, data=json_value(user))
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_SECONDS,
                        httponly=True, samesite='Lax', secure=False, path='/')
    return response


def create_app(database_url=None):
    app = Flask(__name__, static_folder=str(ROOT / 'static'), static_url_path='/static')
    app.config.update(
        DATABASE_URL=database_url or os.environ.get('DATABASE_URL', DEFAULT_DATABASE_URL),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.json.ensure_ascii = False
    app.json.sort_keys = False

    @app.before_request
    def same_origin_writes():
        if request.path.startswith('/api/') and request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            origin = request.headers.get('Origin')
            if origin:
                parsed = urlsplit(origin)
                # A browser write must have the exact same scheme and host/port.
                if parsed.scheme != request.scheme or parsed.netloc != request.host:
                    raise APIError('拒绝跨来源写入请求。', 403)

    @app.after_request
    def finish_transaction(response):
        database = g.get('database')
        if database is not None:
            if response.status_code < 400:
                database.commit()
            else:
                database.rollback()
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        return response

    @app.teardown_appcontext
    def close_database(error=None):
        database = g.pop('database', None)
        if database is not None:
            database.rollback()
            database.close()

    @app.errorhandler(APIError)
    def api_error(error):
        return jsonify(ok=False, error=error.message), error.status

    @app.errorhandler(psycopg2.IntegrityError)
    def integrity_error(error):
        if error.pgcode == '23505':
            return jsonify(ok=False, error='记录已存在，不能重复提交；已有评分请使用修改。'), 409
        if error.pgcode == '23503':
            return jsonify(ok=False, error='关联记录不存在，无法完成操作。'), 400
        return jsonify(ok=False, error='数据不符合数据库约束，请检查输入。'), 400

    @app.errorhandler(psycopg2.DataError)
    def data_error(error):
        return jsonify(ok=False, error='数据类型、长度或取值范围不合法。'), 400

    @app.errorhandler(psycopg2.OperationalError)
    def database_unavailable(error):
        app.logger.error('PostgreSQL connection unavailable; check DATABASE_URL and local service.')
        return jsonify(ok=False, error='暂时无法连接 PostgreSQL，请检查数据库是否启动及配置。'), 503

    @app.errorhandler(psycopg2.errors.UndefinedTable)
    def database_not_initialized(error):
        app.logger.error('Database schema is missing; initialize with schema.sql before starting the application.')
        return jsonify(ok=False, error='数据库尚未初始化，请先执行建表和示例数据导入步骤。'), 503

    @app.errorhandler(HTTPException)
    def http_error(error):
        messages = {400: '请求格式不正确。', 404: '页面或接口不存在。',
                    405: '请求方法不支持。', 413: '请求内容过大。'}
        return jsonify(ok=False, error=messages.get(error.code, '请求处理失败。')), error.code

    @app.get('/')
    def index():
        return app.send_static_file('index.html')

    @app.get('/api/me')
    def me():
        return success(current_user())

    @app.post('/api/register')
    def register():
        data = body()
        username = text_field(data, 'username', 32, required=True)
        if not re.fullmatch(r'[A-Za-z0-9_\u4e00-\u9fff]{3,32}', username):
            raise APIError('用户名须为 3 到 32 个字母、数字、下划线或汉字。')
        password = data.get('password')
        if not isinstance(password, str) or not 6 <= len(password) <= 128:
            raise APIError('密码长度须为 6 到 128 个字符。')
        nickname = text_field(data, 'nickname', 40, required=True)
        user = query('INSERT INTO users(username,password_hash,nickname) VALUES(%s,%s,%s) '
                     'RETURNING id,username,nickname,created_at',
                     (username, generate_password_hash(password, method='pbkdf2:sha256:260000'), nickname), one=True)
        return new_session(user), 201

    @app.post('/api/login')
    def login():
        data = body()
        username = text_field(data, 'username', 32, required=True)
        password = data.get('password')
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise APIError('用户名或密码不正确。', 401)
        row = query('SELECT * FROM users WHERE username=%s', (username,), one=True)
        if row is None or not check_password_hash(row['password_hash'], password):
            raise APIError('用户名或密码不正确。', 401)
        return new_session({key: row[key] for key in ('id', 'username', 'nickname', 'created_at')})

    @app.post('/api/logout')
    def logout():
        token = request.cookies.get(COOKIE_NAME, '')
        if token:
            query('DELETE FROM sessions WHERE token_hash=%s', (sha256(token.encode('utf-8')).hexdigest(),))
        response = jsonify(ok=True, data=None)
        response.delete_cookie(COOKIE_NAME, path='/', httponly=True, samesite='Lax')
        return response

    @app.get('/api/tags')
    def tags():
        return success([row['name'] for row in query('SELECT name FROM tags ORDER BY name')])

    @app.get('/api/movies')
    def movies():
        q = request.args.get('q', '').strip()
        tag = request.args.get('tag', '').strip()
        sort = request.args.get('sort', '')
        if len(q) > 200 or len(tag) > 50:
            raise APIError('搜索关键词或标签过长。')
        conditions, params = ['TRUE'], []
        if q:
            # Treat SQL LIKE wildcard characters as literal user input.
            escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            conditions.append("m.title ILIKE %s ESCAPE E'\\\\'")
            params.append('%' + escaped + '%')
        if tag:
            conditions.append('EXISTS(SELECT 1 FROM movie_tags mt JOIN tags t ON t.id=mt.tag_id '
                              'WHERE mt.movie_id=m.id AND t.name=%s)')
            params.append(tag)
        if sort not in {'', 'rating'}:
            raise APIError('不支持的排序方式。')
        ordering = 's.avg_rating DESC NULLS LAST,s.rating_count DESC,m.id' if sort == 'rating' else 'm.id'
        return success(query(MOVIE_SELECT + ' WHERE ' + ' AND '.join(conditions) + ' ORDER BY ' + ordering, params))

    @app.get('/api/movies/<int:movie_id>')
    def movie_detail(movie_id):
        movie = movie_data(movie_id)
        stats = query('SELECT * FROM movie_rating_stats WHERE movie_id=%s', (movie_id,), one=True)
        reviews = reviews_data('r.movie_id=%s', (movie_id,))
        uid = viewer_id()
        state = query('SELECT status FROM user_movie_status WHERE movie_id=%s AND user_id=%s',
                      (movie_id, uid), one=True) if uid else None
        return success({
            'movie': movie,
            'star_counts': {str(n): stats[f'star_{n}'] for n in range(1, 6)},
            'reviews': reviews,
            'source_reviews': query('SELECT author,content,rating,source_url FROM source_reviews '
                                    'WHERE movie_id=%s ORDER BY id', (movie_id,)),
            'own_status': state['status'] if state else None,
            'own_review': next((r for r in reviews if r['user_id'] == uid), None),
        })

    @app.post('/api/movies/<int:movie_id>/reviews')
    @login_required
    def add_review(movie_id):
        entity('movies', movie_id)
        rating, content = validate_review(body())
        row = query('INSERT INTO reviews(user_id,movie_id,rating,content) VALUES(%s,%s,%s,%s) RETURNING id',
                    (viewer_id(), movie_id, rating, content), one=True)
        return success(reviews_data('r.id=%s', (row['id'],))[0], 201)

    @app.put('/api/reviews/<int:review_id>')
    @login_required
    def edit_review(review_id):
        owned('reviews', review_id)
        rating, content = validate_review(body())
        query('UPDATE reviews SET rating=%s,content=%s,updated_at=CURRENT_TIMESTAMP WHERE id=%s AND user_id=%s',
              (rating, content, review_id, viewer_id()))
        return success(reviews_data('r.id=%s', (review_id,))[0])

    @app.delete('/api/reviews/<int:review_id>')
    @login_required
    def delete_review(review_id):
        owned('reviews', review_id)
        query('DELETE FROM reviews WHERE id=%s AND user_id=%s', (review_id, viewer_id()))
        return success()

    @app.route('/api/movies/<int:movie_id>/status', methods=['PUT', 'DELETE'])
    @login_required
    def movie_status(movie_id):
        entity('movies', movie_id)
        if request.method == 'DELETE':
            query('DELETE FROM user_movie_status WHERE user_id=%s AND movie_id=%s', (viewer_id(), movie_id))
        else:
            status = body().get('status')
            if status not in ('想看', '在看', '看过'):
                raise APIError('状态必须是想看、在看或看过。')
            query('INSERT INTO user_movie_status(user_id,movie_id,status) VALUES(%s,%s,%s) '
                  'ON CONFLICT(user_id,movie_id) DO UPDATE SET status=EXCLUDED.status,updated_at=CURRENT_TIMESTAMP',
                  (viewer_id(), movie_id, status))
        return success()

    @app.route('/api/reviews/<int:review_id>/like', methods=['POST', 'DELETE'])
    @login_required
    def like_review(review_id):
        review = entity('reviews', review_id)
        if request.method == 'POST':
            if review['user_id'] == viewer_id():
                raise APIError('只能给其他用户的短评点赞。')
            if not review['content'].strip():
                raise APIError('这条记录只有评分，没有可点赞的短评。')
            query('INSERT INTO review_likes(user_id,review_id) VALUES(%s,%s)', (viewer_id(), review_id))
        else:
            query('DELETE FROM review_likes WHERE user_id=%s AND review_id=%s', (viewer_id(), review_id))
        return success()

    @app.get('/api/users')
    def users():
        return success(public_user_list())

    @app.get('/api/users/<int:user_id>')
    def user_detail(user_id):
        integer(user_id)
        people = public_user_list('u.id=%s', (user_id,))
        if not people:
            raise APIError('用户不存在。', 404)
        return success({
            'user': people[0],
            'statuses': query('SELECT s.movie_id,m.title,s.status,s.updated_at FROM user_movie_status s '
                              'JOIN movies m ON m.id=s.movie_id WHERE s.user_id=%s ORDER BY s.updated_at DESC,m.id',
                              (user_id,)),
            'reviews': reviews_data('r.user_id=%s', (user_id,)),
            'collections': collection_data('c.user_id=%s', (user_id,)),
            'followers': public_user_list('EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=u.id AND f.followee_id=%s)', (user_id,)),
            'following': public_user_list('EXISTS(SELECT 1 FROM follows f WHERE f.followee_id=u.id AND f.follower_id=%s)', (user_id,)),
        })

    @app.route('/api/users/<int:user_id>/follow', methods=['POST', 'DELETE'])
    @login_required
    def follow_user(user_id):
        entity('users', user_id)
        if user_id == viewer_id():
            raise APIError('不能关注自己。')
        if request.method == 'POST':
            query('INSERT INTO follows(follower_id,followee_id) VALUES(%s,%s)', (viewer_id(), user_id))
        else:
            query('DELETE FROM follows WHERE follower_id=%s AND followee_id=%s', (viewer_id(), user_id))
        return success()

    @app.get('/api/feed')
    @login_required
    def feed():
        return success(reviews_data('EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=%s AND f.followee_id=r.user_id)',
                                    (viewer_id(),), limit=100))

    @app.route('/api/collections', methods=['GET', 'POST'])
    def collection_list():
        if request.method == 'GET':
            return success(collection_data())
        if current_user() is None:
            raise APIError('请先登录。', 401)
        data = body()
        name = text_field(data, 'name', 100, required=True)
        description = text_field(data, 'description', 2000)
        row = query('INSERT INTO collections(user_id,name,description) VALUES(%s,%s,%s) RETURNING id',
                    (viewer_id(), name, description), one=True)
        return success(collection_data('c.id=%s', (row['id'],))[0], 201)

    @app.route('/api/collections/<int:collection_id>', methods=['GET', 'PATCH', 'DELETE'])
    def collection_detail(collection_id):
        if request.method == 'GET':
            integer(collection_id)
            rows = collection_data('c.id=%s', (collection_id,))
            if not rows:
                raise APIError('片单不存在。', 404)
            items = query('SELECT ci.movie_id,m.title,m.year,ci.note,ci.added_at FROM collection_items ci '
                          'JOIN movies m ON m.id=ci.movie_id WHERE ci.collection_id=%s ORDER BY ci.added_at,ci.movie_id',
                          (collection_id,))
            return success({'collection': rows[0], 'items': items})
        if current_user() is None:
            raise APIError('请先登录。', 401)
        old = owned('collections', collection_id)
        if request.method == 'DELETE':
            query('DELETE FROM collections WHERE id=%s AND user_id=%s', (collection_id, viewer_id()))
            return success()
        data = body()
        name = text_field(data, 'name', 100, required=True, default=old['name'])
        description = text_field(data, 'description', 2000, default=old['description'])
        query('UPDATE collections SET name=%s,description=%s WHERE id=%s AND user_id=%s',
              (name, description, collection_id, viewer_id()))
        return success(collection_data('c.id=%s', (collection_id,))[0])

    @app.post('/api/collections/<int:collection_id>/items')
    @login_required
    def collection_add(collection_id):
        owned('collections', collection_id)
        data = body()
        movie_id = integer(data.get('movie_id'), '电影编号')
        entity('movies', movie_id)
        note = text_field(data, 'note', 2000)
        query('INSERT INTO collection_items(collection_id,movie_id,note) VALUES(%s,%s,%s)',
              (collection_id, movie_id, note))
        return success(None, 201)

    @app.delete('/api/collections/<int:collection_id>/items/<int:movie_id>')
    @login_required
    def collection_remove(collection_id, movie_id):
        owned('collections', collection_id)
        integer(movie_id)
        row = query('DELETE FROM collection_items WHERE collection_id=%s AND movie_id=%s RETURNING movie_id',
                    (collection_id, movie_id), one=True)
        if row is None:
            raise APIError('该电影不在片单中。', 404)
        return success()

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=int(os.environ.get('PORT', '8765')), debug=False)
