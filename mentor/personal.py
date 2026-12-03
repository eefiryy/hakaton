
from datetime import date, datetime
from pathlib import Path
import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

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
    """)

    connection.commit()
    connection.close()


init_db()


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
