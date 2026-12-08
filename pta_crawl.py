from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import TimeoutException
from datetime import datetime, date, time as dt_time
import base64
import getpass
import json
import os
import re
import time
import traceback
import urllib.parse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

my_time = 2.0
login_url = "https://pintia.cn/auth/login"
dashboard_url = "https://pintia.cn/problem-sets/dashboard"
web = None

MAX_SLICE_HEIGHT = 1950
SLICE_OVERLAP = 80

TYPE_LABELS = {
    "1": "判断题",
    "2": "单选题",
    "3": "多选题",
    "4": "填空题",
    "5": "程序填空题",
    "6": "函数题",
    "7": "编程题",
}

PROBLEM_TYPE_TO_ID = {
    "TRUE_OR_FALSE": "1",
    "MULTIPLE_CHOICE": "2",
    "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER": "3",
    "FILL_IN_THE_BLANK": "4",
    "FILL_IN_THE_BLANK_FOR_PROGRAMMING": "5",
    "FUNCTION": "6",
    "PROGRAMMING": "7",
}

LOCAL_TZ = datetime.now().astimezone().tzinfo


def load_config():
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError("找不到 config.json，请先将 config.example.json 复制为 config.json。")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_user_date(value, is_end=False):
    if not value or not str(value).strip():
        return None
    s = str(value).strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$", s)
    if not m:
        raise ValueError(f"日期格式不正确：{value}（请使用 YYYY-MM-DD，例如 2025-01-01）")

    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if m.group(4) is not None:
        hh, mm, ss = int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)
        return datetime(y, mo, d, hh, mm, ss, tzinfo=LOCAL_TZ)

    t = dt_time(23, 59, 59) if is_end else dt_time(0, 0, 0)
    return datetime.combine(date(y, mo, d), t, tzinfo=LOCAL_TZ)


def parse_api_datetime(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        ts = value / 1000.0 if value > 1e12 else float(value)
        return datetime.fromtimestamp(ts, tz=LOCAL_TZ)

    s = str(value).strip()
    if not s:
        return None

    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=LOCAL_TZ)
        return dt.astimezone(LOCAL_TZ)
    except ValueError:
        pass

    m = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        return datetime(y, mo, d, hh, mm, ss, tzinfo=LOCAL_TZ)

    return None


def match_time_range(item_start, item_end, filter_start, filter_end):
    if filter_start is None and filter_end is None:
        return True
    if item_start is None and item_end is None:
        return False

    low = item_start or item_end
    high = item_end or item_start
    if high < low:
        low, high = high, low

    if filter_start is not None and high < filter_start:
        return False
    if filter_end is not None and low > filter_end:
        return False
    return True


def format_dt(dt):
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "未知"


def sanitize_filename(name, fallback="homework"):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    return cleaned[:120]


def is_on_login_page(url):
    u = (url or "").lower()
    return "/auth/login" in u or "passport.pintia.cn" in u


def wait_manual_verify_and_login(driver, target_login_url, timeout=180):
    """
    合规做法：如果出现手动验证或手动登录，就等待你手动完成；直到离开登录页才返回。
    """
    end = time.time() + timeout
    verify_xpaths = [
        "//*[contains(@class,'geetest') or contains(@id,'geetest')]",
        "//*[contains(@class,'captcha') or contains(@id,'captcha')]",
        "//*[contains(@class,'verify') or contains(@id,'verify')]",
        "//iframe[contains(@src,'captcha') or contains(@src,'verify') or contains(@src,'geetest')]",
        "//*[contains(.,'拖动') or contains(.,'验证') or contains(.,'安全验证') or contains(.,'人机')]",
    ]

    printed = False
    while time.time() < end:
        cur = driver.current_url
        if cur != target_login_url and not is_on_login_page(cur):
            return True

        verify_present = any(driver.find_elements(By.XPATH, xp) for xp in verify_xpaths)
        if verify_present and not printed:
            print("检测到手动验证，请在浏览器里完成验证…（完成后程序会自动继续）")
            printed = True

        time.sleep(1)

    raise TimeoutError("等待手动验证/登录成功超时：请确认是否卡在验证、账号密码错误或被风控。")


def login_PTA(my_account="", my_password=""):
    wait = WebDriverWait(web, 30)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")

    if my_account and my_password:
        account = wait.until(EC.visibility_of_element_located((
            By.XPATH,
            "//input[not(@disabled) and ("
            "@type='email' or @type='text' or "
            "contains(@placeholder,'邮箱') or contains(@placeholder,'手机') or contains(@placeholder,'账号')"
            ")]"
        )))
        password = wait.until(EC.visibility_of_element_located((
            By.XPATH, "//input[not(@disabled) and @type='password']"
        )))

        account.clear()
        account.send_keys(my_account)
        password.clear()
        password.send_keys(my_password)

        login_btn = wait.until(EC.element_to_be_clickable((
            By.XPATH, "//button[@type='submit' or contains(.,'登录')]"
        )))
        login_btn.click()
    else:
        print("未提供账号密码，请在弹出的浏览器窗口中手动完成登录（支持密码/扫码/学校统一认证）…")

    wait_manual_verify_and_login(web, login_url, timeout=180)
    print("登录完成，准备开始自动截图…")


def fetch_json_in_browser(url):
    script = """
    var targetUrl = arguments[0];
    var done = arguments[arguments.length - 1];
    fetch(targetUrl, {
        method: "GET",
        credentials: "include",
        headers: { "Accept": "application/json;charset=UTF-8" }
    })
    .then(function(resp) {
        return resp.text().then(function(text) {
            var parsed = null;
            try { parsed = JSON.parse(text); } catch (e) {}
            done({ ok: resp.ok, status: resp.status, data: parsed });
        });
    })
    .catch(function(err) {
        done({ ok: false, status: 0, data: null, error: String(err) });
    });
    """
    try:
        return web.execute_async_script(script, url)
    except Exception as e:
        return {"ok": False, "status": 0, "data": None, "error": str(e)}


def extract_problem_sets_from_payload(payload):
    if not isinstance(payload, dict):
        return [], {}

    raw_list = (
        payload.get("problemSets")
        or payload.get("problemSetList")
        or payload.get("items")
        or []
    )
    if not isinstance(raw_list, list):
        raw_list = []

    exam_map = {}
    for key in ("examByProblemSetId", "examsByProblemSetId"):
        val = payload.get(key)
        if isinstance(val, dict):
            exam_map.update(val)

    exams_list = payload.get("exams")
    if isinstance(exams_list, list):
        for ex in exams_list:
            if isinstance(ex, dict) and ex.get("problemSetId"):
                exam_map[str(ex["problemSetId"])] = ex

    return raw_list, exam_map


def parse_exam_from_payload(payload):
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("exam"), dict) and payload["exam"]:
        return payload["exam"]
    exams = payload.get("exams")
    if isinstance(exams, list) and exams:
        valid = [e for e in exams if isinstance(e, dict)]
        if valid:
            return valid[0]
    if payload.get("id") and (payload.get("startAt") or payload.get("endAt") or payload.get("status")):
        return payload
    return None


def extract_type_ids_from_summary_payload(payload):
    found = []
    if not isinstance(payload, dict):
        return found

    candidates = [payload]
    for k in ("summaries", "problemSummaries", "summary", "data"):
        if isinstance(payload.get(k), dict):
            candidates.append(payload[k])

    for container in candidates:
        for ptype, tid in PROBLEM_TYPE_TO_ID.items():
            info = container.get(ptype)
            if isinstance(info, dict):
                total = info.get("total", info.get("count", 1))
                if total and int(total) > 0 and tid not in found:
                    found.append(tid)
            elif isinstance(info, (int, float)) and info > 0 and tid not in found:
                found.append(tid)

    return sorted(found, key=int)


def _discover_problem_sets_from_dom():
    items = []
    seen = set()
    links = web.find_elements(By.XPATH, "//a[contains(@href,'/problem-sets/')]")
    for a in links:
        href = a.get_attribute("href") or ""
        m = re.search(r"/problem-sets/(\d+)", href)
        if not m:
            continue
        ps_id = m.group(1)
        if ps_id in seen:
            continue
        seen.add(ps_id)

        name = (a.text or "").strip() or f"作业_{ps_id}"
        card_text = name
        try:
            card = a.find_element(By.XPATH, "./ancestor::*[self::tr or self::li or self::div][position() <= 3][1]")
            card_text = card.text or name
        except Exception:
            pass

        date_matches = re.findall(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?", card_text)
        dts = [parse_api_datetime(x) for x in date_matches]
        dts = [x for x in dts if x is not None]
        items.append({
            "id": ps_id,
            "name": name,
            "ps_start": min(dts) if dts else None,
            "ps_end": max(dts) if dts else None,
            "exam": None,
            "source": "dom",
        })
    return items


def discover_problem_sets(filter_start, filter_end, only_done=True, keyword=""):
    web.get(dashboard_url)
    WebDriverWait(web, 30).until(lambda d: d.execute_script("return document.readyState") == "complete")
    time.sleep(2.0)

    raw_records = []
    seen_ids = set()

    filter_candidates = [
        urllib.parse.quote(json.dumps({"status": "ALL"}, separators=(",", ":"))),
        "",
    ]
    for flt in filter_candidates:
        page = 0
        limit = 50
        while page < 20:
            qs = f"page={page}&limit={limit}"
            if flt:
                qs += f"&filter={flt}"
            resp = fetch_json_in_browser(f"https://pintia.cn/api/problem-sets?{qs}")
            if not resp.get("ok") or not isinstance(resp.get("data"), dict):
                break

            ps_list, exam_map = extract_problem_sets_from_payload(resp["data"])
            if not ps_list:
                break

            new_count = 0
            for item in ps_list:
                if not isinstance(item, dict):
                    continue
                ps_id = str(item.get("id") or item.get("problemSetId") or "").strip()
                if not ps_id or ps_id in seen_ids:
                    continue
                seen_ids.add(ps_id)
                new_count += 1

                name = (item.get("name") or item.get("title") or f"作业_{ps_id}").strip()
                ps_start = parse_api_datetime(item.get("startAt"))
                ps_end = parse_api_datetime(item.get("endAt") or item.get("updateAt"))
                exam = item.get("exam") or exam_map.get(ps_id)

                raw_records.append({
                    "id": ps_id,
                    "name": name,
                    "ps_start": ps_start,
                    "ps_end": ps_end,
                    "exam": exam if isinstance(exam, dict) else None,
                    "source": "api",
                })

            if new_count == 0 or len(ps_list) < limit:
                break
            page += 1
            time.sleep(0.3)

        if raw_records:
            break

    if not raw_records:
        raw_records = _discover_problem_sets_from_dom()

    print(f"共发现题目集 {len(raw_records)} 个，正在按条件筛选…")

    matched = []
    kw = (keyword or "").strip().lower()

    for rec in raw_records:
        if kw and kw not in rec["name"].lower():
            continue

        ps_id = rec["id"]
        exam = rec.get("exam")
        exam_checked = exam is not None

        if not exam_checked:
            ex_resp = fetch_json_in_browser(f"https://pintia.cn/api/problem-sets/{ps_id}/exams")
            if ex_resp.get("ok") and isinstance(ex_resp.get("data"), dict):
                exam = parse_exam_from_payload(ex_resp["data"])
                exam_checked = True
            time.sleep(0.25)

        has_done = None
        done_start = None
        done_end = None
        if exam_checked:
            if exam:
                has_done = True
                done_start = parse_api_datetime(exam.get("startAt"))
                cand_ends = [
                    parse_api_datetime(exam.get("endAt")),
                    parse_api_datetime(exam.get("submitAt")),
                    parse_api_datetime(exam.get("updateAt")),
                ]
                cand_ends = [x for x in cand_ends if x is not None]
                done_end = max(cand_ends) if cand_ends else done_start
            else:
                has_done = False

        if only_done and has_done is False:
            continue

        t_start = done_start or rec["ps_start"]
        t_end = done_end or rec["ps_end"]
        if not match_time_range(t_start, t_end, filter_start, filter_end):
            continue

        rec["exam"] = exam
        rec["matched_start"] = t_start
        rec["matched_end"] = t_end
        matched.append(rec)

    return matched


def discover_type_urls(ps_id):
    type_ids = []
    for endpoint in (
        f"https://pintia.cn/api/problem-sets/{ps_id}/problem-summaries",
        f"https://pintia.cn/api/problem-sets/{ps_id}/exam-problem-summaries",
    ):
        resp = fetch_json_in_browser(endpoint)
        if resp.get("ok") and isinstance(resp.get("data"), dict):
            type_ids = extract_type_ids_from_summary_payload(resp["data"])
            if type_ids:
                break
        time.sleep(0.2)

    if not type_ids:
        entry_url = f"https://pintia.cn/problem-sets/{ps_id}/exam/problems"
        time.sleep(my_time)
        web.get(entry_url)
        try:
            _wait_exam_page_loaded(timeout=25)
        except TimeoutException:
            pass

        found = set()
        m_cur = re.search(r"/exam/problems/type/(\d+)", web.current_url or "")
        if m_cur and m_cur.group(1) in TYPE_LABELS:
            found.add(m_cur.group(1))

        links = web.find_elements(By.XPATH, "//a[contains(@href,'/exam/problems/type/')]")
        for a in links:
            href = a.get_attribute("href") or ""
            m = re.search(r"/exam/problems/type/(\d+)", href)
            if m and m.group(1) in TYPE_LABELS:
                found.add(m.group(1))

        type_ids = sorted(found, key=int)

    return [
        (tid, f"https://pintia.cn/problem-sets/{ps_id}/exam/problems/type/{tid}")
        for tid in type_ids
    ]


def _wait_exam_page_loaded(timeout=60):
    wait = WebDriverWait(web, timeout)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")

    locators = [
        (By.CSS_SELECTOR, "input[type='radio'], input[type='checkbox'], textarea, input[type='text']"),
        (By.CSS_SELECTOR, "table tbody tr"),
        (By.CSS_SELECTOR, ".rendered-markdown"),
        (By.XPATH, "//*[contains(normalize-space(),'评分结果') or contains(normalize-space(),'答案正确') or contains(normalize-space(),'Accepted') or contains(normalize-space(),'Wrong Answer')]"),
    ]

    def any_present(d):
        for by, sel in locators:
            try:
                if d.find_elements(by, sel):
                    return True
            except Exception:
                pass
        return False

    wait.until(any_present)
    # 等待字体、数学公式（KaTeX）和图片渲染稳定
    try:
        web.execute_async_script("""
            var done = arguments[arguments.length - 1];
            var imgs = Array.from(document.images || []);
            var pending = imgs.filter(function(img) { return !img.complete; });
            var finish = function() { setTimeout(done, 400); };
            var timer = setTimeout(finish, 4000);
            Promise.all([
                (document.fonts && document.fonts.ready) ? document.fonts.ready : Promise.resolve(),
                Promise.all(pending.map(function(img) {
                    return new Promise(function(res) {
                        img.addEventListener('load', res, { once: true });
                        img.addEventListener('error', res, { once: true });
                    });
                }))
            ]).then(function() {
                clearTimeout(timer);
                finish();
            });
        """)
    except Exception:
        time.sleep(1.0)


def _expand_scroll_containers_for_capture(driver):
    """
    展开 PTA 这类单页应用的内部滚动容器（h-screen / overflow-y: auto），
    让整页所有题目完整展开在文档流中，以便一次性无裁剪长图截屏。
    返回 (width, height)。
    """
    js = """
    // 1. 解除 html/body/#root 高度锁死
    const unlock = (el) => {
        if (!el || el.nodeType !== 1) return;
        el.style.setProperty('height', 'auto', 'important');
        el.style.setProperty('max-height', 'none', 'important');
        el.style.setProperty('min-height', '0', 'important');
        el.style.setProperty('overflow-y', 'visible', 'important');
    };

    unlock(document.documentElement);
    unlock(document.body);

    // 2. 找到所有发生纵向滚动的容器（排除代码框 pre/code）并逐级向上解锁
    const all = Array.from(document.querySelectorAll('div, main, section, article'));
    for (const el of all) {
        if (el.closest('pre, code')) continue;
        const st = getComputedStyle(el);
        const isScrollY = (st.overflowY === 'auto' || st.overflowY === 'scroll' || st.overflowY === 'hidden');
        const hasOverflow = el.scrollHeight > el.clientHeight + 20;
        const looksLikeFullHeight = (st.height === window.innerHeight + 'px') || el.className.toString().includes('h-screen');
        if ((isScrollY && hasOverflow) || looksLikeFullHeight) {
            let cur = el;
            while (cur && cur !== document.documentElement) {
                if (!cur.closest('pre, code')) {
                    unlock(cur);
                }
                cur = cur.parentElement;
            }
        }
    }

    // 3. 把 sticky/fixed 吸顶条转为 static，避免长图或切片时遮挡题目
    for (const el of all) {
        const st = getComputedStyle(el);
        if (st.position === 'sticky' || st.position === 'fixed') {
            el.style.setProperty('position', 'static', 'important');
        }
    }

    // 4. 计算展开后的真实页面尺寸
    const w = Math.max(
        document.documentElement.scrollWidth || 0,
        document.body.scrollWidth || 0,
        window.innerWidth || 1440
    );
    let maxBottom = Math.max(
        document.documentElement.scrollHeight || 0,
        document.body.scrollHeight || 0
    );
    for (const el of document.querySelectorAll('.rendered-markdown, table, form, main')) {
        const r = el.getBoundingClientRect();
        const b = Math.ceil(r.bottom + window.scrollY + 40);
        if (b > maxBottom) maxBottom = b;
    }
    window.scrollTo(0, 0);
    return [Math.ceil(w), Math.ceil(maxBottom)];
    """
    dims = driver.execute_script(js)
    time.sleep(0.35)
    # 二次测量，确保重排彻底生效
    dims = driver.execute_script("""
        const w = Math.max(document.documentElement.scrollWidth || 0, document.body.scrollWidth || 0, window.innerWidth || 1440);
        let h = Math.max(document.documentElement.scrollHeight || 0, document.body.scrollHeight || 0);
        for (const el of document.querySelectorAll('.rendered-markdown, table, form, main')) {
            const b = Math.ceil(el.getBoundingClientRect().bottom + window.scrollY + 40);
            if (b > h) h = b;
        }
        return [Math.ceil(w), Math.ceil(h)];
    """)
    return int(dims[0]), int(dims[1])


def _collect_safe_cut_points(driver):
    """
    收集页面上题目块/表格行的底部 y 坐标，切片时尽量在题目之间的缝隙下刀，避免拦腰截断。
    """
    try:
        ys = driver.execute_script("""
            const pts = new Set();
            const sels = '.rendered-markdown, table tbody tr, form > div';
            for (const el of document.querySelectorAll(sels)) {
                if (el.closest('label, nav, aside, header, footer')) continue;
                const r = el.getBoundingClientRect();
                if (r.height < 20) continue;
                pts.add(Math.round(r.top + window.scrollY));
                pts.add(Math.round(r.bottom + window.scrollY));
            }
            return Array.from(pts).filter(y => y > 0).sort((a, b) => a - b);
        """) or []
        return [int(y) for y in ys]
    except Exception:
        return []


def capture_full_page_screenshots(driver, out_dir, file_prefix, max_slice_height=MAX_SLICE_HEIGHT, overlap=SLICE_OVERLAP):
    """
    使用 Chrome DevTools Protocol 截取整页高清 PNG；
    若页面高度超过 max_slice_height，优先按题目间隙切分（兜底带 overlap 切片），确保放入 MD 与导出 PDF 均无裁剪。
    返回保存的 PNG 路径列表。
    """
    os.makedirs(out_dir, exist_ok=True)
    width, height = _expand_scroll_containers_for_capture(driver)
    width = max(width, 800)
    height = max(height, 400)

    saved_paths = []
    if height <= max_slice_height:
        res = driver.execute_cdp_cmd("Page.captureScreenshot", {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {
                "x": 0,
                "y": 0,
                "width": width,
                "height": height,
                "scale": 1,
            },
        })
        path = os.path.join(out_dir, f"{file_prefix}.png")
        with open(path, "wb") as f:
            f.write(base64.b64decode(res["data"]))
        saved_paths.append(path)
        return saved_paths

    cut_points = _collect_safe_cut_points(driver)
    y = 0
    part = 1
    min_step = max(int(max_slice_height * 0.45), 600)
    while y < height:
        target_bottom = min(y + max_slice_height, height)
        if target_bottom < height:
            # 优先在 [y + min_step, target_bottom] 区间找最靠下的题目边界作为切点
            cands = [pt for pt in cut_points if y + min_step <= pt <= target_bottom]
            if cands:
                cut_y = cands[-1]
                slice_h = cut_y - y
                next_y = max(cut_y - 16, y + min_step)
            else:
                slice_h = target_bottom - y
                next_y = max(target_bottom - overlap, y + min_step)
        else:
            slice_h = height - y
            next_y = height

        res = driver.execute_cdp_cmd("Page.captureScreenshot", {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {
                "x": 0,
                "y": y,
                "width": width,
                "height": slice_h,
                "scale": 1,
            },
        })
        path = os.path.join(out_dir, f"{file_prefix}_part{part}.png")
        with open(path, "wb") as f:
            f.write(base64.b64decode(res["data"]))
        saved_paths.append(path)
        if y + slice_h >= height or next_y >= height:
            break
        y = next_y
        part += 1

    return saved_paths


def _html_escape(text):
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _rel_md_path(target_path, base_dir):
    rel = os.path.relpath(target_path, base_dir).replace("\\", "/")
    return urllib.parse.quote(rel, safe="/:_-.")


def build_homework_markdown(hw_record, md_dir):
    """
    把单份作业的所有截图直接按顺序拼入 Markdown。
    """
    lines = [f"# {hw_record['name']}", ""]
    if hw_record.get("id"):
        lines.append(f"- 题集 ID：`{hw_record['id']}`")
    if hw_record.get("time_display"):
        lines.append(f"- 时间：{hw_record['time_display']}")
    if hw_record.get("url"):
        lines.append(f"- 原链接：{hw_record['url']}")
    images = hw_record.get("images", [])
    lines.append(f"- 截图页数：{len(images)}")
    lines.append("")

    for idx, img_path in enumerate(images, start=1):
        rel_url = _rel_md_path(img_path, md_dir)
        lines.append(f"![第 {idx} 页]({rel_url})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_combined_markdown(title, hw_records, md_dir):
    """
    把多份作业的截图汇总拼入一个总 Markdown。
    """
    lines = [f"# {title}", ""]
    lines.append(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 作业数量：{len(hw_records)}")
    lines.append(f"- 截图总计：{sum(len(h.get('images', [])) for h in hw_records)} 张")
    lines.append("")

    for hw_idx, hw in enumerate(hw_records, start=1):
        lines.append(f"## {hw_idx}. {hw['name']}")
        lines.append("")
        meta = []
        if hw.get("id"):
            meta.append(f"题集 ID：`{hw['id']}`")
        if hw.get("time_display"):
            meta.append(f"时间：{hw['time_display']}")
        if hw.get("url"):
            meta.append(f"[原链接]({hw['url']})")
        if meta:
            lines.append(" | ".join(meta))
            lines.append("")

        for img_idx, img_path in enumerate(hw.get("images", []), start=1):
            rel_url = _rel_md_path(img_path, md_dir)
            lines.append(f"![{hw['name']} - 第 {img_idx} 页]({rel_url})")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_pdf_from_records(driver, title, hw_records, pdf_path):
    """
    在临时新标签页中渲染截图 HTML 并通过 Chrome CDP Page.printToPDF 直接导出 PDF，
    完成后自动关闭临时标签页，不影响主标签页的 PTA 登录态。
    """
    pdf_dir = os.path.dirname(os.path.abspath(pdf_path))
    os.makedirs(pdf_dir, exist_ok=True)

    sections = []
    for hw_idx, hw in enumerate(hw_records):
        page_break = ' style="page-break-before: always;"' if hw_idx > 0 else ""
        meta_parts = []
        if hw.get("id"):
            meta_parts.append(f"ID: {_html_escape(hw['id'])}")
        if hw.get("time_display"):
            meta_parts.append(f"时间: {_html_escape(hw['time_display'])}")
        meta_html = f'<p class="meta">{" &nbsp;|&nbsp; ".join(meta_parts)}</p>' if meta_parts else ""

        imgs_html = []
        for img_path in hw.get("images", []):
            rel_url = _rel_md_path(img_path, pdf_dir)
            imgs_html.append(f'<div class="shot"><img src="{rel_url}" /></div>')

        sections.append(
            f'<section class="hw"{page_break}>'
            f'<h1>{_html_escape(hw["name"])}</h1>'
            f'{meta_html}'
            f'{"".join(imgs_html)}'
            f'</section>'
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{_html_escape(title)}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 8mm;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 0;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    color: #111;
    background: #fff;
  }}
  h1 {{
    font-size: 16pt;
    margin: 0 0 4px 0;
    padding-bottom: 4px;
    border-bottom: 1px solid #ddd;
  }}
  .meta {{
    font-size: 9pt;
    color: #555;
    margin: 0 0 8px 0;
  }}
  .shot {{
    margin: 0 0 6px 0;
    page-break-inside: avoid;
    break-inside: avoid;
    text-align: center;
  }}
  .shot img {{
    display: block;
    width: 100%;
    max-width: 100%;
    max-height: 268mm;
    height: auto;
    object-fit: contain;
    margin: 0 auto;
    border: 1px solid #eee;
  }}
</style>
</head>
<body>
{"".join(sections)}
</body>
</html>
"""

    tmp_html = os.path.join(pdf_dir, f"._tmp_print_{int(time.time() * 1000)}.html")
    with open(tmp_html, "w", encoding="utf-8") as f:
        f.write(html_doc)

    main_handle = driver.current_window_handle
    opened_new_tab = False
    try:
        driver.switch_to.new_window("tab")
        opened_new_tab = True
        file_url = "file:///" + urllib.parse.quote(tmp_html.replace("\\", "/"), safe="/:")
        driver.get(file_url)
        driver.execute_async_script("""
            var done = arguments[arguments.length - 1];
            var imgs = Array.from(document.images || []);
            var pending = imgs.filter(function(i) { return !i.complete; });
            var finish = function() { setTimeout(done, 250); };
            var timer = setTimeout(finish, 10000);
            Promise.all(pending.map(function(i) {
                return new Promise(function(res) {
                    i.addEventListener('load', res, { once: true });
                    i.addEventListener('error', res, { once: true });
                });
            })).then(function() {
                clearTimeout(timer);
                finish();
            });
        """)
        res = driver.execute_cdp_cmd("Page.printToPDF", {
            "printBackground": True,
            "preferCSSPageSize": True,
        })
        with open(pdf_path, "wb") as f:
            f.write(base64.b64decode(res["data"]))
    finally:
        if opened_new_tab:
            try:
                driver.close()
            except Exception:
                pass
            try:
                driver.switch_to.window(main_handle)
            except Exception:
                pass
        try:
            if os.path.exists(tmp_html):
                os.remove(tmp_html)
        except Exception:
            pass

    return pdf_path


def save_homework_md_and_pdf(driver, hw_record, run_dir, base_name):
    os.makedirs(run_dir, exist_ok=True)
    md_path = os.path.join(run_dir, f"{base_name}.md")
    pdf_path = os.path.join(run_dir, f"{base_name}.pdf")

    md_text = build_homework_markdown(hw_record, run_dir)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_text)

    if hw_record.get("images"):
        render_pdf_from_records(driver, hw_record["name"], [hw_record], pdf_path)
    else:
        pdf_path = ""

    return md_path, pdf_path


def screenshot_type_url(tid, url, hw_dir, seq_start):
    """
    打开指定题目页并截图保存到该作业目录。
    对于函数题（type/6）与编程题（type/7），会自动点进每道详情页逐题截长图。
    返回 (saved_files, next_seq)。
    """
    saved = []
    seq = seq_start

    time.sleep(my_time)
    web.get(url)
    _wait_exam_page_loaded()

    # 函数题 / 编程题列表页：逐题进入详情页截图
    if tid in ("6", "7") and "problemSetProblemId=" not in url:
        links = web.find_elements(By.XPATH, "//a[contains(@href,'problemSetProblemId=')]")
        detail_items = []
        seen_href = set()
        for a in links:
            href = a.get_attribute("href") or ""
            if not href or href in seen_href:
                continue
            seen_href.add(href)
            title = (a.text or "").strip()
            detail_items.append((title, href))

        if detail_items:
            for title, href in detail_items:
                try:
                    time.sleep(my_time)
                    web.get(href)
                    _wait_exam_page_loaded()
                    suffix = sanitize_filename(title, fallback="problem")[:40]
                    prefix = f"{seq:02d}_{suffix}"
                    paths = capture_full_page_screenshots(web, hw_dir, prefix)
                    saved.extend(paths)
                    seq += 1
                except Exception as e:
                    print(f"    截图失败（{href}）：{e}")
            return saved, seq

    # 普通题目页（判断/单选/多选/填空/程序填空，或编程题详情页）：直接整页长图
    paths = capture_full_page_screenshots(web, hw_dir, f"{seq:02d}")
    saved.extend(paths)
    seq += 1
    return saved, seq


def create_driver(chromedriver_path="", headless=False):
    chrome_options = Options()
    chrome_options.add_argument("--window-size=1440,960")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-software-rasterizer")
    if headless:
        chrome_options.add_argument("--headless=new")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)

    local_driver = os.path.join(BASE_DIR, "chromedriver.exe")
    driver_path = (chromedriver_path or "").strip()
    if not driver_path and os.path.exists(local_driver):
        driver_path = local_driver

    if driver_path:
        service = Service(driver_path)
        driver = webdriver.Chrome(service=service, options=chrome_options)
    else:
        driver = webdriver.Chrome(options=chrome_options)

    driver.implicitly_wait(5)
    driver.set_script_timeout(30)
    return driver


def main():
    global my_time, web

    for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
        os.environ.pop(k, None)

    cfg = load_config()
    my_time = float(cfg.get("request_interval", 2.0))
    manual_urls = [u.strip() for u in cfg.get("urls", []) if isinstance(u, str) and u.strip()]

    start_date_str = (cfg.get("start_date") or "").strip()
    end_date_str = (cfg.get("end_date") or "").strip()
    only_done = bool(cfg.get("only_done", True))
    keyword = (cfg.get("problem_set_keyword") or "").strip()

    if not manual_urls:
        print("=== 按时间范围一键整页截图模式（按作业分文件夹）===")
        if not start_date_str and not end_date_str:
            start_date_str = input("请输入开始日期（如 2025-01-01，直接回车表示不限）：").strip()
            end_date_str = input("请输入结束日期（如 2025-01-31，直接回车表示不限）：").strip()
        filter_start = parse_user_date(start_date_str, is_end=False)
        filter_end = parse_user_date(end_date_str, is_end=True)
        if filter_start and filter_end and filter_start > filter_end:
            raise ValueError(f"开始日期（{start_date_str}）不能晚于结束日期（{end_date_str}）")
        print(f"筛选时间范围：{start_date_str or '不限'} ~ {end_date_str or '不限'}（仅已做={only_done}，关键词='{keyword or '无'}'）")
    else:
        filter_start = filter_end = None
        print(f"=== 指定 URL 截图模式（共 {len(manual_urls)} 个链接）===")

    account = (cfg.get("account") or "").strip()
    password = (cfg.get("password") or "").strip()
    if not account:
        account = input("请输入 PTA 账号（直接回车则改为在浏览器中手动登录）：").strip()
    if account and not password:
        password = getpass.getpass("请输入 PTA 密码（输入时不显示字符）：").strip()

    screenshots_root = os.path.join(BASE_DIR, "screenshots")
    if manual_urls:
        run_folder_name = "manual_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    else:
        s_tag = (start_date_str or "all").replace("/", "-")
        e_tag = (end_date_str or "all").replace("/", "-")
        run_folder_name = f"{s_tag}_to_{e_tag}"
    run_dir = os.path.join(screenshots_root, run_folder_name)

    web = create_driver(cfg.get("chromedriver_path", ""))
    try:
        web.get(login_url)
        login_PTA(account, password)

        assets_root = os.path.join(run_dir, "assets")
        used_names = set()
        hw_records = []
        total_images = 0

        if manual_urls:
            grouped = {}
            for url in manual_urls:
                m_type = re.search(r"/type/(\d+)", url)
                tid = m_type.group(1) if m_type else "0"
                m_ps = re.search(r"/problem-sets/(\d+)", url)
                ps_id = m_ps.group(1) if m_ps else "manual"
                grouped.setdefault(ps_id, []).append((tid, url))

            for ps_id, pairs in grouped.items():
                base = sanitize_filename(f"作业_{ps_id}")
                hw_img_dir = os.path.join(assets_root, base)
                seq = 1
                hw_imgs = []
                for tid, url in pairs:
                    paths, seq = screenshot_type_url(tid, url, hw_img_dir, seq)
                    hw_imgs.extend(paths)

                hw_rec = {
                    "id": "" if ps_id == "manual" else ps_id,
                    "name": base,
                    "time_display": "",
                    "url": f"https://pintia.cn/problem-sets/{ps_id}/exam/problems" if ps_id != "manual" else "",
                    "images": hw_imgs,
                }
                md_path, pdf_path = save_homework_md_and_pdf(web, hw_rec, run_dir, base)
                hw_records.append(hw_rec)
                total_images += len(hw_imgs)
                print(f"  -> 已生成 MD：{md_path}")
                if pdf_path:
                    print(f"  -> 已生成 PDF：{pdf_path}")
        else:
            matched_sets = discover_problem_sets(
                filter_start=filter_start,
                filter_end=filter_end,
                only_done=only_done,
                keyword=keyword,
            )
            if not matched_sets:
                print("没有找到符合时间范围的已做作业，已结束。")
                return

            print(f"\n共匹配到 {len(matched_sets)} 份作业：")
            for i, ps in enumerate(matched_sets, start=1):
                t_disp = f"{format_dt(ps['matched_start'])} ~ {format_dt(ps['matched_end'])}"
                print(f"  {i}. [{ps['id']}] {ps['name']} ({t_disp})")

            for i, ps in enumerate(matched_sets, start=1):
                ps_id = ps["id"]
                ps_name = ps["name"]
                t_disp = f"{format_dt(ps['matched_start'])} ~ {format_dt(ps['matched_end'])}"
                print(f"\n[{i}/{len(matched_sets)}] 正在截图作业：{ps_name}（ID={ps_id}）")

                type_urls = discover_type_urls(ps_id)
                if not type_urls:
                    print("  未发现题目页面入口，跳过。")
                    continue

                base = sanitize_filename(ps_name, fallback=f"homework_{ps_id}")
                if base.lower() in used_names:
                    base = f"{base}_{ps_id}"
                used_names.add(base.lower())
                hw_img_dir = os.path.join(assets_root, base)

                seq = 1
                hw_imgs = []
                for tid, url in type_urls:
                    try:
                        paths, seq = screenshot_type_url(tid, url, hw_img_dir, seq)
                        hw_imgs.extend(paths)
                        print(f"  已截图：{url} -> {len(paths)} 张")
                    except Exception as e:
                        print(f"  截图失败（{url}）：{e}")

                hw_rec = {
                    "id": ps_id,
                    "name": ps_name,
                    "time_display": t_disp,
                    "url": f"https://pintia.cn/problem-sets/{ps_id}/exam/problems",
                    "images": hw_imgs,
                }
                md_path, pdf_path = save_homework_md_and_pdf(web, hw_rec, run_dir, base)
                hw_records.append(hw_rec)
                total_images += len(hw_imgs)
                print(f"  -> 作业完成（{len(hw_imgs)} 张截图）：")
                print(f"     MD : {md_path}")
                if pdf_path:
                    print(f"     PDF: {pdf_path}")

        # 多份作业时额外生成一份总合集 MD + PDF
        if len(hw_records) > 1 and total_images > 0:
            s_lbl = start_date_str or "不限"
            e_lbl = end_date_str or "不限"
            combo_title = f"PTA 作业合集（{s_lbl} ~ {e_lbl}）"
            combo_md = os.path.join(run_dir, "_全部作业合集.md")
            with open(combo_md, "w", encoding="utf-8") as f:
                f.write(build_combined_markdown(combo_title, hw_records, run_dir))
            print(f"\n已生成总合集 MD：{combo_md}")
            try:
                combo_pdf = os.path.join(run_dir, "_全部作业合集.pdf")
                render_pdf_from_records(web, combo_title, hw_records, combo_pdf)
                print(f"已生成总合集 PDF：{combo_pdf}")
            except Exception as e:
                print(f"总合集 PDF 生成失败（各单份作业 PDF 均已保存）：{e}")

        print("\n================ 全部处理完成 ================")
        print(f"导出作业数：{len(hw_records)}")
        print(f"总计截图数：{total_images}")
        print(f"保存目录：{run_dir}")
    except Exception:
        traceback.print_exc()
        raise
    finally:
        if web is not None:
            web.quit()


if __name__ == "__main__":
    main()
