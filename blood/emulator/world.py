"""Synthetic data behind the emulated KLMS. Every name, id and text here is made up.

GOOD IDS
  courses   101 Compilers (paged weeks; `&section=0` shows weeks 1-6), 102 Database Systems,
            103 Data Structures, 104 운영체제 (Korean labels), 105 Advanced Compilers,
            106 Quiet Seminar (empty lists). Dashboard also has noise cards 1 and 2.
            1001-1124 are past courses, visible only through the enrolled-course AJAX
            (1001-1005 have no term in their code).
  assign    201 202 203 (101), 221 (102), 241 242 (104), 251 (105)
  quiz      301 302 (101), 321 (102), 341 (104)
  boards    601 notices with a second page (101), 602 Q&A (101), 603 공지사항 (102),
            604 공지사항 (104); posts are board-post:601:9001 and so on (see BOARDS)
  files     501 PDF ~300 KB, 502 Korean filename, 503 text, 504 chunked, 507 shown as a page
            instead of redirecting, 511 coursefile, 521 JSON (102)
  others    551 page, 561 folder, 701 url, 801 zoom, 851 vod, 861 lti, 871 panopto,
            881 panoptocourseembed

BAD IDS (as a course, module, file or post id)
  903  forbidden: redirect to /enrol/index.php
  904  missing: 404
  905  server error: 500
  906  page without its main region
  907  duplicated columns, unknown activity markup, unusable rows
  908  redirect to another origin
  909  redirect that changes the id
  910  HTML response over 8 MiB
  911  login page with status 200
  912  file 912 only: Content-Length larger than the body
"""

BAD = {903: "forbidden", 904: "missing", 905: "error", 906: "noregion", 907: "malformed",
       908: "foreign", 909: "moved", 910: "huge", 911: "login"}

STUDENT = "Sample Student"

# id: (title, code, professors, page format)
COURSES = {
    101: ("Compilers", "CS.420_2026_3", ["Prof. Ada Example", "Prof. Bo Sample"], "kaistweeks"),
    102: ("Database Systems", "CS.360_2026_3", ["Prof. Cy Placeholder"], "topics"),
    103: ("Data Structures", "CS.206_2026_3", ["Prof. Dee Mock"], "topics"),
    104: ("운영체제", "CS.330_2026_3", ["홍길동"], "topics"),
    105: ("Advanced Compilers", "CS.520_2026_3", ["Prof. Ada Example"], "topics"),
    106: ("Quiet Seminar", "HSS.101_2026_3", [], "topics"),
}
NOISE = {1: "Exam Bank", 2: "How to use KLMS"}
CURRENT_WEEKS = (5, 6)  # what the default page of the paged course shows


def past_courses():
    """124 older enrolments, so that a client has to page past 100."""
    rows = [(1001, "Laboratory Safety Training", "SAFETY"), (1002, "Research Ethics & Integrity", "ETHICS_2024"),
            (1003, "Campus Orientation", "ORIENT_2024_20"), (1004, "Library Skills 안내", "LIB"),
            (1005, "Writing Clinic", "WRITE_24_1")]
    subjects = ["Algorithms", "Linear Algebra", "Probability", "Signals", "회로이론", "Networks",
                "Graphics", "Statistics", "경제학원론", "Robotics", "Logic", "Writing"]
    for n in range(119):
        year, semester = 2019 + n % 7, 1 + n % 4
        rows.append((1006 + n, f"{subjects[n % len(subjects)]} {n + 1:03d}", f"XX.{100 + n}_{year}_{semester}"))
    return rows


def enrolled():
    current = [(cid, c[0], c[1]) for cid, c in COURSES.items()]
    return sorted(current + past_courses(), key=lambda row: row[1].lower())


# course: [(week, [(kind, id, title)])]; week 0 is the general section
SECTIONS = {
    101: [
        (0, [("courseboard", 601, "Course Notices"), ("courseboard", 602, "Q&A Board"),
             ("url", 701, "Syllabus & policies"), ("zoom", 801, "Zoom office hours")]),
        (1, [("resource", 501, "Lecture 01 slides"), ("page", 551, "Reading guide")]),
        (2, [("folder", 561, "Sample code"), ("assign", 201, "HW1: Lexer"), ("quiz", 301, "Quiz 1: Regular languages")]),
        (3, [("coursefile", 511, "Grammar handout"), ("resource", 502, "3주차 강의 노트"), ("vod", 851, "Lecture 03 recording")]),
        (4, [("resource", 503, "Parser notes (text)"), ("lti", 861, "External lab tool"), ("panopto", 871, "Panopto: Lecture 04")]),
        (5, [("resource", 504, "Streaming dataset"), ("assign", 202, "HW2: Parser 🧩"),
             ("panoptocourseembed", 881, "Embedded recording 05")]),
        (6, [("quiz", 302, "Quiz 2: LR parsing"), ("assign", 203, "HW3: Type checker"), ("resource", 507, "Reference manual")]),
    ],
    102: [
        (0, [("courseboard", 603, "공지사항 Notices")]),
        (1, [("resource", 521, "Schema export"), ("assign", 221, "Project proposal"), ("quiz", 321, "SQL warm-up")]),
    ],
    103: [(1, [("page", 552, "Welcome"), ("vod", 852, "Orientation video")])],
    104: [
        (0, [("courseboard", 604, "공지사항")]),
        (1, [("resource", 541, "1주차 강의자료"), ("assign", 241, "과제 1: 프로세스")]),
        (2, [("assign", 242, "과제 2: 스케줄러"), ("quiz", 341, "퀴즈 1"), ("url", 702, "참고 링크")]),
    ],
    105: [(1, [("assign", 251, "Paper critique"), ("resource", 555, "Reading list")])],
    106: [(0, [("forum", 590, "Seminar lounge")])],
}


def modules():
    """id -> (course, kind, week, title)"""
    return {mid: (cid, kind, week, title) for cid, sections in SECTIONS.items()
            for week, items in sections for kind, mid, title in items}


# id: (due offset in days, hour, minute, submission status)
ASSIGNMENTS = {
    201: (-20, 23, 59, "Submitted for grading"), 202: (0, 23, 59, "No submission"), 203: (20, 18, 0, "-"),
    221: (3, 17, 30, "Draft (not submitted)"), 241: (1, 23, 50, "제출물 없음"), 242: (12, 9, 5, "제출 완료"),
    251: (9, 12, 0, "No submission"),
}
# id: (close offset, hour, minute, grade)
QUIZZES = {301: (-7, 23, 59, "9.50"), 302: (3, 10, 30, "-"), 321: (1, 12, 5, "7.00"), 341: (5, 14, 5, "-")}

# id: (pluginfile context, file name)
FILES = {
    501: (40501, "lecture01.pdf"), 502: (40502, "강의 노트 3주차.pdf"), 503: (40503, "parser-notes.txt"),
    504: (40504, "dataset.csv"), 507: (40507, "manual.pdf"), 511: (40511, "grammar.pdf"),
    521: (40521, "schema.json"), 541: (40541, "week1.pdf"), 555: (40555, "reading.txt"),
    912: (40912, "truncated.bin"),
}

BOARDS = {
    # id: [(post, title, age in days, attachments)]; 601 is split over two pages
    601: [(9001, "Midterm schedule & room", 1, ["seating.txt"]), (9002, "HW2 released 🎉", 3, []),
          (9003, "<b>Office</b> hours moved", 6, ["hours.txt", "지도.txt"]), (9004, "Welcome", 40, [])],
    602: [(9101, "Is recursion allowed?", 2, [])],
    603: [(9201, "프로젝트 팀 구성 안내", 4, ["team.txt"]), (9202, "No class on Friday", 11, [])],
    604: [(9301, "중간고사 안내", 2, ["범위.txt"]), (9302, "수업 자료 업로드", 9, [])],
}
PAGE_SIZE = {601: 3}
