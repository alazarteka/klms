"""The emulated KLMS (Moodle) site: every page and file the client reads."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from email.utils import formatdate
from html import escape
from urllib.parse import quote, unquote

import world
from wire import Response, as_json, html, redirect

SEOUL = timezone(timedelta(hours=9))
FIXTURE_SESSION = ("fixture-session", "fixtureSesskey")
MONTHS = ("January February March April May June July August September October November December").split()
WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def day(offset, hour=0, minute=0):
    today = datetime.now(SEOUL).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return today + timedelta(days=offset)


def english(at):
    clock = f"{at.hour % 12 or 12}:{at.minute:02d} {'PM' if at.hour >= 12 else 'AM'}"
    return f"{WEEKDAYS[at.weekday()]}, {at.day} {MONTHS[at.month - 1]} {at.year}, {clock}"


def korean(at):
    half = "오후" if at.hour >= 12 else "오전"
    return f"{at.year}년 {at.month}월 {at.day}일({'월화수목금토일'[at.weekday()]}요일) {half} {at.hour % 12 or 12}:{at.minute:02d}"


# ---- page chrome ----

def stylesheet():
    rules = (f"  .block-{n} .card-body .item-{n} > a:hover {{ color: #0f6cbf; margin: {n % 7}px 0 0 {n % 5}px; }}"
             for n in range(90))
    return "\n".join(rules)


def head(title, sesskey, origin):
    config = json.dumps({"wwwroot": origin, "sesskey": sesskey, "themerev": "1700000000", "language": "ko",
                         "sessiontimeout": "14400"}, separators=(",", ":"))
    return f"""<!DOCTYPE html>
<html dir="ltr" lang="ko" xml:lang="ko">
<head>
  <title>{escape(title)} | KLMS</title>
  <meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <link rel="stylesheet" type="text/css" href="{origin}/theme/styles.php/klass/1700000000/all" />
  <style>
{stylesheet()}
  </style>
  <script>
  //<![CDATA[
  var M = {{}}; M.yui = {{}};
  M.pageloadstarttime = new Date();
  M.cfg = {config};
  //]]>
  </script>
</head>
"""


def navigation(sesskey):
    items = ["Dashboard", "Site home", "Calendar", "Private files", "Messages", "Preferences", "Help &amp; Guides",
             "학사 안내", "이러닝 가이드", "Notifications"]
    links = "".join(f"""
      <li class="nav-item" data-key="n{n}">
        <a class="list-group-item list-group-item-action " href="#nav-{n}">
          <i class="icon fa fa-circle fa-fw " aria-hidden="true"></i>
          <span class="media-body">{name}</span>
        </a>
      </li>""" for n, name in enumerate(items * 2))
    return f"""<!-- region: navbar -->
<header role="banner" class="fixed-top navbar navbar-bootswatch navbar-expand moodle-has-zindex">
  <a href="/my/" class="navbar-brand"><span class="sitename">KLMS&nbsp;Emulator</span></a>
  <div class="usermenu"><span class="usertext">{world.STUDENT}</span>
    <a href="/login/logout.php?sesskey={sesskey}">Log out</a></div>
</header>
<nav class="list-group drawer"><ul class="list-unstyled">{links}
</ul></nav>
<noscript><div class="alert">JavaScript is disabled. 자바스크립트를 켜 주세요.</div></noscript>
"""


def footer():
    links = "".join(f'\n    <li><a href="#footer-{n}">Footer link {n}</a></li>' for n in range(12))
    return f"""<footer id="page-footer" class="py-3 bg-dark text-light">
  <div class="container"><ul class="footer-links">{links}
  </ul>
  <div class="logininfo">You are logged in as {world.STUDENT}</div>
  <p>Synthetic site for client testing &copy; 2026 &middot; 실제 데이터가 아닙니다.</p></div>
</footer>
<template id="toast-template"><div class="toast" role="alert"><p>{{{{message}}}}</p></div></template>
<script>
//<![CDATA[
require(['core/first'], function() {{ require(['theme_boost/loader', 'core/log']); }});
//]]>
</script>
</body>
</html>
"""


def page(request, state, title, main, body_id="page-site", classes="", status=200, heading=None, aside=""):
    sesskey = signed_in(request, state) or ""
    heading = f"<h1>{escape(heading or title)}</h1>"
    return html(head(title, sesskey, state.origin) + f"""<body id="{body_id}" class="format-site path-site chrome dir-ltr lang-ko {classes}">
<div id="page-wrapper">
{navigation(sesskey)}
<div id="page" class="container-fluid">
  <header id="page-header" class="row">
    <div class="page-context-header"><div class="page-header-headings">{heading}</div></div>
  </header>
  <div id="page-content" class="row">
    <div id="region-main-box" class="col-12">
      <section id="region-main">
        <div role="main"><span id="maincontent"></span>
{main}
        </div>
      </section>
    </div>
    {aside}
  </div>
</div>
</div>
""" + footer(), status)


def error_page(request, state, status, message):
    return page(request, state, "Error", f'<div class="alert alert-danger">{message}</div>', status=status)


# ---- sessions ----

def signed_in(request, state):
    """The sesskey of the request's session, or None."""
    cookie = request.cookies().get("MoodleSession")
    if cookie == FIXTURE_SESSION[0]:
        return FIXTURE_SESSION[1]
    session = state.sessions.get(cookie)
    return session and session["sesskey"]


def login_page(state, status=200):
    return html(head("Log in to the site", "", state.origin) + """<body id="page-login-index" class="pagelayout-login">
<div class="loginform">
  <form action="/login/index.php" method="post" id="login">
    <input type="hidden" name="logintoken" value="synthetic-login-token">
    <label for="username">Username</label><input type="text" name="username" id="username">
    <label for="password">Password</label><input type="password" name="password" id="password">
    <button type="submit" id="loginbtn">Log in</button>
  </form>
</div>
</body>
</html>
""", status)


# ---- dashboard and AJAX ----

def course_card(cid, title):
    return f"""
    <div class="card dashboard-card" data-region="course-content" data-course-id="{cid}">
      <div class="card-body">
        <a href="/course/view.php?id={cid}" class="aalink coursename">
          <span class="multiline">{escape(title)}</span>
        </a>
        <a href="/course/view.php?id={cid}" tabindex="-1" aria-hidden="true"><div class="card-img"></div></a>
        <div class="text-muted muted">2026&nbsp;Fall</div>
      </div>
    </div>"""


def dashboard(request, state):
    cards = "".join(course_card(cid, f"{c[0]}({c[1]})") for cid, c in world.COURSES.items())
    cards += "".join(course_card(cid, name) for cid, name in world.NOISE.items())
    events = [("HW2: Parser 🧩 is due", "assign", 202), ("SQL warm-up closes", "quiz", 321),
              ("과제 1: 프로세스 마감", "assign", 241)]
    upcoming = "".join(f"""
      <li class="list-group-item" data-region="event-list-item">
        <a href="/mod/{kind}/view.php?id={mid}" title="{escape(name)}">{escape(name)}</a>
        <small class="text-muted">Synthetic course</small>""" for name, kind, mid in events)
    main = f"""<!-- dashboard -->
  <form class="term-selector" method="get" action="/my/">
    <select name="year"><option value="2025">2025</option><option value="2026" selected="selected">2026</option></select>
    <select name="semester"><option value="1">Spring</option><option value="3" selected>Fall</option>
      <option value="4">Winter</option></select>
  </form>
  <div class="card-deck dashboard-card-deck">{cards}
  </div>
  <template id="course-card-template"><div class="card"><div class="placeholder"></div></div></template>
  <section class="block_timeline card" data-block="timeline">
    <h5>Timeline</h5>
    <ul class="list-group">{upcoming}
    </ul>
  </section>"""
    return page(request, state, "Dashboard", main, "page-my-index")


def ajax_error(message, code):
    return as_json([{"error": True, "exception": {"message": message, "errorcode": code}}])


def ajax(request, state):
    sesskey = signed_in(request, state)
    if sesskey is None:
        return ajax_error("Your session has timed out. Please log in again.", "servicerequireslogin")
    if request.arg("sesskey") != sesskey:
        return ajax_error("Your session has most likely timed out. Please log in again.", "invalidsesskey")
    call = json.loads(request.body)[0]
    method, args = call["methodname"], call["args"]
    if method == "core_session_time_remaining":
        return as_json([{"error": False, "data": {"userid": 7, "timeremaining": 7265}}])
    if method == "core_session_touch":
        return as_json([{"error": False, "data": True}])
    if method == "core_course_get_enrolled_courses_by_timeline_classification":
        return as_json([{"error": False, "data": enrolled_page(state, args["offset"], args["limit"])}])
    return ajax_error("Can't find data record in database table external_functions.", "invalidrecord")


def enrolled_page(state, offset, limit):
    rows = world.enrolled()[offset : offset + limit]
    courses = [{"id": cid, "fullname": name, "shortname": code, "summary": "<p>Synthetic</p>", "hidden": cid % 17 == 0,
                "viewurl": f"{state.origin}/course/view.php?id={cid}", "courseimage": "/theme/image.php/2026/1.png",
                "progress": cid % 100} for cid, name, code in rows]
    return {"courses": courses, "nextoffset": offset + len(courses)}


# ---- course page ----

def activity(state, kind, mid, title):
    if kind == "zoom":
        link = f'<a class="aalink" href="https://zoom.example.invalid/j/{mid}?pwd=synthetic">'
    elif kind == "coursefile":
        # The client only follows root-relative or https targets from onclick handlers.
        link = f'<div class="aalink" onclick="M.course.format.downloadFile(\'{file_path(mid)}\', \'file\')">'
    else:
        link = f'<a class="aalink" onclick="" href="{state.origin}/mod/{kind}/view.php?id={mid}">'
    closing = "</div>" if kind == "coursefile" else "</a>"
    hidden_name = '<span class="accesshide "> Forum</span>' if kind == "forum" else ""
    return f"""
        <li class="activity {kind} modtype_{kind} " id="module-{mid}">
          <div class="activityinstance">
            {link}
              <img src="/theme/image.php/klass/{kind}/1/icon" class="iconlarge activityicon" alt="" role="presentation">
              <span class="instancename">{escape(title)}{hidden_name}</span>
            {closing}
          </div>
          <span class="actions">&nbsp;</span>
        </li>"""


def section(state, week, items, korean_course):
    if week == 0:
        name = "강의 개요" if korean_course else "General"
    else:
        start = datetime(2026, 8, 31) + timedelta(weeks=week - 1)
        name = f"{week}주차" if korean_course else f"Week {week}"
        name += f" [{start.day} {MONTHS[start.month - 1]} - {(start + timedelta(days=6)).day}]"
    rows = "".join(activity(state, kind, mid, title) for kind, mid, title in items)
    return f"""
    <li id="section-{week}" class="section main clearfix" role="region">
      <div class="content">
        <h3 class="sectionname">{name}</h3>
        <div class="summary"><p><span style="color:#333"><span>This week&nbsp;&ndash; read before class 📚</span></span></div>
        <ul class="section img-text">{rows}
        </ul>
      </div>
    </li>"""


def week_picker(cid):
    links = "".join(f'\n      <a href="javascript:M.course.format.dayselect({n}, {cid}, 0)">'
                    f'{"All" if n == 0 else f"week {n}"}</a>' for n in range(7))
    return f'<div class="week-slider">{links}\n    </div>'


DECOYS = """
    <!-- <li class="activity modtype_quiz" id="module-9999"><a href="/mod/quiz/view.php?id=9999">old</a></li> -->
    <template id="activity-template">
      <ul><li class="activity modtype_assign" id="module-9998">
        <a href="/mod/assign/view.php?id=9998"><span class="instancename">Template decoy</span></a></li></ul>
    </template>
    <noscript><ul><li class="activity modtype_page" id="module-9997">
      <a href="/mod/page/view.php?id=9997"><span class="instancename">Noscript decoy</span></a></li></ul></noscript>"""


def course_page(request, state, cid):
    title, code, professors, course_format = world.COURSES[cid]
    sections = world.SECTIONS[cid]
    paged = course_format == "kaistweeks"
    if paged and request.arg("section") != "0":
        sections = [s for s in sections if s[0] in (0, *world.CURRENT_WEEKS)]
    body = "".join(section(state, week, items, cid == 104) for week, items in sections)
    teachers = "".join(f'\n        <a class="dropdown-toggle text-primary" href="#p{n}">{name}</a>'
                       for n, name in enumerate(professors))
    heading = f"{title}({code})"
    main = f"""<a class="h1 mr-auto" href="/course/view.php?id={cid}">{heading}</a>
  <div class="d-flex courseinfo">
    <div class="border-left py-2">Professors
      <div class="dropdown">{teachers}
      </div>
    </div>
    <div class="border-left py-2">Students <span>87</span></div>
  </div>
  {week_picker(cid) if paged else ""}
  <div class="course-content">{DECOYS}
    <ul class="{course_format}">{body}
    </ul>
  </div>"""
    return page(request, state, f"Course: {title}", main, f"page-course-view-{course_format}", f"course-{cid}",
                heading=heading)


def broken_course_page(request, state, cid, kind):
    content = "<p>The course format could not be rendered.</p>"
    if kind == "malformed":
        content = """<div class="course-content"><div class="module" data-cmid="7">
      <a href="/mod/assign/view.php?id=7">Essay</a></div></div>"""
    return page(request, state, "Course", content, "page-course-view-topics", f"course-{cid}",
                heading="Broken Course(ZZ.000_2026_3)")


# ---- coursework ----

def table(headers, rows, extra="", cell_end=""):
    """A generaltable with no <tbody>; `cell_end` "" leaves cells unclosed."""
    heads = "".join(f'<th class="header">{h}</th>' for h in headers)
    body = "".join("\n    <tr>" + "".join(f"\n      <td class=\"cell c{n}\">{c}{cell_end}" for n, c in enumerate(row))
                   for row in rows)
    return f'<table class="generaltable {extra}">\n    <tr>{heads}</tr>{body}\n  </table>'


def module_link(kind, mid, title):
    return f'<a href="view.php?id={mid}">{escape(title)}</a>'


def coursework_index(request, state, cid, kind):
    korean_course = cid == 104
    data = world.ASSIGNMENTS if kind == "assign" else world.QUIZZES
    rows = []
    for mid, (course, module_kind, week, title) in world.modules().items():
        if course != cid or module_kind != kind:
            continue
        offset, hour, minute, status = data[mid]
        at = day(offset, hour, minute)
        label, when = (f"{week}주차", korean(at)) if korean_course else (f"Week {week}", english(at))
        rows.append([label, module_link(kind, mid, title), when, status])
    if kind == "assign":
        headers = ["주차(토픽)", "제목", "마감 일시", "제출"] if korean_course else ["Week", "Name", "Due date", "Submit"]
        name, empty = "Assignments", "이 강좌에는 과제물들이(가) 없습니다"
    else:
        headers = ["주차", "제목", "퀴즈종료", "성적"] if korean_course else ["Week", "Name", "Quiz closes", "Grade"]
        name, empty = "Quizzes", "There are no quizzes in this course"
    if rows:
        divider = ['<div class="tabledivider"></div>']
        content = table(headers, rows[:1] + [divider] + rows[1:])
    else:
        content = f'<div class="box generalbox"><p>{empty}.</p></div>'
    return page(request, state, name, content, f"page-mod-{kind}-index", f"path-mod-{kind} course-{cid}")


def broken_index(request, state, kind, problem):
    date_header = "Due date" if kind == "assign" else "Quiz closes"
    if problem == "noregion":
        content = "<p>Site maintenance.</p>"
    elif kind == "assign":
        content = table(["Week", "Name", "Name", date_header], [["1", "Work", "Work", "soon"]])
    else:
        content = table(["Week", "Name", date_header], [["1", "Quiz without a link", "soon"]])
    return page(request, state, "Index", content, f"page-mod-{kind}-index")


def grades(request, state, cid):
    if cid == 104:
        headers = ["성적 항목", "성적", "범위", "백분율", "피드백"]
        rows = [["과제 1", "18.00", "0&ndash;20", "90.00 %", "잘했습니다"], ["퀴즈 1", "-", "0&ndash;10", "-", "&nbsp;"]]
    else:
        headers = ["Grade item", "Calculated weight", "Grade", "Range", "Percentage", "Feedback",
                   "Contribution to course total"]
        rows = [["HW1: Lexer", "20.00 %", "95.00", "0&ndash;100", "95.00 %", "<p><b>Nice <i>work</b></i>", "19.00 %"],
                ["Quiz 1", "5.00 %", "9.50", "0&ndash;10", "95.00 %", "", "4.75 %"],
                ["Midterm 시험", "30.00 %", "-", "0&ndash;100", "-", "-", "-"],
                ["Course total", "-", "23.75", "0&ndash;100", "23.75 %", "", "-"]]
    title = world.COURSES[cid][0]
    content = f'<h2>User report - {world.STUDENT}</h2>\n  ' + table(headers, rows, "user-grade")
    return page(request, state, f"{title}: User report", content, "page-grade-report-user-index", f"course-{cid}")


def attendance(request, state, cid):
    korean_course = cid == 104
    headers = ["주차", "날짜", "출석", "결석", "지각"] if korean_course else ["Week", "Date", "Attended", "Absent", "Late"]
    rows = []
    for week in range(1, 7):
        at = day(-7 * (7 - week))
        rows.append([str(week), f"{at:%Y-%m-%d}", "○" if week != 4 else "&nbsp;", "✕" if week == 4 else "", "-"])
    summary = '<table class="attendance-summary"><tr><th>Summary</th></tr><tr><td>5 / 6</td></tr></table>'
    content = summary + table(headers, rows, "attendance", cell_end="</td>")
    return page(request, state, "Attendance", content, "page-local-lmsattendance-index", f"course-{cid}")


# ---- module detail pages ----

def module_page(request, state, mid):
    cid, kind, week, title = world.modules()[mid]
    extra = ""
    if kind == "assign":
        offset, hour, minute, status = world.ASSIGNMENTS[mid]
        extra = f"""<div class="submissionstatustable"><h3>Submission status</h3>
    <table class="generaltable"><tr><td>Submission status<td>{status}
      <tr><td>Due date<td>{english(day(offset, hour, minute))}</table></div>
  <p><a href="/pluginfile.php/{40000 + mid}/mod_assign/introattachment/0/spec.txt?forcedownload=1">spec.txt</a></p>
  <form method="get" action="view.php"><input type="hidden" name="id" value="{mid}"><button>Add submission</button></form>"""
    elif kind == "quiz":
        offset, hour, minute, _ = world.QUIZZES[mid]
        extra = f"""<div class="box quizinfo"><p>Attempts allowed: 1</p>
    <p>This quiz will close on {english(day(offset, hour, minute))}</p><p>Time limit: 20&nbsp;mins</p></div>"""
    elif kind == "folder":
        extra = "".join(f'<div class="fp-filename-icon"><a href="/pluginfile.php/{40000 + mid}/mod_folder/content/0/'
                        f'{name}">{name}</a></div>' for name in ("lexer.txt", "parser.txt"))
    elif kind == "resource":
        extra = f'<p class="resourceworkaround">Click <a href="{file_path(mid)}">{world.FILES[mid][1]}</a> to view.</p>'
    main = f"""<div class="box generalbox" id="intro">
    <div class="no-overflow"><p>{escape(title)} &mdash; synthetic description.<p><b><span lang="ko">읽고 오세요.</span></b>
    <ul><li>First point<li>Second&nbsp;point ✅</ul>
    <a href="mailto:ta@example.test?subject=Question">Mail the TA</a>
    <a href="https://docs.example.invalid/guide?token=synthetic">External guide</a></div>
  </div>
  {extra}"""
    return page(request, state, title, main, f"page-mod-{kind}-view", f"path-mod path-mod-{kind} cmid-{mid} course-{cid}")


def broken_module_page(request, state, kind, mid, problem):
    shown = mid + 1 if problem == "malformed" else mid
    body_id, classes = f"page-mod-{kind}-view", f"path-mod-{kind} cmid-{shown}"
    if problem != "noregion":
        return page(request, state, "Another activity", "<p>Content</p>", body_id, classes)
    return html(head("Maintenance", "", state.origin)
                + f'<body id="{body_id}" class="{classes}">\n<div class="maintenance">Back soon.</div>\n</body>\n</html>\n')


# ---- boards ----

def board_page(request, state, board):
    posts = world.BOARDS[board]
    size = world.PAGE_SIZE.get(board, 20)
    number = int(request.arg("page", "1"))
    rows = []
    for n, (post, title, age, files) in enumerate(posts[(number - 1) * size : number * size]):
        link = f"/mod/courseboard/article.php?id={board}&amp;bwid={post}"
        clip = f'<a href="{link}"><i class="fa fa-paperclip"></i></a>' if files else "&nbsp;"
        rows.append([str(len(posts) - n), f'<a href="{link}">{escape(title)}</a>', clip, "Teaching&nbsp;staff",
                     f"{day(-age):%Y-%m-%d}", str(10 + n)])
    more = ""
    if number * size < len(posts):
        more = f"""<ul class="pagination"><li class="page-item active">{number}</li>
    <li class="page-item next"><a href="/mod/courseboard/view.php?id={board}&amp;page={number + 1}" rel="next">Next &raquo;</a></li></ul>"""
    content = f"""<div class="courseboard">
  {table(["No", "Title", "File", "Writer", "Date", "Views"], rows, "board-list")}
  {more}
  </div>"""
    title = world.modules()[board][3]
    return page(request, state, title, content, "page-mod-courseboard-view", f"path-mod-courseboard cmid-{board}")


def broken_board(request, state, problem):
    content = "<p>The board is being migrated.</p>"
    if problem == "malformed":
        content = table(["Title"], [['<a href="/mod/courseboard/article.php?id=907&amp;bwid=oops">Broken</a>']])
    return page(request, state, "Board", content, "page-mod-courseboard-view")


WYSIWYG = """<p class="MsoNormal"><span style="font-family:'맑은 고딕'"><span lang="EN-US">Dear all,</span></span><o:p></o:p>
<p><b><p>Please note the following:</b></p>
<ul><li>Bring your <span><span style="color:red">student ID</span></span><li>노트북은&nbsp;&nbsp;가져오지 마세요 🙅<li>Seat map is attached</ul>
<table border="1"><tr><td>Time<td>09:00&ndash;11:45<tr><td>Room<td>E3-1 #1501 &amp; #1502</table>
<!-- StartFragment --><div><font size="2">Slides: <a href="https://drive.example.invalid/view?sig=synthetic">link</a></font></div>
<p>&nbsp;<p>감사합니다.<br>조교 드림 &lt;ta@example.test&gt;"""


def article_page(request, state, board, post):
    found = next((p for p in world.BOARDS.get(board, []) if p[0] == post), None)
    if found is None:
        return error_page(request, state, 404, "Can't find data record in database table courseboard_article.")
    _, title, age, files = found
    attachments = "".join(f'<li><a href="/pluginfile.php/{50000 + post}/mod_courseboard/attachment/{post}/'
                          f'{quote(name)}?forcedownload=1">{name}</a>' for name in files)
    content = f"""<div class="courseboard_view">
    <div class="subject"><h3>{escape(title)}</h3></div>
    <div class="info"><div class="writer">Teaching&nbsp;staff</div><div class="date">{day(-age):%Y-%m-%d} 09:30</div>
      <div class="hit">Views : 42</div></div>
    <div class="info"><div class="file">Attachments</div><div class="files"><ul class="files">{attachments}</ul></div></div>
    <div class="content">{WYSIWYG}</div>
    <div class="pre_next"><a href="/mod/courseboard/article.php?id={board}&amp;bwid={post + 1}">Next post</a></div>
    <div class="button_area"><a href="/mod/courseboard/view.php?id={board}">List</a></div>
  </div>"""
    return page(request, state, "Board", content, "page-mod-courseboard-article", f"path-mod-courseboard cmid-{board}")


# ---- calendar ----

def event(kind, mid, cid, title, at, label):
    """`label` None: undated. A timestamp link is omitted for relative-text-only events (`at` None)."""
    action = f"/mod/{kind}/view.php?id={mid}" if kind != "event" else f"/calendar/event.php?id={mid}"
    component = f' data-event-component="mod_{kind}"' if kind != "event" else ""
    if label is None:
        when = '<i class="icon fa fa-clock-o"></i>'
    elif at is None:
        when = f"{label}"
    else:
        when = f'<a href="/calendar/view.php?view=day&amp;time={int(at.timestamp())}">{label}</a>, {at:%H:%M}'
    course = ""
    if cid in world.COURSES:
        course = f'<div class="row"><div class="col-11"><a href="/course/view.php?id={cid}">{escape(world.COURSES[cid][0])}</a></div></div>'
    return f"""
  <div class="event mt-3" data-event-id="{mid}0{cid}" data-course-id="{cid}"{component} data-type="event">
    <div class="card rounded">
      <div class="box card-header clearfix"><h3 class="name d-inline-block">{escape(title)}</h3></div>
      <div class="description card-body">
        <div class="row"><div class="col-11">{when}</div></div>
        <div class="row"><div class="description-content col-11"><p>Details&nbsp;inside. <a href="/mod/page/view.php?id=551">Rubric</a></div></div>
        {course}
      </div>
      <div class="card-footer text-right"><a href="{action}&amp;action=view">Go to activity</a></div>
    </div>
  </div>"""


def date_label(at, offset):
    if offset in (0, 1):
        return ("Today", "Tomorrow")[offset]
    return f"{WEEKDAYS[at.weekday()]}, {at.day} {MONTHS[at.month - 1]}"


def calendar(request, state):
    timed = [("assign", 202, 101, "HW2: Parser 🧩 is due", 0, 23, 59),
             ("quiz", 321, 102, "SQL warm-up closes", 1, 12, 5),
             ("assign", 221, 102, "Project proposal is due", 3, 17, 30),
             ("quiz", 302, 101, "Quiz 2: LR parsing closes", 3, 10, 30),
             ("assign", 203, 101, "HW3: Type checker is due", 20, 18, 0)]
    cards = [event(kind, mid, cid, title, day(off, h, m), date_label(day(off, h, m), off))
             for kind, mid, cid, title, off, h, m in timed]
    cards.append(event("assign", 241, 104, "과제 1: 프로세스 마감", None, "내일, 23:50"))
    cards.append(event("event", 88, 1, "Department seminar & lunch", day(0, 12, 0), "Today"))
    cards.append(event("quiz", 341, 104, "퀴즈 1 (no close date)", None, None))
    content = f'<div class="calendarwrapper" data-view="upcoming">{"".join(cards)}\n  </div>'
    return page(request, state, "Calendar: Upcoming events", content, "page-calendar-view")


# ---- files ----

def file_path(mid):
    context, name = world.FILES[mid]
    return f"/pluginfile.php/{context}/mod_resource/content/0/{quote(name)}"


def pdf(size, seed):
    blocks = (hashlib.sha256(f"{seed}:{n}".encode()).digest() for n in range(size // 32))
    return b"%PDF-1.7\n" + b"".join(blocks) + b"\n%%EOF\n"


def file_content(name):
    """(content type, bytes) for a file name; deterministic."""
    if name == "schema.json":
        return "application/json", json.dumps({"table": "students", "token": "synthetic-token", "rows": 3,
                                               "link": "https://example.invalid/?sesskey=synthetic"}).encode()
    if name.endswith(".pdf"):
        return "application/pdf", pdf(300_000 if name == "lecture01.pdf" else 2_000, name)
    if name.endswith(".csv"):
        return "text/csv", "".join(f"{n},row-{n},값\n" for n in range(2000)).encode()
    return "text/plain; charset=utf-8", f"Synthetic file {name}\n가나다 abc\n".encode()


def pluginfile(request):
    name = unquote(request.path.rsplit("/", 1)[-1])
    content_type, body = file_content(name)
    etag = f'"{hashlib.sha1(body).hexdigest()}"'
    disposition = "attachment" if request.arg("forcedownload") == "1" else "inline"
    headers = [("ETag", etag), ("Last-Modified", formatdate(1_767_225_600, usegmt=True)),
               ("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(name)}")]
    if request.headers.get("if-none-match") == etag:
        return Response(b"", 304, content_type, headers)
    response = Response(body, 200, content_type, headers)
    response.chunked = name == "dataset.csv"
    if name == "truncated.bin":
        response.declared_length = len(body) + 500
    return response


def resource_view(request, state, mid):
    if mid == 507:  # "embedded" display: a page instead of a redirect
        return module_page(request, state, mid)
    return redirect(file_path(mid))


# ---- routing ----

def bad_response(request, state, problem, number):
    """The bad cases that do not depend on which page was asked for; None otherwise."""
    if problem == "forbidden":
        return redirect(f"/enrol/index.php?id={number}")
    if problem == "missing":
        return error_page(request, state, 404, "Can't find data record in database table course_modules.")
    if problem == "error":
        return error_page(request, state, 500, "Error reading from database")
    if problem == "foreign":
        return redirect(f"http://127.0.0.2:1{request.path}?id={number}")
    if problem == "moved":
        kept = "".join(f"&{k}={quote(v)}" for k, v in request.query if k != "id")
        return redirect(f"{request.path}?id=101{kept}")
    if problem == "huge":
        filler = "<p>padding padding padding padding padding padding padding padding</p>\n" * 130_000
        return page(request, state, "Huge", filler)
    if problem == "login":
        return login_page(state)
    return None


def broken(request, state, number, problem):
    """A page that answers 200 but no longer has the expected shape."""
    path = request.path
    if path == "/course/view.php":
        return broken_course_page(request, state, number, problem)
    if path in ("/mod/assign/index.php", "/mod/quiz/index.php"):
        return broken_index(request, state, path.split("/")[2], problem)
    if path == "/mod/courseboard/view.php":
        return broken_board(request, state, problem)
    if path == "/mod/courseboard/article.php":
        content = '<div class="courseboard_view"><div class="subject"><h3>Title only</h3></div></div>'
        return page(request, state, "Board", content if problem == "malformed" else "<p>Moved.</p>")
    if path.startswith("/mod/"):
        return broken_module_page(request, state, path.split("/")[2], number, problem)
    return page(request, state, "Report", "<p>The report is not available right now.</p>")


COURSE_PAGES = {
    "/course/view.php": course_page,
    "/grade/report/user/index.php": grades,
    "/local/lmsattendance/index.php": attendance,
}


def content(request, state):
    """A signed-in GET of a content path; None when the path is not ours."""
    path = request.path
    if path == "/my/":
        return dashboard(request, state)
    if path == "/calendar/view.php":
        return calendar(request, state)
    if path.startswith("/pluginfile.php/"):
        return pluginfile(request)
    if path == "/enrol/index.php":
        return page(request, state, "Enrolment options", "<p>You cannot enrol yourself in this course.</p>")
    is_module = path.startswith("/mod/") and path.endswith(("/view.php", "/index.php", "/article.php"))
    if not is_module and path not in COURSE_PAGES:
        return None
    ids = [int(v) for v in (request.arg("bwid"), request.arg("id")) if v and v.isdigit()]
    number = next((i for i in ids if i in world.BAD), ids[-1] if ids else 0)
    if problem := world.BAD.get(number):
        return bad_response(request, state, problem, number) or broken(request, state, number, problem)
    return good(request, state, number) or error_page(request, state, 404, "Invalid course module ID")


def good(request, state, number):
    path = request.path
    if path in COURSE_PAGES:
        return COURSE_PAGES[path](request, state, number) if number in world.COURSES else None
    _, _, kind, script = path.split("/")
    if script == "index.php":
        if kind in ("assign", "quiz") and number in world.COURSES:
            return coursework_index(request, state, number, kind)
        return None
    if script == "article.php":
        post = request.arg("bwid", "")
        return article_page(request, state, number, int(post)) if post.isdigit() else None
    if kind == "resource" and number == 912:
        return redirect(file_path(912))
    module = world.modules().get(number)
    if module is None or module[1] != kind:
        return None
    if kind == "courseboard":
        return board_page(request, state, number)
    if kind == "resource":
        return resource_view(request, state, number)
    return module_page(request, state, number)


def handle(request, state):
    if request.path == "/lib/ajax/service.php" and request.method == "POST":
        return ajax(request, state)
    if request.path == "/login/index.php" and request.method in ("GET", "HEAD"):
        return login_page(state)
    if request.method not in ("GET", "HEAD"):
        return None
    ours = request.path.startswith(("/my/", "/mod/", "/pluginfile.php/", "/course/", "/calendar/", "/grade/",
                                    "/local/", "/enrol/"))
    if ours and signed_in(request, state) is None:
        return redirect("/login/index.php")
    return content(request, state)
