#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
河北师范大学心理系【学术动态】监控 —— Server酱推送到微信

工作流程
--------
1. 抓首页，按“日期格式含点（2026.11）”精准定位【学术动态】那个 ul.tzgg-ul。
   首页还有另一个同 class 的【通知公告】列表，日期格式是 03/13 + 2026，靠此区分。
2. 取前 MAX_CHECK 条，已推送过的（在 seen.json 里）直接跳过。
3. 未推送过的逐条访问详情页：标题避开黑名单词 + 正文含“主讲人/讲座/报告”→ 判定为讲座。
4. 有新增时把全部新增汇总成一条 Server酱推送（标题 / 日期 / 链接），
   推送成功后才更新 seen.json。
5. 首次运行（seen.json 不存在）静默归档，不推送、不打扰。

用法
----
python check_notices.py            # 正常运行（Actions 里就是这个）
python check_notices.py --dry-run  # 只打印判定结果，不推送、不写状态
python check_notices.py --test     # 发一条测试推送，验证 SENDKEY 是否可用
"""

import json
import os
import re
import sys
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------- 配置区 ----

BASE = "https://psych.hebtu.edu.cn/"
LIST_URL = BASE                            # 列表页就是首页
STATE_FILE = "seen.json"                   # 去重状态文件

# 详情页正文命中任意一个关键词即视为讲座类（只有讲座/报告才有“主讲人”）
REQUIRED_KW = ("主讲人", "讲座", "报告")
# 标题命中任意一个词直接排除，不请求详情页
TITLE_BLOCK_KW = ("招聘", "免试", "答辩", "调剂", "复试", "录取", "公示", "名单", "考试")

MAX_CHECK = 10          # 每轮最多检查前 N 条，避免请求过多
MAX_SEEN = 300          # seen.json 最多保留的 URL 数，防止文件无限膨胀
SLEEP_SECONDS = 1       # 每个详情页请求后的休眠，防封
TIMEOUT = 20            # 单次请求超时（秒）
RETRY = 2               # 请求重试次数（不含首次）

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# 学术动态的日期格式：<h2>26</h2><span>2026.11</span>
RE_DAY = re.compile(r"^\d{1,2}$")
RE_YEAR_MONTH = re.compile(r"^(\d{4})\.(\d{1,2})$")


# ---------------------------------------------------------------- 网络层 ----

def build_session():
    """构造带 UA 的会话。站点未校验 Cookie/Referer，带 UA 即可。"""
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": BASE,
    })
    return session


def fetch(session, url):
    """GET 一个页面，返回解码后的 HTML 文本；失败抛 RuntimeError。"""
    last_err = None
    for attempt in range(RETRY + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
            # 坑：站点响应头不带 charset，requests 会回退到 ISO-8859-1 导致乱码
            resp.encoding = "utf-8"
            return resp.text
        except Exception as exc:            # 网络错误、超时、4xx/5xx 都归到这里
            last_err = exc
            if attempt < RETRY:
                time.sleep(3)
    raise RuntimeError(f"请求失败 {url}: {last_err}")


# ------------------------------------------------------------ 列表页解析 ----

def is_xsdt_list(ul):
    """判断这个 ul.tzgg-ul 是不是【学术动态】：日期 span 必须形如 2026.11。"""
    for li in ul.find_all("li", recursive=False):
        h2 = li.select_one("div.date-tz h2")
        span = li.select_one("div.date-tz span")
        if h2 is None or span is None:
            continue
        if RE_YEAR_MONTH.match(span.get_text(strip=True)) and \
                RE_DAY.match(h2.get_text(strip=True)):
            return True
    return False


def parse_list(html):
    """
    解析首页，返回 [{"title":..., "url":..., "date":"YYYY-MM-DD"}, ...]
    只取【学术动态】那个列表，不会混入招聘/免试/答辩等通知公告。
    """
    soup = BeautifulSoup(html, "html.parser")

    target = None
    for ul in soup.find_all("ul", class_="tzgg-ul"):
        if is_xsdt_list(ul):
            target = ul
            break
    if target is None:
        return []

    items = []
    for li in target.find_all("li", recursive=False):
        a = li.find("a", href=True)
        title_el = li.select_one("div.title-tz p")
        h2 = li.select_one("div.date-tz h2")
        span = li.select_one("div.date-tz span")
        if not (a and title_el and h2 and span):
            continue

        url = a["href"].strip()
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = BASE.rstrip("/") + url

        # 标题：合并换行与连续空白（含全角空格），去掉尾部多余空格
        title = " ".join(title_el.get_text(" ", strip=True).split())
        if not title:
            continue

        # 日期：日号在 h2，年月在 span，需要拼接并补零
        date = ""
        match = RE_YEAR_MONTH.match(span.get_text(strip=True))
        if match:
            try:
                date = "{}-{:02d}-{:02d}".format(
                    int(match.group(1)),
                    int(match.group(2)),
                    int(h2.get_text(strip=True)),
                )
            except ValueError:
                date = ""                   # 日号异常就不写日期，不影响推送

        items.append({"title": title, "url": url, "date": date})

    return items


# ------------------------------------------------------------ 详情页判定 ----

def get_detail_text(session, url):
    """取详情页 div.con 的纯文本；失败或结构不符返回 None。"""
    try:
        html = fetch(session, url)
    except RuntimeError as exc:
        print(f"[warn] {exc}")
        return None
    con = BeautifulSoup(html, "html.parser").find("div", class_="con")
    if con is None:
        print(f"[warn] 未找到 div.con: {url}")
        return None
    return " ".join(con.get_text(" ", strip=True).split())


def is_lecture(title, text):
    """标题避开黑名单，且正文含 主讲人/讲座/报告 之一 → 视为目标讲座。"""
    if any(word in title for word in TITLE_BLOCK_KW):
        return False
    return any(word in text for word in REQUIRED_KW)


# ------------------------------------------------------------ 状态与推送 ----

def load_state():
    """
    读取 seen.json，返回 URL 列表。
    文件不存在 → 返回 None，表示首次运行（走静默归档）。
    JSON 损坏 → 也按首次运行处理，宁可重抓也不报错退出。
    """
    if not os.path.exists(STATE_FILE):
        return None
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fp:
            data = json.load(fp)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[warn] {STATE_FILE} 读取失败，按首次运行处理: {exc}")
        return None
    if isinstance(data, list):                       # 兼容纯数组写法
        return [str(x) for x in data]
    seen = data.get("seen", []) if isinstance(data, dict) else []
    return [x for x in seen if isinstance(x, str)]


def save_state(seen):
    """写回 seen.json，只保留最近 MAX_SEEN 条。"""
    payload = {
        "seen": seen[-MAX_SEEN:],
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    with open(STATE_FILE, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")


def build_markdown(new_items):
    """推送正文：只列标题、日期、详情链接，收到通知点链接自己看。"""
    lines = []
    for index, item in enumerate(new_items, 1):
        lines.append(f"### {index}. {item['title']}")
        lines.append("")
        lines.append(f"- 日期：{item['date'] or '未知'}")
        lines.append(f"- [点击查看详情]({item['url']})")
        lines.append("")
    return "\n".join(lines)


def push(title, desp):
    """调用 Server酱（方糖）接口推送，成功返回 True。"""
    sendkey = os.environ.get("SERVERCHAN_SENDKEY", "").strip()
    if not sendkey:
        print("[error] 环境变量 SERVERCHAN_SENDKEY 未配置")
        return False

    url = f"https://sctapi.ftqq.com/{sendkey}.send"
    try:
        resp = requests.post(url, data={"title": title[:32], "desp": desp},
                             timeout=TIMEOUT)
        result = resp.json()
    except Exception as exc:
        print(f"[error] 推送请求异常: {exc}")
        return False

    if result.get("code") == 0:
        print(f"[info] 推送成功: {title}")
        return True
    print(f"[error] 推送失败: code={result.get('code')} msg={result.get('message')}")
    return False


# ---------------------------------------------------------------- 主流程 ----

def main():
    args = set(sys.argv[1:])

    # 测试模式：只验证 SENDKEY 是否可用，不读写状态
    if "--test" in args:
        ok = push("【测试】河北师大心理系讲座监控",
                  "收到这条消息说明 Server酱 SENDKEY 配置正确。")
        sys.exit(0 if ok else 1)

    dry_run = "--dry-run" in args
    seen = load_state()
    # 文件不存在（None）和仓库自带的空列表（[]）都算首次运行，走静默归档
    first_run = not seen
    seen = seen or []

    session = build_session()

    # 1. 抓列表
    try:
        items = parse_list(fetch(session, LIST_URL))
    except Exception as exc:
        print(f"[error] 首页抓取失败: {exc}")
        sys.exit(1)
    if not items:
        print("[error] 首页未解析到【学术动态】条目，可能页面改版，请检查选择器")
        sys.exit(1)

    print(f"[info] 列表共 {len(items)} 条，本轮检查前 {min(len(items), MAX_CHECK)} 条")

    # 2. 逐条判定
    seen_set = set(seen)
    new_items = []
    for item in items[:MAX_CHECK]:
        if item["url"] in seen_set:
            continue
        text = get_detail_text(session, item["url"])
        time.sleep(SLEEP_SECONDS)                     # 防封
        if text is None:
            continue
        if not is_lecture(item["title"], text):
            print(f"[skip] 非讲座: {item['title'][:30]}")
            continue
        print(f"[hit ] 命中讲座: {item['title'][:40]}")
        new_items.append(item)

    # 3. 首次运行：静默归档
    if first_run:
        if dry_run:
            print(f"[dry-run] 首次运行，将静默归档 {len(new_items)} 条，不推送")
            return
        save_state(seen + [it["url"] for it in new_items])
        print(f"[info] 首次运行，已静默归档 {len(new_items)} 条，未推送")
        return

    # 4. 无新增：什么都不做（不推送、不写文件、不产生 commit）
    if not new_items:
        print("[info] 无新增讲座")
        return

    if dry_run:
        print(f"[dry-run] 发现 {len(new_items)} 条新讲座：\n{build_markdown(new_items)}")
        return

    # 5. 推送成功后再落盘；推送失败则本次不记录，下轮自动重试
    title = f"【学术讲座】官网更新了 {len(new_items)} 条新讲座"
    if push(title, build_markdown(new_items)):
        save_state(seen + [it["url"] for it in new_items])
        print(f"[info] 已推送并记录 {len(new_items)} 条")
    else:
        print("[error] 推送失败，本次不更新 seen.json")
        sys.exit(1)


if __name__ == "__main__":
    main()
