-- 新豆瓣 PostgreSQL 14+ 数据库结构；可重复执行，不删除现有业务数据。
BEGIN;

CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username VARCHAR(32) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    nickname VARCHAR(40) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT users_username_nonempty CHECK (length(btrim(username)) > 0),
    CONSTRAINT users_nickname_nonempty CHECK (length(btrim(nickname)) > 0)
);

CREATE TABLE IF NOT EXISTS movies (
    id BIGSERIAL PRIMARY KEY,
    douban_id VARCHAR(32) NOT NULL UNIQUE,
    title VARCHAR(200) NOT NULL CHECK (length(btrim(title)) > 0),
    year INTEGER CHECK (year BETWEEN 1888 AND 2100),
    director TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL,
    source_rating NUMERIC(3,1) CHECK (source_rating BETWEEN 0 AND 10),
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tags (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE CHECK (length(btrim(name)) > 0)
);

CREATE TABLE IF NOT EXISTS movie_tags (
    movie_id BIGINT NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    tag_id BIGINT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (movie_id, tag_id)
);

CREATE TABLE IF NOT EXISTS user_movie_status (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id BIGINT NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    status VARCHAR(8) NOT NULL CHECK (status IN ('想看', '在看', '看过')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, movie_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id BIGINT NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    rating SMALLINT CHECK (rating BETWEEN 1 AND 5),
    content TEXT NOT NULL DEFAULT '' CHECK (length(content) <= 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT reviews_user_movie_unique UNIQUE (user_id, movie_id),
    CONSTRAINT reviews_not_empty CHECK (rating IS NOT NULL OR length(btrim(content)) > 0)
);

CREATE TABLE IF NOT EXISTS collections (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL CHECK (length(btrim(name)) > 0),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS collection_items (
    collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    movie_id BIGINT NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
    added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (collection_id, movie_id)
);

CREATE TABLE IF NOT EXISTS review_likes (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    review_id BIGINT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, review_id)
);

CREATE TABLE IF NOT EXISTS follows (
    follower_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followee_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (follower_id, followee_id),
    CONSTRAINT follows_not_self CHECK (follower_id <> followee_id)
);

CREATE TABLE IF NOT EXISTS source_reviews (
    id BIGSERIAL PRIMARY KEY,
    movie_id BIGINT NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
    author VARCHAR(100) NOT NULL,
    content TEXT NOT NULL CHECK (length(btrim(content)) > 0),
    rating SMALLINT CHECK (rating BETWEEN 1 AND 5),
    source_url TEXT NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (movie_id, author, source_url)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash CHAR(64) PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL
);

-- 主键和唯一约束已经自动创建索引；以下为其他查询方向补充索引。
CREATE INDEX IF NOT EXISTS idx_movies_title ON movies (title);
CREATE INDEX IF NOT EXISTS idx_movie_tags_tag ON movie_tags (tag_id, movie_id);
CREATE INDEX IF NOT EXISTS idx_status_movie ON user_movie_status (movie_id);
CREATE INDEX IF NOT EXISTS idx_reviews_movie ON reviews (movie_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_reviews_user_time ON reviews (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_collections_user ON collections (user_id);
CREATE INDEX IF NOT EXISTS idx_collection_items_movie ON collection_items (movie_id);
CREATE INDEX IF NOT EXISTS idx_likes_review ON review_likes (review_id);
CREATE INDEX IF NOT EXISTS idx_follows_followee ON follows (followee_id, follower_id);
CREATE INDEX IF NOT EXISTS idx_source_reviews_movie ON source_reviews (movie_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions (expires_at);

-- 普通视图每次查询读取当前已提交评分，不保存易失同步的冗余均分/人数。
-- COUNT(r.rating) 不把“仅写短评”的记录算成评分人数。
CREATE OR REPLACE VIEW movie_rating_stats AS
SELECT m.id AS movie_id,
       round(avg(r.rating), 2) AS avg_rating,
       count(r.rating)::INTEGER AS rating_count,
       count(*) FILTER (WHERE r.rating = 1)::INTEGER AS star_1,
       count(*) FILTER (WHERE r.rating = 2)::INTEGER AS star_2,
       count(*) FILTER (WHERE r.rating = 3)::INTEGER AS star_3,
       count(*) FILTER (WHERE r.rating = 4)::INTEGER AS star_4,
       count(*) FILTER (WHERE r.rating = 5)::INTEGER AS star_5
FROM movies m LEFT JOIN reviews r ON r.movie_id = m.id
GROUP BY m.id;

COMMIT;
