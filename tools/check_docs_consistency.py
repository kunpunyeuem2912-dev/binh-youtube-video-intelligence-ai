#!/usr/bin/env python3
"""Kiểm tra tính nhất quán giữa các tài liệu Phase 0.

Chạy: python3 tools/check_docs_consistency.py
Exit code 0 = tất cả kiểm tra xanh, 1 = có lỗi.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ARCH = ROOT / "SYSTEM_ARCHITECTURE.md"
DB = ROOT / "DATABASE_SCHEMA.md"
API = ROOT / "API_SPECIFICATION.md"
SEC = ROOT / "SECURITY_PLAN.md"
PLAN = ROOT / "DEVELOPMENT_PLAN.md"
TRACKER = ROOT / "TASK_TRACKER.md"
README = ROOT / "README.md"
ENV = ROOT / ".env.example"
AGENTS_MD = ROOT / "AGENTS.md"
OPS = ROOT / "OPERATIONS_CHECKLIST.md"

REQUIRED_DOCS = [ARCH, DB, API, SEC, PLAN, TRACKER, README, ENV, AGENTS_MD, OPS]

EP_ID = re.compile(r"\b[A-Z]{3,4}-\d{2}\b")
ENV_KEY = re.compile(r"^([A-Z][A-Z0-9_]*)=", re.MULTILINE)
BACKTICK = re.compile(r"`([^`]+)`")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
VALID_METHODS = {"GET", "POST", "PATCH", "PUT", "DELETE"}
VALID_AUTH = {"public", "access", "refresh_cookie", "owner_admin", "admin"}
VALID_STATUS = {"todo", "in_progress", "done", "blocked"}
EXPECTED_TABLES = 22
EXPECTED_ENDPOINTS = 51

failures: list[str] = []
checks = 0


def check(condition: bool, message: str) -> None:
    global checks
    checks += 1
    if not condition:
        failures.append(message)


def inline_text(path: Path) -> str:
    """Bỏ fenced code block để không nhầm ``` với code span."""
    return FENCE.sub("", path.read_text(encoding="utf-8"))


def clean(cell: str) -> str:
    return re.sub(r"[`*]", "", cell).strip()


def cells(line: str) -> list[str]:
    body = line.strip().strip("|")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", body)]


def tables(path: Path) -> list[dict]:
    """Trả về mọi bảng markdown trong file: {'header': [...], 'rows': [[...]]}."""
    lines = path.read_text(encoding="utf-8").splitlines()
    result: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i].lstrip()
        if line.startswith("|") and i + 1 < len(lines):
            sep = lines[i + 1].strip()
            if (
                sep.startswith("|")
                and set(sep.replace("|", "").replace("-", "").replace(":", "").strip()) == set()
            ):
                header = cells(lines[i])
                rows = []
                i += 2
                while i < len(lines) and lines[i].lstrip().startswith("|"):
                    rows.append(cells(lines[i]))
                    i += 1
                result.append({"header": header, "rows": rows})
                continue
        i += 1
    return result


def find_table(tabs: list[dict], *required: str) -> dict | None:
    for tab in tabs:
        header = " ".join(tab["header"]).lower()
        if all(req.lower() in header for req in required):
            return tab
    return None


def col(tab: dict, name: str) -> int:
    for idx, header in enumerate(tab["header"]):
        if name.lower() in header.lower():
            return idx
    raise KeyError(f"Không tìm thấy cột '{name}' trong {tab['header']}")


# ---------------------------------------------------------------- 1. tài liệu tồn tại
def check_docs_exist() -> None:
    for doc in REQUIRED_DOCS:
        check(doc.exists(), f"Thiếu tài liệu: {doc.relative_to(ROOT)}")
        if doc.exists():
            check(
                len(doc.read_text(encoding="utf-8").strip()) > 200,
                f"Tài liệu quá ngắn: {doc.relative_to(ROOT)}",
            )


# ---------------------------------------------------------------- 2. agent nhất quán
def load_agent_keys() -> tuple[set[str], dict[str, str]]:
    arch_tab = find_table(tables(ARCH), "Agent key", "Tên tiếng Việt")
    if arch_tab is None:
        failures.append("SYSTEM_ARCHITECTURE.md: không tìm thấy bảng danh sách agent")
        return set(), {}
    key_col = col(arch_tab, "Agent key")
    phase_col = col(arch_tab, "Phase")
    phases: dict[str, str] = {}
    for row in arch_tab["rows"]:
        key = clean(row[key_col])
        phases[key] = clean(row[phase_col])
    return set(phases), phases


def check_agents() -> None:
    keys, phases = load_agent_keys()
    check(len(keys) == 11, f"Kiến trúc phải có 11 agent (10 + master_director), đang có {len(keys)}")
    check("master_director" in keys, "Thiếu master_director trong bảng agent")

    db_tab = find_table(tables(DB), "Enum", "Giá trị")
    check(db_tab is not None, "DATABASE_SCHEMA.md: không tìm thấy bảng enum")
    db_keys: set[str] = set()
    if db_tab:
        for row in db_tab["rows"]:
            if clean(row[0]) == "agent_key":
                db_keys = {v.strip() for v in BACKTICK.findall(row[1])}
    check(
        keys == db_keys,
        f"agent_key trong DB enum lệch kiến trúc: "
        f"thiếu={sorted(keys - db_keys)} thừa={sorted(db_keys - keys)}",
    )

    worker_phases = {k: v for k, v in phases.items() if k != "master_director"}
    impl_phases = {p for p in worker_phases.values() if p != "-"}
    check(impl_phases <= {"3", "5", "6"}, f"Agent có phase ngoài kế hoạch: {sorted(impl_phases)}")
    check(
        sum(1 for p in worker_phases.values() if p == "3") == 4,
        "Phase 3 phải có đúng 4 agent (theo DEVELOPMENT_PLAN)",
    )
    check(
        sum(1 for p in worker_phases.values() if p in {"3", "5", "6"}) == 10,
        "10 agent phải được phân bổ ở Phase 3/5/6",
    )

    agents_readme = ROOT / "agents" / "README.md"
    text = agents_readme.read_text(encoding="utf-8") if agents_readme.exists() else ""
    for key in keys:
        filename = "director.py" if key == "master_director" else f"{key}.py"
        check(filename in text, f"agents/README.md không liệt kê {filename}")


# ---------------------------------------------------------------- 3. DB ↔ API
def load_db_catalog() -> dict[str, dict]:
    tab = find_table(tables(DB), "Table", "Tenant-scoped")
    if tab is None:
        failures.append("DATABASE_SCHEMA.md: không tìm thấy bảng catalog")
        return {}
    name_col = col(tab, "Table")
    tenant_col = col(tab, "Tenant-scoped")
    api_col = col(tab, "API liên quan")
    catalog = {}
    for row in tab["rows"]:
        name = clean(row[name_col])
        catalog[name] = {
            "tenant_scoped": clean(row[tenant_col]).lower() == "yes",
            "endpoints": set(EP_ID.findall(row[api_col])),
        }
    return catalog


def load_api_endpoints() -> dict[str, dict]:
    tab = find_table(tables(API), "ID", "Method", "Path")
    if tab is None:
        failures.append("API_SPECIFICATION.md: không tìm thấy bảng endpoint")
        return {}
    id_col = col(tab, "ID")
    method_col = col(tab, "Method")
    path_col = col(tab, "Path")
    auth_col = col(tab, "Auth")
    tables_col = col(tab, "Tables")
    endpoints = {}
    for row in tab["rows"]:
        eid = clean(row[id_col])
        endpoints[eid] = {
            "method": clean(row[method_col]).upper(),
            "path": clean(row[path_col]),
            "auth": clean(row[auth_col]),
            "tables": set(BACKTICK.findall(row[tables_col])),
        }
    return endpoints


def check_db_api() -> None:
    catalog = load_db_catalog()
    endpoints = load_api_endpoints()

    check(len(catalog) == EXPECTED_TABLES, f"Catalog phải có {EXPECTED_TABLES} bảng, đang có {len(catalog)}")
    check(
        len(endpoints) == EXPECTED_ENDPOINTS,
        f"API phải có {EXPECTED_ENDPOINTS} endpoint, đang có {len(endpoints)}",
    )

    total_declared = re.search(r"Tổng:\s*\*\*(\d+)\s*endpoint\*\*", API.read_text(encoding="utf-8"))
    check(total_declared is not None, "API_SPECIFICATION.md thiếu dòng 'Tổng: **N endpoint**'")
    if total_declared:
        check(int(total_declared.group(1)) == len(endpoints), "Số endpoint khai báo không khớp bảng")

    seen_pairs = set()
    for eid, ep in endpoints.items():
        check(ep["method"] in VALID_METHODS, f"{eid}: method không hợp lệ ({ep['method']})")
        check(ep["path"].startswith("/"), f"{eid}: path phải bắt đầu bằng '/'")
        check(ep["auth"] in VALID_AUTH, f"{eid}: giá trị Auth không hợp lệ ({ep['auth']})")
        pair = (ep["method"], ep["path"])
        check(pair not in seen_pairs, f"{eid}: trùng method+path {pair}")
        seen_pairs.add(pair)
        for table in ep["tables"]:
            check(table in catalog, f"{eid}: tham chiếu bảng không tồn tại trong schema: {table}")

    api_by_table: dict[str, set[str]] = {name: set() for name in catalog}
    for eid, ep in endpoints.items():
        for table in ep["tables"]:
            if table in api_by_table:
                api_by_table[table].add(eid)

    for name, info in catalog.items():
        check(
            info["endpoints"] == api_by_table[name],
            f"Bảng '{name}' lệch endpoint: catalog-only={sorted(info['endpoints'] - api_by_table[name])} "
            f"api-only={sorted(api_by_table[name] - info['endpoints'])}",
        )
        check(len(info["endpoints"]) > 0, f"Bảng '{name}' không được endpoint nào sử dụng")

    tableless = {"SYS-01", "SYS-02", "AGT-01", "AGT-02", "AUTH-08"}
    referenced = {e for info in catalog.values() for e in info["endpoints"]}
    for eid, ep in endpoints.items():
        if not ep["tables"]:
            check(
                eid in tableless,
                f"{eid}: endpoint không khai báo bảng và không nằm trong danh sách "
                f"cho phép {sorted(tableless)}",
            )
        else:
            check(eid in referenced, f"{eid}: endpoint không được bảng nào trong schema tham chiếu")

    # tenant-scoped tables phải có cột tenant_id trong phần chi tiết
    text = DB.read_text(encoding="utf-8")
    sections = re.split(r"^### 3\.\d+ ", text, flags=re.MULTILINE)[1:]
    detail = {}
    for section in sections:
        first_line = section.splitlines()[0]
        found = BACKTICK.findall(first_line)
        if found:
            detail[found[0]] = section
    for name, info in catalog.items():
        if info["tenant_scoped"]:
            check(name in detail, f"Thiếu mục chi tiết cho bảng '{name}'")
            if name in detail:
                check(
                    "| tenant_id |" in detail[name],
                    f"Bảng '{name}' tenant-scoped nhưng chi tiết không có cột tenant_id",
                )

    # enum analysis_mode khớp bảng chế độ trong kiến trúc
    db_tab = find_table(tables(DB), "Enum", "Giá trị")
    if db_tab:
        for row in db_tab["rows"]:
            if clean(row[0]) == "analysis_mode":
                values = {v.strip() for v in BACKTICK.findall(row[1])}
                arch_text = ARCH.read_text(encoding="utf-8")
                check(
                    values <= set(re.findall(r"`(video_public|channel_owned|competitor)`", arch_text)),
                    f"analysis_mode {sorted(values)} không xuất hiện đầy đủ trong kiến trúc",
                )


def check_schema_matches_orm() -> None:
    """Catalog bảng trong tài liệu phải khớp đúng metadata ORM (chống lệch khi thêm bảng)."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "APP_ENV": "test",
        "SECRET_KEY": "docs-consistency-check-" + "a" * 32,
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, app.models\n"
            "from app.db.base import Base\n"
            "print(json.dumps(sorted(Base.metadata.tables)))",
        ],
        cwd=ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    check(result.returncode == 0, f"Không import được ORM: {result.stderr.strip()[:300]}")
    if result.returncode != 0:
        return
    orm_tables = set(json.loads(result.stdout.strip().splitlines()[-1]))
    documented = set(load_db_catalog())
    check(
        documented == orm_tables,
        f"Catalog lệch ORM: thiếu trong tài liệu={sorted(orm_tables - documented)} "
        f"thừa trong tài liệu={sorted(documented - orm_tables)}",
    )


# ---------------------------------------------------------------- 4. env ↔ security
def check_env() -> None:
    env_keys = set(ENV_KEY.findall(ENV.read_text(encoding="utf-8")))
    sec_tab = find_table(tables(SEC), "Variable", "Purpose")
    check(sec_tab is not None, "SECURITY_PLAN.md: không tìm thấy bảng biến môi trường")
    documented = set()
    if sec_tab:
        for row in sec_tab["rows"]:
            key = clean(row[0])
            if key:
                documented.add(key)
    check(
        env_keys == documented,
        f"Biến môi trường lệch: env-only={sorted(env_keys - documented)} "
        f"doc-only={sorted(documented - env_keys)}",
    )
    check(len(env_keys) > 0, ".env.example không có biến nào")

    for secret_key in (
        "SECRET_KEY",
        "GEMINI_API_KEY",
        "YOUTUBE_API_KEY",
        "OAUTH_TOKEN_ENC_KEY",
        "GOOGLE_OAUTH_CLIENT_SECRET",
    ):
        line = re.search(rf"^{secret_key}=(.*)$", ENV.read_text(encoding="utf-8"), re.MULTILINE)
        check(
            line is not None and line.group(1).strip() == "",
            f".env.example: {secret_key} phải để trống, không commit giá trị",
        )


# ---------------------------------------------------------------- 5. cấu trúc thư mục
def check_structure() -> None:
    tab = find_table(tables(ARCH), "Thư mục", "Trách nhiệm")
    check(tab is not None, "SYSTEM_ARCHITECTURE.md: không tìm thấy bảng thành phần")
    if tab:
        for row in tab["rows"]:
            path = clean(row[0]).rstrip("/")
            if path:
                check((ROOT / path).exists(), f"Thư mục đề xuất không tồn tại: {path}/")


# ---------------------------------------------------------------- 6. phase ↔ tracker
def check_phases() -> None:
    plan_tab = find_table(tables(PLAN), "Phase", "Tên", "Mục tiêu")
    check(plan_tab is not None, "DEVELOPMENT_PLAN.md: không tìm thấy bảng tổng quan phase")
    plan_phases = {clean(r[0]) for r in plan_tab["rows"]} if plan_tab else set()
    check(
        plan_phases == {f"P{i}" for i in range(8)}, f"Kế hoạch phải có P0..P7, đang có {sorted(plan_phases)}"
    )

    tracker = tables(TRACKER)
    task_tab = find_table(tracker, "ID", "Task", "Status")
    check(task_tab is not None, "TASK_TRACKER.md: không tìm thấy bảng task")
    summary_tab = find_table(tracker, "Phase", "Tổng task")

    tasks = []
    if task_tab:
        id_col, task_col = col(task_tab, "ID"), col(task_tab, "Task")
        phase_col, status_col = col(task_tab, "Phase"), col(task_tab, "Status")
        for row in task_tab["rows"]:
            tid = clean(row[id_col])
            tasks.append(
                {
                    "id": tid,
                    "title": clean(row[task_col]),
                    "phase": clean(row[phase_col]),
                    "status": clean(row[status_col]),
                }
            )

    ids = [t["id"] for t in tasks]
    check(len(ids) == len(set(ids)), f"Task ID trùng: {sorted({i for i in ids if ids.count(i) > 1})}")
    check(len(tasks) > 0, "TASK_TRACKER.md không có task nào")

    for task in tasks:
        check(task["status"] in VALID_STATUS, f"{task['id']}: status không hợp lệ ({task['status']})")
        check(
            task["phase"] in plan_phases,
            f"{task['id']}: phase {task['phase']} không có trong DEVELOPMENT_PLAN",
        )
        prefix = "T" + task["phase"][1:] + "-"
        check(task["id"].startswith(prefix), f"{task['id']}: tiền tố ID không khớp phase {task['phase']}")

    counts = {p: {"total": 0, "done": 0} for p in plan_phases}
    for task in tasks:
        counts[task["phase"]]["total"] += 1
        if task["status"] == "done":
            counts[task["phase"]]["done"] += 1
    for phase, info in counts.items():
        check(info["total"] > 0, f"{phase} không có task nào trong TASK_TRACKER.md")

    if summary_tab:
        phase_col = col(summary_tab, "Phase")
        total_col = col(summary_tab, "Tổng task")
        done_col = col(summary_tab, "done")
        for row in summary_tab["rows"]:
            phase = clean(row[phase_col])
            if phase not in counts:
                continue
            declared_total = int(re.sub(r"\D", "", row[total_col]) or 0)
            declared_done = int(re.sub(r"\D", "", row[done_col]) or 0)
            check(
                declared_total == counts[phase]["total"],
                f"{phase}: bảng tổng hợp ghi {declared_total} task, thực tế {counts[phase]['total']}",
            )
            check(
                declared_done == counts[phase]["done"],
                f"{phase}: bảng tổng hợp ghi {declared_done} done, thực tế {counts[phase]['done']}",
            )


# ---------------------------------------------------------------- 7. README
def check_readme() -> None:
    text = README.read_text(encoding="utf-8")
    for doc in (
        "SYSTEM_ARCHITECTURE.md",
        "DATABASE_SCHEMA.md",
        "API_SPECIFICATION.md",
        "SECURITY_PLAN.md",
        "DEVELOPMENT_PLAN.md",
        "TASK_TRACKER.md",
    ):
        check(doc in text, f"README.md không liên kết tới {doc}")
    check("Multi-Agent YouTube Analytics" in text, "README.md phải giữ nội dung mô tả gốc của repository")


# ---------------------------------------------------------------- 8. không có secret
def check_table_shape() -> None:
    """Mọi bảng markdown phải có số ô đồng nhất để hiển thị đúng."""
    for doc in (ARCH, DB, API, SEC, PLAN, TRACKER, README, AGENTS_MD):
        for index, tab in enumerate(tables(doc), start=1):
            width = len(tab["header"])
            for row in tab["rows"]:
                check(
                    len(row) == width,
                    f"{doc.name}: bảng #{index} có dòng {len(row)} ô, header {width} ô -> {row[:2]}",
                )


def check_numbers() -> None:
    db_catalog = load_db_catalog()
    api_endpoints = load_api_endpoints()
    enum_tab = find_table(tables(DB), "Enum", "Giá trị")
    enum_count = len(enum_tab["rows"]) if enum_tab else 0
    tenant_scoped = sum(1 for info in db_catalog.values() if info["tenant_scoped"])

    text = DB.read_text(encoding="utf-8")
    declared = re.search(r"Áp dụng cho \*\*(\d+) bảng\*\* có `tenant_id`", text)
    check(declared is not None, "DATABASE_SCHEMA.md: thiếu câu khai báo số bảng áp dụng RLS")
    if declared:
        check(
            int(declared.group(1)) == tenant_scoped,
            f"RLS khai báo {declared.group(1)} bảng nhưng catalog có {tenant_scoped} bảng tenant-scoped",
        )

    task_tab = find_table(tables(TRACKER), "ID", "Task", "Status")
    task_count = len(task_tab["rows"]) if task_tab else 0
    readme = README.read_text(encoding="utf-8")
    for pattern, actual, label in (
        (r"(\d+) bảng", len(db_catalog), "bảng"),
        (r"(\d+) endpoint", len(api_endpoints), "endpoint"),
        (r"(\d+) task", task_count, "task"),
        (r"(\d+) enum", enum_count, "enum"),
    ):
        match = re.search(pattern, readme)
        check(match is not None, f"README.md: không nêu số {label}")
        if match:
            check(int(match.group(1)) == actual, f"README.md ghi {match.group(1)} {label}, thực tế {actual}")

    for path, pattern in (
        (ROOT / "backend" / "README.md", r"models \((\d+) bảng\)"),
        (PLAN, r"models cho \*\*(\d+) bảng\*\*"),
    ):
        match = re.search(pattern, path.read_text(encoding="utf-8"))
        check(match is not None, f"{path.name}: không nêu số bảng")
        if match:
            check(
                int(match.group(1)) == len(db_catalog),
                f"{path.name} ghi {match.group(1)} bảng, thực tế {len(db_catalog)}",
            )


ENV_PREFIXES = (
    "APP_",
    "SECRET_",
    "ACCESS_",
    "REFRESH_",
    "CORS_",
    "LOG_",
    "DATABASE_",
    "DB_",
    "GOOGLE_",
    "YOUTUBE_",
    "AI_",
    "GEMINI_",
    "OAUTH_",
    "FEATURE_",
    "RATE_",
    "JOB_",
    "REDIS_",
    "RLS_",
    "STORAGE_",
    "MAX_",
    "FFMPEG_",
    "FFPROBE_",
    "VIDEO_",
    "VITE_",
    "TRUSTED_",
)


def check_cross_references() -> None:
    """Biến môi trường và endpoint được nhắc trong tài liệu phải tồn tại thật."""
    env_keys = set(ENV_KEY.findall(ENV.read_text(encoding="utf-8")))
    endpoints = set(load_api_endpoints())

    error_codes = {
        token
        for line in API.read_text(encoding="utf-8").splitlines()
        if line.startswith("Mã lỗi")
        for token in BACKTICK.findall(line)
    }

    for doc in (ARCH, API, SEC, PLAN, TRACKER, README, AGENTS_MD):
        text = inline_text(doc)
        for token in set(BACKTICK.findall(text)):
            if "*" in token or token in error_codes:
                continue
            if token.startswith(ENV_PREFIXES) and token.isupper() and "_" in token:
                check(
                    token in env_keys,
                    f"{doc.name}: nhắc biến môi trường không tồn tại trong .env.example: {token}",
                )
        for eid in set(EP_ID.findall(text)):
            check(
                eid in endpoints, f"{doc.name}: nhắc endpoint không tồn tại trong API_SPECIFICATION.md: {eid}"
            )


def check_no_secrets() -> None:
    patterns = {
        "Google API key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
        "Private key block": re.compile(r"BEGIN (RSA |EC |)PRIVATE KEY"),
        "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    }
    skip_dirs = {".git", "node_modules", ".venv", "__pycache__"}
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skip_dirs for part in path.parts):
            continue
        if (
            path.suffix not in {".md", ".py", ".ts", ".tsx", ".json", ".yml", ".yaml", ".example", ".txt"}
            and path.name != ".env.example"
        ):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in patterns.items():
            check(pattern.search(content) is None, f"{path.relative_to(ROOT)}: phát hiện {label}")


def main() -> int:
    check_docs_exist()
    if failures:
        report()
        return 1
    check_agents()
    check_db_api()
    check_schema_matches_orm()
    check_env()
    check_structure()
    check_phases()
    check_readme()
    check_table_shape()
    check_numbers()
    check_cross_references()
    check_no_secrets()
    return report()


def report() -> int:
    print(f"Đã chạy {checks} kiểm tra.")
    if failures:
        print(f"\n❌ {len(failures)} lỗi nhất quán:")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("✅ Tất cả tài liệu nhất quán.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
