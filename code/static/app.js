"use strict";

const state = {me: null, route: "movies", tags: [], allMovies: [], filters: {q: "", tag: ""}, detail: null, authMode: "login"};
const main = document.getElementById("main");
const detailDialog = document.getElementById("detail-dialog");
const detailContent = document.getElementById("detail-content");
const authDialog = document.getElementById("auth-dialog");
let routeSequence = 0;
let detailSequence = 0;
let noticeTimer;

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
function eq(a, b) { return a != null && b != null && String(a) === String(b); }
function arr(value) { return Array.isArray(value) ? value : []; }
function number(value, digits = 0) {
  const n = Number(value);
  return value == null || !Number.isFinite(n) ? "—" : n.toFixed(digits);
}
function dateLabel(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("zh-CN", {year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false});
}
function externalLink(url, label) {
  try {
    const u = new URL(url);
    if (!["https:", "http:"].includes(u.protocol)) return "";
    return `<a href="${esc(u.href)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
  } catch (_) { return ""; }
}
function stars(value) {
  const n = Number(value);
  return value != null && Number.isInteger(n) && n >= 1 && n <= 5 ? `<span class="stars" aria-label="${n}星">${"★".repeat(n)}${"☆".repeat(5 - n)}</span>` : '<span class="muted">未评分</span>';
}
function empty(message, login = false) {
  return `<div class="empty"><p>${esc(message)}</p>${login ? '<button type="button" class="primary" data-action="open-auth">登录 / 注册</button>' : ""}</div>`;
}
function titleBlock(eyebrow, title, subtitle, count = "") {
  return `<div class="intro"><div><p class="eyebrow">${esc(eyebrow)}</p><h1>${esc(title)}</h1><p class="subtext">${esc(subtitle)}</p></div>${count ? `<span class="count-label">${esc(count)}</span>` : ""}</div>`;
}
function notify(message, error = false) {
  const box = document.getElementById("notice");
  clearTimeout(noticeTimer);
  box.textContent = message;
  box.classList.toggle("error", error);
  box.hidden = false;
  noticeTimer = setTimeout(() => { box.hidden = true; }, error ? 6500 : 3300);
}
async function api(path, method = "GET", data) {
  const options = {method, credentials: "same-origin", headers: {Accept: "application/json"}};
  if (data !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  let response;
  try { response = await fetch(path, options); } catch (_) { throw new Error("无法连接服务器，请确认本地程序正在运行。"); }
  let result;
  try { result = await response.json(); } catch (_) { throw new Error(`服务器返回了无法读取的响应（HTTP ${response.status}）。`); }
  if (!response.ok || result.ok === false) {
    if (response.status === 401) { state.me = null; renderAccount(); }
    throw new Error(result.error || `操作未完成（HTTP ${response.status}）`);
  }
  return result.data;
}
function renderAccount() {
  document.getElementById("account").innerHTML = state.me
    ? `<button type="button" class="text-button" data-action="profile" data-id="${esc(state.me.id)}">${esc(state.me.nickname || state.me.username)}</button><button type="button" data-action="logout">退出登录</button>`
    : '<button type="button" data-action="open-auth" data-mode="login">登录</button><button type="button" class="primary" data-action="open-auth" data-mode="register">注册</button>';
}
function authMode(mode) {
  state.authMode = mode === "register" ? "register" : "login";
  const register = state.authMode === "register";
  document.getElementById("nickname-row").hidden = !register;
  document.querySelector('[name="nickname"]').required = register;
  document.querySelector('#auth-form [name="password"]').autocomplete = register ? "new-password" : "current-password";
  document.querySelector('#auth-form [name="password"]').minLength = register ? 6 : 1;
  document.querySelector('#auth-form [name="username"]').minLength = register ? 3 : 1;
  document.getElementById("auth-submit").textContent = register ? "注册并登录" : "登录";
  document.getElementById("auth-help").textContent = register ? "用户名为 3—32 个字符，密码至少 6 位。昵称将显示在短评和片单中。" : "登录后可以评分、写短评、整理片单和关注其他用户。";
  document.getElementById("auth-error").textContent = "";
  document.querySelectorAll('[data-action="auth-mode"]').forEach(button => button.classList.toggle("active", button.dataset.mode === state.authMode));
}
function openAuth(mode = "login") {
  authMode(mode);
  if (!authDialog.open) authDialog.showModal();
}
function requireLogin() {
  if (state.me) return true;
  openAuth();
  notify("请先登录，再进行这项操作。");
  return false;
}
async function navigate(route, updateHash = true) {
  const allowed = ["movies", "ranking", "collections", "users", "feed", "my"];
  state.route = allowed.includes(route) ? route : "movies";
  if (updateHash) history.replaceState(null, "", `#${state.route}`);
  document.querySelectorAll(".nav [data-route]").forEach(button => {
    const active = button.dataset.route === state.route;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  });
  await renderRoute();
}
async function renderRoute() {
  const seq = ++routeSequence;
  main.innerHTML = '<div class="loading">正在加载……</div>';
  try {
    let html;
    if (state.route === "movies" || state.route === "ranking") {
      const params = new URLSearchParams({q: state.filters.q, tag: state.filters.tag});
      if (state.route === "ranking") params.set("sort", "rating");
      const movies = arr(await api(`/api/movies?${params}`));
      html = moviePage(movies, state.route === "ranking");
    } else if (state.route === "collections") {
      html = collectionsPage(arr(await api("/api/collections")));
    } else if (state.route === "users") {
      html = usersPage(arr(await api("/api/users")));
    } else if (state.route === "feed") {
      html = titleBlock("FOLLOWING", "关注动态", "看看你关注的人最近看了什么、写了什么。") + (!state.me ? empty("登录后查看关注用户的评分与短评动态。", true) : feedPage(arr(await api("/api/feed"))));
    } else if (state.route === "my") {
      html = !state.me ? titleBlock("MY RECORDS", "我的观影记录", "保存你的观看状态、评分、短评和片单。") + empty("登录后查看自己的记录。", true) : profileContent(await api(`/api/users/${state.me.id}`), true);
    }
    if (seq === routeSequence) main.innerHTML = html;
  } catch (error) {
    if (seq === routeSequence) main.innerHTML = `<div class="page-error"><h2>暂时无法加载</h2><p>${esc(error.message)}</p><button type="button" data-action="retry">重试</button></div>`;
  }
}
function searchForm() {
  return `<div class="search-panel"><form class="search-form" data-form="search"><label>电影名称<input type="search" name="q" value="${esc(state.filters.q)}" placeholder="输入片名关键词" maxlength="200"></label><label class="tag-select">标签分类<select name="tag"><option value="">全部标签</option>${state.tags.map(tag => `<option value="${esc(tag)}" ${tag === state.filters.tag ? "selected" : ""}>${esc(tag)}</option>`).join("")}</select></label><button class="primary" type="submit">搜索 / 筛选</button><button type="button" data-action="reset-search">重置</button></form></div>`;
}
function movieCard(movie, index, ranking) {
  return `<article class="movie-card"><div class="movie-top"><div class="movie-number" aria-hidden="true">${ranking ? String(index + 1).padStart(2, "0") : esc(String(movie.year || "影").slice(-2))}</div><div class="movie-heading"><h3><button type="button" class="text-button" data-action="movie" data-id="${esc(movie.id)}">${esc(movie.title)}</button></h3><div class="muted">${esc(movie.year || "年代未知")} · ${esc(movie.director || "导演未收录")}</div></div></div><div class="tags">${arr(movie.tags).map(tag => `<button type="button" class="tag-button" data-action="filter-tag" data-tag="${esc(tag)}">${esc(tag)}</button>`).join("")}</div><p class="movie-summary">${esc(movie.summary || "暂无简介")}</p><div class="movie-bottom"><div><span class="score">${Number(movie.rating_count) > 0 ? number(movie.avg_rating, 2) : "暂无评分"}<small>${Number(movie.rating_count) > 0 ? " / 5 星" : ""}</small></span><div class="muted">本站 ${esc(movie.rating_count || 0)} 人评分</div></div><button type="button" data-action="movie" data-id="${esc(movie.id)}">查看详情</button></div></article>`;
}
function moviePage(movies, ranking) {
  return titleBlock(ranking ? "COMMUNITY RATINGS" : "DISCOVER CINEMA", ranking ? "高分榜单" : "发现一部好电影", ranking ? "依据本站用户的有效评分排序，平均分使用 1—5 星。" : "浏览电影、记录感受，和有共同兴趣的人交换观影心得。", `当前 ${movies.length} 部电影`) + searchForm() + (movies.length ? `<div class="movie-grid">${movies.map((movie, index) => movieCard(movie, index, ranking)).join("")}</div>` : empty("没有找到符合条件的电影，请换个关键词或标签。"));
}
function reviewContent(review, showMovie = false, allowActions = true) {
  const mine = state.me && eq(state.me.id, review.user_id);
  const hasContent = String(review.content || "").trim().length > 0;
  const likeButton = allowActions && !mine && hasContent ? `<button type="button" class="${review.liked ? "liked" : ""}" data-action="like" data-id="${esc(review.id)}" data-liked="${review.liked ? "1" : "0"}">${review.liked ? "已觉得有用" : "有用"} ${esc(review.like_count || 0)}</button>` : hasContent ? `<span class="muted">${esc(review.like_count || 0)} 人觉得有用</span>` : '<span class="muted">仅评分记录</span>';
  return `<article class="review"><div class="review-meta"><button type="button" class="text-button" data-action="profile" data-id="${esc(review.user_id)}">${esc(review.nickname || review.username || "用户")}</button>${stars(review.rating)}<time>${esc(dateLabel(review.created_at))}</time>${mine ? '<span class="chip">我</span>' : ""}</div>${showMovie ? `<p class="muted">评 <button type="button" class="text-button" data-action="movie" data-id="${esc(review.movie_id)}">《${esc(review.movie_title || "电影") }》</button></p>` : ""}<p class="review-content">${esc(review.content || "这位用户留下了评分，尚未填写短评。")}</p><div class="review-foot">${likeButton}${mine && allowActions ? `<button type="button" data-action="edit-review" data-movie="${esc(review.movie_id)}">修改</button><button type="button" class="danger" data-action="delete-review" data-id="${esc(review.id)}">删除</button>` : ""}</div></article>`;
}
async function openDetail(type, id) {
  state.detail = {type, id};
  if (!detailDialog.open) detailDialog.showModal();
  await refreshDetail();
  detailDialog.scrollTop = 0;
}
async function refreshDetail() {
  const target = state.detail;
  if (!target || !detailDialog.open) return;
  const seq = ++detailSequence;
  detailContent.innerHTML = '<div class="loading">正在加载详情……</div>';
  const path = target.type === "movie" ? `/api/movies/${target.id}` : target.type === "collection" ? `/api/collections/${target.id}` : `/api/users/${target.id}`;
  try {
    const data = await api(path);
    if (seq !== detailSequence || state.detail !== target) return;
    target.data = data;
    document.getElementById("detail-label").textContent = target.type === "movie" ? "电影详情" : target.type === "collection" ? "片单详情" : "用户记录";
    detailContent.innerHTML = target.type === "movie" ? movieDetail(data) : target.type === "collection" ? collectionDetail(data) : profileContent(data, false);
  } catch (error) {
    if (seq === detailSequence) detailContent.innerHTML = `<div class="page-error"><p>${esc(error.message)}</p><button type="button" data-action="retry-detail">重试</button></div>`;
  }
}
function movieDetail(data) {
  const movie = data.movie;
  const counts = data.star_counts || {};
  const maxCount = Math.max(1, ...[1, 2, 3, 4, 5].map(star => Number(counts[String(star)] || 0)));
  const own = data.own_review;
  const rating = own?.rating;
  const ownStatus = data.own_status && typeof data.own_status === "object" ? data.own_status.status : data.own_status;
  const stats = `<section class="stats-box"><h3>本站评分</h3><div class="stats-number">${Number(movie.rating_count) > 0 ? number(movie.avg_rating, 2) : "暂无"}<small>/ 5 星</small></div><p class="muted">${esc(movie.rating_count || 0)} 人评分，仅统计本站有效评分</p>${[5, 4, 3, 2, 1].map(star => `<div class="star-row"><span class="star-label">${star} 星</span><div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, Math.max(0, Number(counts[String(star)] || 0) / maxCount * 100))}%"></div></div><span class="star-count">${esc(counts[String(star)] || 0)}</span></div>`).join("")}<hr><p class="source-score">豆瓣来源评分：${movie.source_rating == null ? "未收录" : `${number(movie.source_rating, 1)} / 10 分`}</p><p class="muted">来源评分不参与本站统计。${externalLink(movie.source_url, "查看来源")}</p></section>`;
  const forms = state.me ? `<form class="small-form" data-form="status" data-id="${esc(movie.id)}"><h3>我的观看状态</h3><label><span class="sr-only">观看状态</span><select name="status"><option value="">未标记</option>${["想看", "在看", "看过"].map(status => `<option ${ownStatus === status ? "selected" : ""} value="${status}">${status}</option>`).join("")}</select></label><button type="submit" class="full">保存状态</button></form><form id="review-form" class="small-form" data-form="review" data-movie="${esc(movie.id)}" data-review="${esc(own?.id || "")}"><h3>${own ? "修改我的评分与短评" : "写下我的评分与短评"}</h3><label>评分<select name="rating"><option value="">暂不评分</option>${[5, 4, 3, 2, 1].map(star => `<option value="${star}" ${Number(rating) === star ? "selected" : ""}>${star} 星</option>`).join("")}</select></label><label>短评<textarea name="content" maxlength="2000" placeholder="分享你的观影感受（评分和短评至少填写一项）">${esc(own?.content || "")}</textarea></label><button type="submit" class="primary full">${own ? "保存修改" : "发表"}</button>${own ? `<button type="button" class="danger full" style="margin-top:8px" data-action="delete-review" data-id="${esc(own.id)}">删除我的评分与短评</button>` : ""}</form>` : `<div class="small-form"><h3>记录你的观影感受</h3><p class="muted">登录后即可标记状态、评分或发表短评。</p><button type="button" class="primary full" data-action="open-auth">登录 / 注册</button></div>`;
  return `<div class="detail-heading"><p class="eyebrow">MOVIE</p><h1>${esc(movie.title)}</h1><p class="muted">${esc(movie.year || "年代未知")} · 导演 ${esc(movie.director || "未收录")}</p><div class="tags">${arr(movie.tags).map(tag => `<span class="tag">${esc(tag)}</span>`).join("")}</div></div><div class="detail-grid"><div class="detail-body"><section><h2>电影简介</h2><p class="summary">${esc(movie.summary || "暂无简介")}</p></section><hr><section><h2>本站短评 <span class="muted">${arr(data.reviews).length} 条</span></h2>${arr(data.reviews).length ? arr(data.reviews).map(review => reviewContent(review)).join("") : empty("还没有本站短评，来写下第一条吧。")}</section><details class="source-details"><summary>豆瓣来源短评样例（${arr(data.source_reviews).length} 条）</summary><p class="muted">以下内容为采集的公开资料，与本站用户短评分开展示，不计入本站评分与点赞。</p>${arr(data.source_reviews).map(review => `<article class="source-review"><div class="review-meta"><span>${esc(review.author || "来源用户")}</span>${stars(review.rating)}</div><p>${esc(review.content)}</p>${externalLink(review.source_url, "原始来源")}</article>`).join("") || '<p class="muted">暂未收录来源短评。</p>'}</details></div><aside class="detail-sidebar">${stats}${forms}</aside></div>`;
}
function collectionCard(collection) {
  return `<article class="collection-card"><h3><button type="button" class="text-button" data-action="collection" data-id="${esc(collection.id)}">${esc(collection.name)}</button></h3><p class="description">${esc(collection.description || "创建者还没有填写片单简介。")}</p><div class="byline"><button type="button" class="text-button" data-action="profile" data-id="${esc(collection.user_id)}">${esc(collection.nickname || collection.username || "用户")}</button> 创建 · ${esc(collection.item_count || 0)} 部电影</div><button type="button" data-action="collection" data-id="${esc(collection.id)}">打开片单</button></article>`;
}
function collectionsPage(collections) {
  const create = state.me ? `<details class="inline-create"><summary>＋ 创建我的片单</summary><form data-form="create-collection"><div class="create-fields"><label>片单名称<input name="name" required maxlength="100" placeholder="例如：周末想看的电影"></label><label>片单简介<input name="description" maxlength="1000" placeholder="说说这个片单的主题"></label></div><button type="submit" class="primary">创建片单</button></form></details>` : '<p class="muted"><button type="button" class="text-button" data-action="open-auth">登录 / 注册</button> 后可以创建自己的片单。</p>';
  return titleBlock("MOVIE COLLECTIONS", "大家的片单", "把喜欢的电影整理在一起，为每一部写下推荐理由。", `${collections.length} 个片单`) + create + (collections.length ? `<div class="collection-grid">${collections.map(collectionCard).join("")}</div>` : empty("这里还没有片单。"));
}
function collectionDetail(data) {
  const collection = data.collection;
  const mine = state.me && eq(state.me.id, collection.user_id);
  const items = arr(data.items);
  const itemHtml = items.length ? items.map((item, index) => `<article class="list-row"><div class="row between"><div class="grow"><span class="muted">${String(index + 1).padStart(2, "0")}　</span><button type="button" class="text-button" data-action="movie" data-id="${esc(item.movie_id)}">${esc(item.title)}</button> <span class="muted">${esc(item.year || "")}</span></div>${mine ? `<button type="button" class="danger" data-action="remove-item" data-collection="${esc(collection.id)}" data-movie="${esc(item.movie_id)}">移除</button>` : ""}</div><p class="note">推荐语：${esc(item.note || "暂无推荐语")}</p></article>`).join("") : empty("片单里还没有电影。", false);
  const choices = state.allMovies.filter(movie => !items.some(item => eq(item.movie_id, movie.id)));
  const manage = mine ? `<section class="collection-tools"><h2>添加电影</h2>${choices.length ? `<form class="collection-add" data-form="add-item" data-id="${esc(collection.id)}"><label>选择电影<select name="movie_id" required>${choices.map(movie => `<option value="${esc(movie.id)}">${esc(movie.title)}${movie.year ? `（${esc(movie.year)}）` : ""}</option>`).join("")}</select></label><label>推荐语<input name="note" maxlength="1000" placeholder="为什么推荐这部电影？"></label><button class="primary" type="submit">添加到片单</button></form>` : '<p class="muted">所有已收录电影都在这个片单中了。</p>'}</section><section class="collection-tools"><h2>编辑片单</h2><form data-form="edit-collection" data-id="${esc(collection.id)}"><div class="edit-fields"><label>片单名称<input name="name" value="${esc(collection.name)}" required maxlength="100"></label><label>片单简介<textarea name="description" maxlength="1000">${esc(collection.description || "")}</textarea></label></div><div class="row between"><button class="primary" type="submit">保存片单信息</button><button type="button" class="danger" data-action="delete-collection" data-id="${esc(collection.id)}">删除整个片单</button></div></form></section>` : "";
  return `<div class="detail-heading"><p class="eyebrow">COLLECTION</p><h1>${esc(collection.name)}</h1><p class="muted"><button type="button" class="text-button" data-action="profile" data-id="${esc(collection.user_id)}">${esc(collection.nickname || collection.username || "用户")}</button> 创建于 ${esc(dateLabel(collection.created_at))} · ${items.length} 部电影</p><p class="summary">${esc(collection.description || "暂无片单简介")}</p></div><section>${itemHtml}</section>${manage}`;
}
function userCard(user) {
  const mine = state.me && eq(state.me.id, user.id);
  return `<article class="user-card"><div class="row"><div class="user-avatar" aria-hidden="true">${esc((user.nickname || user.username || "影").slice(0, 1))}</div><div class="grow"><h3><button type="button" class="text-button" data-action="profile" data-id="${esc(user.id)}">${esc(user.nickname || user.username)}</button></h3><span class="muted">@${esc(user.username)}</span></div></div><p class="user-counts">关注 ${esc(user.following_count || 0)} 人　粉丝 ${esc(user.follower_count || 0)} 人</p><div class="row between"><button type="button" data-action="profile" data-id="${esc(user.id)}">查看记录</button>${mine ? '<span class="chip">这是我</span>' : `<button type="button" class="${user.is_following ? "" : "primary"}" data-action="follow" data-id="${esc(user.id)}" data-following="${user.is_following ? "1" : "0"}">${user.is_following ? "取消关注" : "＋ 关注"}</button>`}</div></article>`;
}
function usersPage(users) {
  return titleBlock("COMMUNITY", "寻找同好", "查看其他用户的公开记录，关注他们的新评分与短评。", `${users.length} 位用户`) + (users.length ? `<div class="user-grid">${users.map(userCard).join("")}</div>` : empty("还没有注册用户。"));
}
function profileContent(data, minePage) {
  const user = data.user;
  const mine = state.me && eq(state.me.id, user.id);
  const following = arr(data.following);
  const followers = arr(data.followers);
  const isFollowing = user.is_following == null ? Boolean(state.me && followers.some(person => eq(person.id || person.user_id, state.me.id))) : Boolean(user.is_following);
  const related = following.length || followers.length;
  const relation = (list, none) => list.length ? `<div class="relation-list">${list.map(person => `<button type="button" data-action="profile" data-id="${esc(person.id || person.user_id)}">${esc(person.nickname || person.username)}</button>`).join("")}</div>` : `<p class="muted">${esc(none)}</p>`;
  return `${minePage ? '<p class="eyebrow">MY RECORDS</p>' : '<p class="eyebrow">USER PROFILE</p>'}<div class="profile-header"><div class="user-avatar profile-avatar" aria-hidden="true">${esc((user.nickname || user.username || "影").slice(0, 1))}</div><div class="grow"><h1>${esc(user.nickname || user.username)}${mine ? "的观影记录" : ""}</h1><p class="muted">@${esc(user.username)} · 注册于 ${esc(dateLabel(user.created_at))}</p><div class="row wrap"><span class="chip">关注 ${following.length} 人</span><span class="chip">粉丝 ${followers.length} 人</span></div></div>${mine ? '<span class="chip">我的主页</span>' : `<button type="button" class="${isFollowing ? "" : "primary"}" data-action="follow" data-id="${esc(user.id)}" data-following="${isFollowing ? "1" : "0"}">${isFollowing ? "取消关注" : "＋ 关注"}</button>`}</div><div class="profile-sections"><section class="panel"><h2>观看状态 <span class="muted">${arr(data.statuses).length} 部</span></h2>${arr(data.statuses).length ? `<div class="status-list">${arr(data.statuses).map(item => `<div class="list-row row between"><button type="button" class="text-button" data-action="movie" data-id="${esc(item.movie_id)}">${esc(item.title || item.movie_title)}</button><span class="chip">${esc(item.status)}</span></div>`).join("")}</div>` : '<p class="muted">暂未标记电影。</p>'}</section><section class="panel"><h2>评分与短评 <span class="muted">${arr(data.reviews).length} 条</span></h2>${arr(data.reviews).length ? arr(data.reviews).map(review => reviewContent(review, true)).join("") : '<p class="muted">暂未发表评分或短评。</p>'}</section><section class="panel"><h2>${mine ? "我" : "TA"}创建的片单</h2>${arr(data.collections).length ? arr(data.collections).map(collection => `<div class="list-row row between"><button type="button" class="text-button" data-action="collection" data-id="${esc(collection.id)}">${esc(collection.name)}</button><span class="muted">${esc(collection.item_count || 0)} 部电影</span></div>`).join("") : '<p class="muted">暂未创建片单。</p>'}</section><div class="two-columns"><section class="panel"><h2>关注列表</h2>${relation(following, "还没有关注其他用户。")}</section><section class="panel"><h2>粉丝列表</h2>${relation(followers, "还没有粉丝。")}</section></div>${!related && mine ? '<p class="muted">到“用户与关注”里找找有相同兴趣的朋友吧。</p>' : ""}</div>`;
}
function feedPage(reviews) {
  return reviews.length ? reviews.map(review => `<div class="feed-item">${reviewContent(review, true)}</div>`).join("") : empty("暂时没有新动态，先去关注几位用户吧。");
}
async function refreshViews() {
  await Promise.all([renderRoute(), refreshDetail()]);
}

document.addEventListener("click", async event => {
  const element = event.target.closest("[data-action]");
  if (!element || element.disabled) return;
  event.preventDefault();
  const action = element.dataset.action;
  const id = element.dataset.id;
  try {
    if (action === "reload") await initialize();
    else if (action === "navigate") {
      if (detailDialog.open) detailDialog.close();
      await navigate(element.dataset.route);
    } else if (action === "retry") await renderRoute();
    else if (action === "retry-detail") await refreshDetail();
    else if (action === "open-auth") openAuth(element.dataset.mode);
    else if (action === "close-auth") authDialog.close();
    else if (action === "auth-mode") authMode(element.dataset.mode);
    else if (action === "close-detail") detailDialog.close();
    else if (action === "movie") await openDetail("movie", id);
    else if (action === "collection") {
      if (!state.allMovies.length) state.allMovies = arr(await api("/api/movies"));
      await openDetail("collection", id);
    } else if (action === "profile") await openDetail("profile", id);
    else if (action === "filter-tag") {
      state.filters = {q: "", tag: element.dataset.tag};
      await navigate("movies");
    } else if (action === "reset-search") {
      state.filters = {q: "", tag: ""};
      await renderRoute();
    } else if (action === "logout") {
      await api("/api/logout", "POST", {});
      state.me = null;
      renderAccount();
      await refreshViews();
      notify("已退出登录。");
    } else if (action === "like") {
      if (!requireLogin()) return;
      element.disabled = true;
      const liked = element.dataset.liked === "1";
      await api(`/api/reviews/${id}/like`, liked ? "DELETE" : "POST", liked ? undefined : {});
      await refreshViews();
      notify(liked ? "已取消点赞。" : "已标记为有用。");
    } else if (action === "follow") {
      if (!requireLogin()) return;
      element.disabled = true;
      const followed = element.dataset.following === "1";
      await api(`/api/users/${id}/follow`, followed ? "DELETE" : "POST", followed ? undefined : {});
      await refreshViews();
      notify(followed ? "已取消关注。" : "关注成功，可以在动态里查看对方的新短评。");
    } else if (action === "edit-review") {
      await openDetail("movie", element.dataset.movie);
      document.querySelector('#review-form [name="content"]')?.focus();
      document.getElementById("review-form")?.scrollIntoView({behavior: "smooth", block: "center"});
    } else if (action === "delete-review") {
      if (!requireLogin() || !confirm("确定删除这条评分与短评吗？相关点赞也会删除。")) return;
      element.disabled = true;
      await api(`/api/reviews/${id}`, "DELETE");
      await refreshViews();
      notify("评分与短评已删除，本站统计已更新。");
    } else if (action === "remove-item") {
      if (!requireLogin() || !confirm("确定把这部电影从片单中移除吗？")) return;
      element.disabled = true;
      await api(`/api/collections/${element.dataset.collection}/items/${element.dataset.movie}`, "DELETE");
      await refreshViews();
      notify("电影已从片单中移除。");
    } else if (action === "delete-collection") {
      if (!requireLogin() || !confirm("确定删除整个片单吗？此操作会同时移除片单内的条目。")) return;
      element.disabled = true;
      await api(`/api/collections/${id}`, "DELETE");
      detailDialog.close();
      await renderRoute();
      notify("片单已删除。");
    }
  } catch (error) { notify(error.message, true); }
  finally { if (element.isConnected) element.disabled = false; }
});

document.addEventListener("submit", async event => {
  const form = event.target.closest("form[data-form]");
  if (!form) return;
  event.preventDefault();
  const type = form.dataset.form;
  const data = Object.fromEntries(new FormData(form));
  const button = form.querySelector('[type="submit"]');
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    if (type === "auth") {
      document.getElementById("auth-error").textContent = "";
      const payload = {username: data.username.trim(), password: data.password};
      if (state.authMode === "register") payload.nickname = data.nickname.trim();
      state.me = await api(state.authMode === "register" ? "/api/register" : "/api/login", "POST", payload);
      form.reset();
      authDialog.close();
      renderAccount();
      await refreshViews();
      notify(`欢迎，${state.me.nickname || state.me.username}。`);
    } else if (type === "search") {
      state.filters = {q: data.q.trim(), tag: data.tag};
      await renderRoute();
    } else {
      if (!requireLogin()) return;
      if (type === "status") {
        await api(`/api/movies/${form.dataset.id}/status`, data.status ? "PUT" : "DELETE", data.status ? {status: data.status} : undefined);
        notify(data.status ? `已标记为“${data.status}”。` : "已取消状态标记。");
      } else if (type === "review") {
        const payload = {rating: data.rating ? Number(data.rating) : null, content: data.content.trim()};
        if (!payload.rating && !payload.content) throw new Error("请至少选择评分或填写短评。");
        const existing = form.dataset.review;
        await api(existing ? `/api/reviews/${existing}` : `/api/movies/${form.dataset.movie}/reviews`, existing ? "PUT" : "POST", payload);
        notify(existing ? "修改已保存，本站评分统计已更新。" : "评分与短评已发表。");
      } else if (type === "create-collection") {
        const collection = await api("/api/collections", "POST", {name: data.name.trim(), description: data.description.trim()});
        if (!state.allMovies.length) state.allMovies = arr(await api("/api/movies"));
        await renderRoute();
        await openDetail("collection", collection.id);
        notify("片单已创建，可以添加电影了。");
        return;
      } else if (type === "edit-collection") {
        await api(`/api/collections/${form.dataset.id}`, "PATCH", {name: data.name.trim(), description: data.description.trim()});
        notify("片单信息已保存。");
      } else if (type === "add-item") {
        await api(`/api/collections/${form.dataset.id}/items`, "POST", {movie_id: Number(data.movie_id), note: data.note.trim()});
        notify("已添加到片单。");
      }
      await refreshViews();
    }
  } catch (error) {
    if (type === "auth") document.getElementById("auth-error").textContent = error.message;
    else notify(error.message, true);
  } finally { if (button?.isConnected) button.disabled = false; }
});

detailDialog.addEventListener("close", () => { state.detail = null; detailSequence++; });
window.addEventListener("hashchange", () => navigate(location.hash.slice(1), false));
async function initialize() {
  try {
    const [me, tags, movies] = await Promise.all([api("/api/me"), api("/api/tags"), api("/api/movies")]);
    state.me = me;
    state.tags = arr(tags);
    state.allMovies = arr(movies);
    renderAccount();
    await navigate(location.hash.slice(1) || "movies", false);
  } catch (error) {
    renderAccount();
    main.innerHTML = `<div class="page-error"><h2>无法连接新豆瓣</h2><p>${esc(error.message)}</p><p>请检查本地服务与 PostgreSQL 是否已经启动。</p><button type="button" data-action="reload">重新加载</button></div>`;
    notify(error.message, true);
  }
}
initialize();
