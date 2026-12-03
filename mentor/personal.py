
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import sqlite3

from fastapi import APIRouter, HTTPException, UploadFile, File
from pydantic import BaseModel, Field
from zoneinfo import ZoneInfo

from .config import BASE_DIR


router = APIRouter(prefix="/api", tags=["Personal"])

DB_PATH = BASE_DIR / "data" / "personal.db"


# -------------------------
# DATABASE
# -------------------------

def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def init_db():
    connection = get_db()

    connection.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            display_name TEXT NOT NULL,
            university TEXT DEFAULT 'УрФУ',
            specialty TEXT,
            study_year INTEGER DEFAULT 1,
            xp INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            target_date TEXT,
            priority INTEGER DEFAULT 2,
            status TEXT DEFAULT 'active',
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            goal_id INTEGER,
            title TEXT NOT NULL,
            description TEXT,
            due_date TEXT,
            planned_minutes INTEGER DEFAULT 30,
            priority INTEGER DEFAULT 2,
            difficulty INTEGER DEFAULT 1,
            status TEXT DEFAULT 'planned',
            xp_awarded INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE,
            FOREIGN KEY (goal_id) REFERENCES goals(id)
                ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS achievements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            unlocked_at TEXT NOT NULL,
            UNIQUE(user_id, code),
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS schedule_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subject TEXT NOT NULL,
            lesson_type TEXT DEFAULT 'Лекция',
            weekday INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            room TEXT,
            teacher TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        );
    """)

        # Миграция таблицы расписания для импорта календарей
    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(schedule_items)"
        ).fetchall()
    }

    if "event_date" not in columns:
        connection.execute(
            "ALTER TABLE schedule_items ADD COLUMN event_date TEXT"
        )

    if "source" not in columns:
        connection.execute(
            "ALTER TABLE schedule_items ADD COLUMN source TEXT DEFAULT 'manual'"
        )

    if "external_uid" not in columns:
        connection.execute(
            "ALTER TABLE schedule_items ADD COLUMN external_uid TEXT"
        )

    if "timezone" not in columns:
        connection.execute(
            "ALTER TABLE schedule_items ADD COLUMN timezone TEXT DEFAULT 'Asia/Yekaterinburg'"
        )

    connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_schedule_external_uid
        ON schedule_items(user_id, external_uid)
        WHERE external_uid IS NOT NULL
    """)

    connection.commit()
    connection.close()


init_db()

def unfold_ics_lines(content: str) -> list[str]:
    """Объединяет строки, перенесённые по правилам ICS."""
    result = []

    for line in content.splitlines():
        if line.startswith((" ", "\t")) and result:
            result[-1] += line[1:]
        else:
            result.append(line)

    return result


def unescape_ics(value: str) -> str:
    """Убирает экранирование значений ICS."""
    return (
        value
        .replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def parse_ics_datetime(value: str, tzid: str | None = None):
    """Преобразует дату и время ICS в локальное время события."""
    value = value.strip()

    if value.endswith("Z"):
        value = value[:-1]
        tz = timezone.utc
    else:
        try:
            tz = ZoneInfo(tzid or "Asia/Yekaterinburg")
        except Exception:
            if tzid == "Asia/Yekaterinburg" or not tzid:
                tz = timezone(
                    timedelta(hours=5),
                    name="Asia/Yekaterinburg"
                )
            else:
                tz = timezone.utc

    if "T" not in value:
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=tz)

    fmt = "%Y%m%dT%H%M%S" if len(value) >= 15 else "%Y%m%dT%H%M"
    return datetime.strptime(value, fmt).replace(tzinfo=tz)

def parse_ics(content: str) -> list[dict]:
    """Разбирает события из календаря ICS."""
    lines = unfold_ics_lines(content)
    events = []
    current_event = None

    for line in lines:
        line = line.strip()

        if line == "BEGIN:VEVENT":
            current_event = {}
            continue

        if line == "END:VEVENT":
            if current_event:
                events.append(current_event)
            current_event = None
            continue

        if current_event is None or ":" not in line:
            continue

        property_name, value = line.split(":", 1)
        parts = property_name.split(";")
        key = parts[0].upper()

        params = {}
        for part in parts[1:]:
            if "=" in part:
                param_key, param_value = part.split("=", 1)
                params[param_key.upper()] = param_value

        value = unescape_ics(value)

        if key == "CATEGORIES":
            current_event.setdefault("CATEGORIES", []).append(value)
        else:
            current_event[key] = {
                "value": value,
                "params": params
            }

    parsed_events = []

    for event in events:
        try:
            summary = event.get("SUMMARY", {}).get("value", "")
            categories = event.get("CATEGORIES", [])

            summary_parts = [part.strip() for part in summary.split("/")]

            subject = (
                categories[1]
                if len(categories) > 1 and categories[1]
                else summary_parts[0]
            )

            lesson_type = (
                categories[0]
                if categories and categories[0]
                else summary_parts[1] if len(summary_parts) > 1 else None
            )

            start_data = event["DTSTART"]
            end_data = event["DTEND"]

            start = parse_ics_datetime(
                start_data["value"],
                start_data["params"].get("TZID")
            )
            end = parse_ics_datetime(
                end_data["value"],
                end_data["params"].get("TZID")
            )

            description = event.get("DESCRIPTION", {}).get("value", "")
            teacher = None

            for description_line in description.splitlines():
                if description_line.startswith("Преподаватель:"):
                    teacher = description_line.split(":", 1)[1].strip()
                    break

            location = event.get("LOCATION", {}).get("value", "")
            room = (
                location
                if location and not location.startswith("http")
                and location != "Не определено"
                else None
            )

            parsed_events.append({
                "external_uid": event.get("UID", {}).get("value"),
                "subject": subject,
                "lesson_type": lesson_type,
                "event_date": start.strftime("%Y-%m-%d"),
                "weekday": start.weekday(),
                "start_time": start.strftime("%H:%M"),
                "end_time": end.strftime("%H:%M"),
                "timezone": str(start.tzinfo),
                "room": room,
                "teacher": teacher,
            })

        except Exception as error:
            print(f"Ошибка разбора события: {error}")
            continue

    return parsed_events


def serialize(row):
    return dict(row) if row else None


def check_user(connection, user_id):
    user = connection.execute(
        "SELECT id FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()

    if not user:
        raise HTTPException(404, "Пользователь не найден")


# -------------------------
# SCHEMAS
# -------------------------

class UserCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    university: str = "УрФУ"
    specialty: str | None = None
    study_year: int = Field(default=1, ge=1, le=6)


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    target_date: date | None = None
    priority: int = Field(default=2, ge=1, le=3)


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    goal_id: int | None = None
    due_date: date | None = None
    planned_minutes: int = Field(default=30, ge=5, le=1440)
    priority: int = Field(default=2, ge=1, le=3)
    difficulty: int = Field(default=1, ge=1, le=3)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    due_date: date | None = None
    planned_minutes: int | None = Field(default=None, ge=5, le=1440)
    priority: int | None = Field(default=None, ge=1, le=3)
    status: str | None = None

class ScheduleCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=150)
    lesson_type: str = "Лекция"
    weekday: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    room: str | None = None
    teacher: str | None = None


class ScheduleUpdate(BaseModel):
    subject: str | None = Field(default=None, min_length=1, max_length=150)
    lesson_type: str | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = Field(
        default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    end_time: str | None = Field(
        default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    room: str | None = None
    teacher: str | None = None

# -------------------------
# USERS
# -------------------------

@router.post("/users")
def create_user(data: UserCreate):
    connection = get_db()

    cursor = connection.execute("""
        INSERT INTO users
        (display_name, university, specialty, study_year, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (
        data.display_name,
        data.university,
        data.specialty,
        data.study_year,
        datetime.now().isoformat()
    ))

    connection.commit()

    user = connection.execute(
        "SELECT * FROM users WHERE id = ?",
        (cursor.lastrowid,)
    ).fetchone()

    connection.close()
    return serialize(user)


@router.get("/users/{user_id}")
def get_user(user_id: int):
    connection = get_db()
    user = connection.execute(
        "SELECT * FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    connection.close()

    if not user:
        raise HTTPException(404, "Пользователь не найден")

    return serialize(user)


# -------------------------
# GOALS
# -------------------------

@router.post("/users/{user_id}/goals")
def create_goal(user_id: int, data: GoalCreate):
    connection = get_db()
    check_user(connection, user_id)

    cursor = connection.execute("""
        INSERT INTO goals
        (user_id, title, description, target_date, priority, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        data.title,
        data.description,
        data.target_date.isoformat() if data.target_date else None,
        data.priority,
        datetime.now().isoformat()
    ))

    connection.commit()

    goal = connection.execute(
        "SELECT * FROM goals WHERE id = ?",
        (cursor.lastrowid,)
    ).fetchone()

    connection.close()
    return serialize(goal)


@router.get("/users/{user_id}/goals")
def get_goals(user_id: int):
    connection = get_db()
    check_user(connection, user_id)

    goals = connection.execute("""
        SELECT * FROM goals
        WHERE user_id = ?
        ORDER BY priority DESC, created_at DESC
    """, (user_id,)).fetchall()

    connection.close()
    return {"items": [serialize(goal) for goal in goals]}


@router.patch("/goals/{goal_id}")
def update_goal(goal_id: int, data: GoalCreate):
    connection = get_db()

    goal = connection.execute(
        "SELECT id FROM goals WHERE id = ?",
        (goal_id,)
    ).fetchone()

    if not goal:
        connection.close()
        raise HTTPException(404, "Цель не найдена")

    connection.execute("""
        UPDATE goals
        SET title = ?, description = ?, target_date = ?, priority = ?
        WHERE id = ?
    """, (
        data.title,
        data.description,
        data.target_date.isoformat() if data.target_date else None,
        data.priority,
        goal_id
    ))

    connection.commit()

    result = connection.execute(
        "SELECT * FROM goals WHERE id = ?",
        (goal_id,)
    ).fetchone()

    connection.close()
    return serialize(result)


@router.delete("/goals/{goal_id}")
def delete_goal(goal_id: int):
    connection = get_db()

    cursor = connection.execute(
        "DELETE FROM goals WHERE id = ?",
        (goal_id,)
    )

    connection.commit()
    connection.close()

    if cursor.rowcount == 0:
        raise HTTPException(404, "Цель не найдена")

    return {"ok": True}


# -------------------------
# TASKS
# -------------------------

@router.post("/users/{user_id}/tasks")
def create_task(user_id: int, data: TaskCreate):
    connection = get_db()
    check_user(connection, user_id)

    if data.goal_id is not None:
        goal = connection.execute(
            "SELECT id FROM goals WHERE id = ? AND user_id = ?",
            (data.goal_id, user_id)
        ).fetchone()

        if not goal:
            connection.close()
            raise HTTPException(404, "Цель не найдена у этого пользователя")

    cursor = connection.execute("""
        INSERT INTO tasks
        (user_id, goal_id, title, description, due_date,
         planned_minutes, priority, difficulty, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        data.goal_id,
        data.title,
        data.description,
        data.due_date.isoformat() if data.due_date else None,
        data.planned_minutes,
        data.priority,
        data.difficulty,
        datetime.now().isoformat()
    ))

    connection.commit()

    task = connection.execute(
        "SELECT * FROM tasks WHERE id = ?",
        (cursor.lastrowid,)
    ).fetchone()

    connection.close()
    return serialize(task)


@router.get("/users/{user_id}/tasks")
def get_tasks(user_id: int, status: str | None = None):
    connection = get_db()
    check_user(connection, user_id)

    if status:
        tasks = connection.execute("""
            SELECT * FROM tasks
            WHERE user_id = ? AND status = ?
            ORDER BY due_date ASC
        """, (user_id, status)).fetchall()
    else:
        tasks = connection.execute("""
            SELECT * FROM tasks
            WHERE user_id = ?
            ORDER BY due_date ASC
        """, (user_id,)).fetchall()

    connection.close()
    return {"items": [serialize(task) for task in tasks]}


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, data: TaskUpdate):
    allowed_statuses = {"planned", "in_progress", "completed"}

    updates = data.dict(exclude_unset=True)

    if "status" in updates and updates["status"] not in allowed_statuses:
        raise HTTPException(400, "Недопустимый статус задачи")

    for field in ("due_date",):
        if updates.get(field) is not None:
            updates[field] = updates[field].isoformat()

    if not updates:
        raise HTTPException(400, "Нет данных для обновления")

    connection = get_db()

    task = connection.execute(
        "SELECT id FROM tasks WHERE id = ?",
        (task_id,)
    ).fetchone()

    if not task:
        connection.close()
        raise HTTPException(404, "Задача не найдена")

    fields = ", ".join(f"{key} = ?" for key in updates)
    values = list(updates.values()) + [task_id]

    connection.execute(
        f"UPDATE tasks SET {fields} WHERE id = ?",
        values
    )

    connection.commit()

    result = connection.execute(
        "SELECT * FROM tasks WHERE id = ?",
        (task_id,)
    ).fetchone()

    connection.close()
    return serialize(result)


# -------------------------
# GAMIFICATION
# -------------------------

def unlock_achievements(connection, user_id, completed_count, xp):
    achievements = []

    candidates = []

    if completed_count >= 1:
        candidates.append((
            "first_task",
            "Первый шаг",
            "Выполнена первая учебная задача"
        ))

    if completed_count >= 10:
        candidates.append((
            "ten_tasks",
            "В ритме учёбы",
            "Выполнено 10 учебных задач"
        ))

    if xp >= 100:
        candidates.append((
            "first_100_xp",
            "Первые 100 XP",
            "Набрано 100 очков опыта"
        ))

    for code, title, description in candidates:
        cursor = connection.execute("""
            INSERT OR IGNORE INTO achievements
            (user_id, code, title, description, unlocked_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            user_id,
            code,
            title,
            description,
            datetime.now().isoformat()
        ))

        if cursor.rowcount:
            achievements.append(title)

    return achievements


@router.post("/tasks/{task_id}/complete")
def complete_task(task_id: int):
    connection = get_db()

    task = connection.execute(
        "SELECT * FROM tasks WHERE id = ?",
        (task_id,)
    ).fetchone()

    if not task:
        connection.close()
        raise HTTPException(404, "Задача не найдена")

    if task["status"] == "completed":
        connection.close()
        raise HTTPException(400, "Задача уже выполнена")

    xp_reward = task["difficulty"] * 10
    user_id = task["user_id"]

    connection.execute("""
        UPDATE tasks
        SET status = 'completed',
            xp_awarded = ?,
            completed_at = ?
        WHERE id = ?
    """, (
        xp_reward,
        datetime.now().isoformat(),
        task_id
    ))

    connection.execute("""
        UPDATE users SET xp = xp + ? WHERE id = ?
    """, (xp_reward, user_id))

    completed_count = connection.execute("""
        SELECT COUNT(*) FROM tasks
        WHERE user_id = ? AND status = 'completed'
    """, (user_id,)).fetchone()[0]

    xp = connection.execute(
        "SELECT xp FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()["xp"]

    unlocked = unlock_achievements(
        connection, user_id, completed_count, xp
    )

    connection.commit()
    connection.close()

    return {
        "ok": True,
        "xp_earned": xp_reward,
        "total_xp": xp,
        "level": xp // 100 + 1,
        "completed_tasks": completed_count,
        "new_achievements": unlocked
    }


# -------------------------
# PROGRESS
# -------------------------

@router.get("/users/{user_id}/progress")
def get_progress(user_id: int):
    connection = get_db()
    check_user(connection, user_id)

    user = connection.execute(
        "SELECT xp FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()

    total = connection.execute("""
        SELECT COUNT(*) FROM tasks WHERE user_id = ?
    """, (user_id,)).fetchone()[0]

    completed = connection.execute("""
        SELECT COUNT(*) FROM tasks
        WHERE user_id = ? AND status = 'completed'
    """, (user_id,)).fetchone()[0]

    schedule = connection.execute("""
        SELECT *
        FROM schedule_items
        WHERE user_id = ?
        ORDER BY rowid ASC
        LIMIT 30
    """, (user_id,)).fetchall()

    achievements = connection.execute("""
        SELECT code, title, description, unlocked_at
        FROM achievements
        WHERE user_id = ?
        ORDER BY unlocked_at DESC
    """, (user_id,)).fetchall()

    xp = user["xp"]
    level = xp // 100 + 1

    connection.close()

    return {
        "xp": xp,
        "level": level,
        "xp_in_level": xp % 100,
        "xp_to_next_level": 100 - (xp % 100),
        "total_tasks": total,
        "completed_tasks": completed,
        "completion_rate": round(completed / total * 100, 1)
            if total else 0,
        "achievements": [serialize(a) for a in achievements]
    }


# -------------------------
# PERSONAL SCHEDULE
# -------------------------

@router.post("/users/{user_id}/schedule")
def create_schedule_item(user_id: int, data: ScheduleCreate):
    if data.start_time >= data.end_time:
        raise HTTPException(400, "Время окончания должно быть позже начала")

    connection = get_db()
    check_user(connection, user_id)

    cursor = connection.execute("""
        INSERT INTO schedule_items
        (user_id, subject, lesson_type, weekday,
         start_time, end_time, room, teacher, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        data.subject,
        data.lesson_type,
        data.weekday,
        data.start_time,
        data.end_time,
        data.room,
        data.teacher,
        datetime.now().isoformat()
    ))

    connection.commit()

    item = connection.execute(
        "SELECT * FROM schedule_items WHERE id = ?",
        (cursor.lastrowid,)
    ).fetchone()

    connection.close()
    return serialize(item)


@router.get("/users/{user_id}/schedule")
def get_schedule(user_id: int):
    connection = get_db()
    check_user(connection, user_id)

    items = connection.execute("""
        SELECT * FROM schedule_items
        WHERE user_id = ?
        ORDER BY weekday, start_time
    """, (user_id,)).fetchall()

    connection.close()
    return {"items": [serialize(item) for item in items]}


@router.patch("/users/{user_id}/schedule/{item_id}")
def update_schedule_item(
    user_id: int,
    item_id: int,
    data: ScheduleUpdate
):
    updates = data.dict(exclude_unset=True)

    if not updates:
        raise HTTPException(400, "Нет данных для обновления")

    connection = get_db()
    check_user(connection, user_id)

    item = connection.execute("""
        SELECT * FROM schedule_items
        WHERE id = ? AND user_id = ?
    """, (item_id, user_id)).fetchone()

    if not item:
        connection.close()
        raise HTTPException(404, "Занятие не найдено")

    start_time = updates.get("start_time", item["start_time"])
    end_time = updates.get("end_time", item["end_time"])

    if start_time >= end_time:
        connection.close()
        raise HTTPException(400, "Время окончания должно быть позже начала")

    fields = ", ".join(f"{key} = ?" for key in updates)
    values = list(updates.values()) + [item_id, user_id]

    connection.execute(
        f"UPDATE schedule_items SET {fields} WHERE id = ? AND user_id = ?",
        values
    )

    connection.commit()

    result = connection.execute(
        "SELECT * FROM schedule_items WHERE id = ?",
        (item_id,)
    ).fetchone()

    connection.close()
    return serialize(result)


@router.delete("/users/{user_id}/schedule/{item_id}")
def delete_schedule_item(user_id: int, item_id: int):
    connection = get_db()
    check_user(connection, user_id)

    cursor = connection.execute("""
        DELETE FROM schedule_items
        WHERE id = ? AND user_id = ?
    """, (item_id, user_id))

    connection.commit()
    connection.close()

    if cursor.rowcount == 0:
        raise HTTPException(404, "Занятие не найдено")

    return {"ok": True}



def get_student_context(user_id: int) -> str | None:
    """Собирает персональные данные студента для ИИ-наставника."""
    connection = get_db()

    try:
        user = connection.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if not user:
            return None

        goals = connection.execute("""
            SELECT title, description, target_date, priority
            FROM goals
            WHERE user_id = ? AND status = 'active'
            ORDER BY priority DESC
        """, (user_id,)).fetchall()

        tasks = connection.execute("""
            SELECT title, description, due_date, planned_minutes, priority
            FROM tasks
            WHERE user_id = ? AND status != 'completed'
            ORDER BY due_date ASC
            LIMIT 15
        """, (user_id,)).fetchall()

        completed = connection.execute("""
            SELECT COUNT(*) FROM tasks
            WHERE user_id = ? AND status = 'completed'
        """, (user_id,)).fetchone()[0]

        schedule = connection.execute("""
            SELECT *
            FROM schedule_items
            WHERE user_id = ?
            ORDER BY rowid ASC
            LIMIT 30
        """, (user_id,)).fetchall()

        context = [
            f"Имя: {user['display_name']}",
            f"Университет: {user['university']}",
            f"Специальность: {user['specialty'] or 'не указана'}",
            f"Курс: {user['study_year']}",
            f"Уровень: {user['xp'] // 100 + 1}",
            f"Опыт: {user['xp']} XP",
            f"Выполнено задач: {completed}",
            "",
            "Активные цели:"
        ]

        context.extend(
            f"- {g['title']}: {g['description'] or 'без описания'} "
            f"(срок: {g['target_date'] or 'не указан'})"
            for g in goals
        )

        context.append("\nРасписание занятий:")

        if schedule:
            for item in schedule:
                keys = item.keys()

                title = next(
                    (item[k] for k in ("title", "subject", "name") if k in keys and item[k]),
                    "Занятие"
                )

                start = next(
                    (item[k] for k in ("start_at", "starts_at", "start", "start_time") if k in keys and item[k]),
                    None
                )

                end = next(
                    (item[k] for k in ("end_at", "ends_at", "end", "end_time") if k in keys and item[k]),
                    None
                )

                date = item["date"] if "date" in keys else None
                teacher = item["teacher"] if "teacher" in keys else None
                room = item["room"] if "room" in keys else None

                context.append(
                    f"- {title}; дата: {date or 'не указана'}; "
                    f"время: {start or 'не указано'} — {end or 'не указано'}; "
                    f"преподаватель: {teacher or 'не указан'}; "
                    f"аудитория: {room or 'не указана'}"
                )
        else:
            context.append("- Расписание пока не добавлено")

        context.append("\nПредстоящие задачи:")

        context.extend(
            f"- {t['title']} (срок: {t['due_date'] or 'не указан'}, "
            f"план: {t['planned_minutes']} минут)"
            for t in tasks
        )

        return "\n".join(context)

    finally:
        connection.close()



@router.post("/users/{user_id}/schedule/import")
async def import_schedule(user_id: int, file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".ics"):
        raise HTTPException(400, "Загрузите файл с расширением .ics")

    content = await file.read()

    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "Размер файла не должен превышать 5 МБ")

    try:
        calendar_text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Не удалось прочитать файл. Используйте UTF-8.")

    events = parse_ics(calendar_text)

    if not events:
        raise HTTPException(400, "В файле не найдено корректных событий.")

    connection = get_db()

    try:
        check_user(connection, user_id)

        imported = 0
        updated = 0

        for event in events:
            existing = None

            if event["external_uid"]:
                existing = connection.execute(
                    """
                    SELECT id FROM schedule_items
                    WHERE user_id = ? AND external_uid = ?
                    """,
                    (user_id, event["external_uid"])
                ).fetchone()

            if existing:
                connection.execute(
                    """
                    UPDATE schedule_items
                    SET subject = ?,
                        lesson_type = ?,
                        weekday = ?,
                        start_time = ?,
                        end_time = ?,
                        room = ?,
                        teacher = ?,
                        event_date = ?,
                        timezone = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (
                        event["subject"],
                        event["lesson_type"],
                        event["weekday"],
                        event["start_time"],
                        event["end_time"],
                        event["room"],
                        event["teacher"],
                        event["event_date"],
                        event["timezone"],
                        existing["id"],
                        user_id
                    )
                )
                updated += 1

            else:
                connection.execute(
                    """
                    INSERT INTO schedule_items (
                        user_id,
                        subject,
                        lesson_type,
                        weekday,
                        start_time,
                        end_time,
                        room,
                        teacher,
                        event_date,
                        source,
                        external_uid,
                        timezone,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ics', ?, ?, ?)
                    """,
                    (
                        user_id,
                        event["subject"],
                        event["lesson_type"],
                        event["weekday"],
                        event["start_time"],
                        event["end_time"],
                        event["room"],
                        event["teacher"],
                        event["event_date"],
                        event["external_uid"],
                        event["timezone"],
                        datetime.now().isoformat()
                    )
                )
                imported += 1

        connection.commit()

        return {
            "ok": True,
            "message": "Расписание успешно импортировано",
            "imported": imported,
            "updated": updated,
            "total": len(events)
        }

    except HTTPException:
        connection.rollback()
        raise

    except Exception as error:
        connection.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка импорта: {type(error).__name__}: {error}"
        )

    finally:
        connection.close()
