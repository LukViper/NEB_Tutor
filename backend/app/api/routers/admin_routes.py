"""Admin panel API + built-in web UI for monitoring users and their progress."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.db.session import get_db
from app.models import (
    Assessment,
    Chapter,
    ConversationMessage,
    LearningSession,
    MistakeRecord,
    Student,
    Subject,
    Topic,
    TopicProgress,
    TopicStatus,
)
from pydantic import BaseModel, Field

from app.services.ai_cache.policy import cache_effectively_enabled, set_cache_enabled_override
from app.services.ai_cache import (
    cache_health,
    clear_all_cache,
    clear_cache_for_curriculum,
    clear_cache_for_subject,
)
from app.services.ai_cache.metrics import get_metrics, reset_metrics
from app.services.progress import subject_summaries

router = APIRouter(prefix="/admin", tags=["admin"])
ui_router = APIRouter(tags=["admin-ui"])
_basic = HTTPBasic(auto_error=False)


def require_admin(
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    settings = get_settings()
    expected = (settings.admin_password or "").strip()
    if not expected:
        # Local/dev convenience: leave open when ADMIN_PASSWORD is unset.
        return
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Admin login required",
            headers={"WWW-Authenticate": 'Basic realm="NEB Tutor Admin"'},
        )
    user_ok = secrets.compare_digest(
        credentials.username.encode("utf-8"),
        (settings.admin_username or "admin").encode("utf-8"),
    )
    pass_ok = secrets.compare_digest(
        credentials.password.encode("utf-8"),
        expected.encode("utf-8"),
    )
    if not (user_ok and pass_ok):
        raise HTTPException(
            status_code=401,
            detail="Invalid admin credentials",
            headers={"WWW-Authenticate": 'Basic realm="NEB Tutor Admin"'},
        )


class CacheSettingsPatch(BaseModel):
    enabled: bool | None = Field(default=None, description="Runtime override; null restores env default")


@router.get("/cache/health")
async def admin_cache_health(_: None = Depends(require_admin)) -> dict:
    return await cache_health()


@router.get("/cache/stats")
async def admin_cache_stats(_: None = Depends(require_admin)) -> dict:
    health = await cache_health()
    return {
        "enabled": cache_effectively_enabled(),
        "health": {k: v for k, v in health.items() if k != "metrics"},
        "metrics": health.get("metrics") or get_metrics().snapshot(),
    }


@router.post("/cache/clear")
async def admin_cache_clear(_: None = Depends(require_admin)) -> dict:
    deleted = await clear_all_cache()
    return {"ok": True, "deleted_keys": deleted}


@router.post("/cache/clear/subject/{subject_code}")
async def admin_cache_clear_subject(subject_code: str, _: None = Depends(require_admin)) -> dict:
    deleted = await clear_cache_for_subject(subject_code)
    return {"ok": True, "subject": subject_code.upper(), "deleted_keys": deleted}


@router.post("/cache/clear/curriculum")
async def admin_cache_clear_curriculum(
    curriculum_version: str | None = None,
    _: None = Depends(require_admin),
) -> dict:
    deleted = await clear_cache_for_curriculum(curriculum_version or "")
    return {"ok": True, "curriculum_version": curriculum_version, "deleted_keys": deleted}


@router.patch("/cache/settings")
def admin_cache_settings(
    body: CacheSettingsPatch,
    _: None = Depends(require_admin),
) -> dict:
    set_cache_enabled_override(body.enabled)
    return {"ok": True, "enabled": cache_effectively_enabled()}


@router.post("/cache/metrics/reset")
def admin_cache_reset_metrics(_: None = Depends(require_admin)) -> dict:
    reset_metrics()
    return {"ok": True}


@router.get("/overview")
def admin_overview(
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
) -> dict:
    students = db.query(Student).order_by(Student.id.asc()).all()
    total_sessions = db.query(func.count(LearningSession.id)).scalar() or 0
    total_messages = db.query(func.count(ConversationMessage.id)).scalar() or 0
    total_assessments = db.query(func.count(Assessment.id)).scalar() or 0
    total_subjects = db.query(func.count(Subject.id)).filter(Subject.is_active.is_(True)).scalar() or 0

    rows = []
    for st in students:
        sess_count = (
            db.query(func.count(LearningSession.id))
            .filter(LearningSession.student_id == st.id)
            .scalar()
            or 0
        )
        msg_count = (
            db.query(func.count(ConversationMessage.id))
            .join(LearningSession, ConversationMessage.session_id == LearningSession.id)
            .filter(LearningSession.student_id == st.id)
            .scalar()
            or 0
        )
        last_session = (
            db.query(LearningSession)
            .filter(LearningSession.student_id == st.id)
            .order_by(LearningSession.last_interaction_at.desc())
            .first()
        )
        assessments = (
            db.query(Assessment)
            .filter(Assessment.student_id == st.id)
            .order_by(Assessment.created_at.desc())
            .all()
        )
        completed_a = [a for a in assessments if a.status == "completed" and (a.max_score or 0) > 0]
        avg_pct = (
            round(
                sum((a.estimated_score or 0) / a.max_score * 100.0 for a in completed_a) / len(completed_a),
                1,
            )
            if completed_a
            else None
        )
        topics_started = (
            db.query(func.count(TopicProgress.id))
            .filter(
                TopicProgress.student_id == st.id,
                TopicProgress.status != TopicStatus.NOT_STARTED.value,
            )
            .scalar()
            or 0
        )
        topics_mastered = (
            db.query(func.count(TopicProgress.id))
            .filter(
                TopicProgress.student_id == st.id,
                TopicProgress.status.in_([TopicStatus.COMPLETED.value, TopicStatus.MASTERED.value]),
            )
            .scalar()
            or 0
        )
        rows.append(
            {
                "id": st.id,
                "name": st.name,
                "username": st.username,
                "grade": st.grade,
                "preferred_language": st.preferred_language,
                "created_at": st.created_at.isoformat() if st.created_at else None,
                "sessions_count": sess_count,
                "messages_count": msg_count,
                "assessments_count": len(assessments),
                "completed_assessments": len(completed_a),
                "avg_score_pct": avg_pct,
                "topics_started": topics_started,
                "topics_mastered": topics_mastered,
                "last_active_at": (
                    last_session.last_interaction_at.isoformat()
                    if last_session and last_session.last_interaction_at
                    else None
                ),
            }
        )

    return {
        "totals": {
            "students": len(students),
            "sessions": total_sessions,
            "messages": total_messages,
            "assessments": total_assessments,
            "subjects": total_subjects,
        },
        "students": rows,
    }


@router.get("/students/{student_id}")
def admin_student_detail(
    student_id: int,
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
) -> dict:
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(404, "Student not found")

    summaries = [s.model_dump() for s in subject_summaries(db, student_id)]

    progress_rows = (
        db.query(TopicProgress)
        .options(joinedload(TopicProgress.topic).joinedload(Topic.chapter).joinedload(Chapter.subject))
        .filter(TopicProgress.student_id == student_id)
        .order_by(TopicProgress.updated_at.desc())
        .all()
    )
    topic_progress = []
    for p in progress_rows:
        topic = p.topic
        chapter = topic.chapter if topic else None
        subject = chapter.subject if chapter else None
        topic_progress.append(
            {
                "id": p.id,
                "subject": subject.name_en if subject else None,
                "chapter": chapter.title_en if chapter else None,
                "topic": topic.title_en if topic else f"Topic #{p.topic_id}",
                "status": p.status,
                "understanding_score": round(p.understanding_score or 0.0, 1),
                "attempts": p.attempts or 0,
                "weaknesses": p.weaknesses,
                "next_recommended_activity": p.next_recommended_activity,
                "last_studied_at": p.last_studied_at.isoformat() if p.last_studied_at else None,
            }
        )

    assessments = (
        db.query(Assessment)
        .filter(Assessment.student_id == student_id)
        .order_by(Assessment.created_at.desc())
        .limit(30)
        .all()
    )
    assessment_list = [
        {
            "id": a.id,
            "title": a.title,
            "status": a.status,
            "total_questions": a.total_questions,
            "estimated_score": a.estimated_score,
            "max_score": a.max_score,
            "pct": round((a.estimated_score or 0) / a.max_score * 100.0, 1) if (a.max_score or 0) > 0 else None,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
        }
        for a in assessments
    ]

    sessions = (
        db.query(LearningSession)
        .filter(LearningSession.student_id == student_id)
        .order_by(LearningSession.last_interaction_at.desc())
        .limit(30)
        .all()
    )
    session_list = []
    for s in sessions:
        msg_count = (
            db.query(func.count(ConversationMessage.id))
            .filter(ConversationMessage.session_id == s.id)
            .scalar()
            or 0
        )
        session_list.append(
            {
                "id": s.id,
                "title": s.title or f"Session #{s.id}",
                "teaching_phase": s.teaching_phase,
                "is_active": s.is_active,
                "messages_count": msg_count,
                "last_interaction_at": s.last_interaction_at.isoformat() if s.last_interaction_at else None,
            }
        )

    mistakes = (
        db.query(MistakeRecord)
        .filter(MistakeRecord.student_id == student_id)
        .order_by(MistakeRecord.last_seen_at.desc())
        .limit(20)
        .all()
    )
    mistake_list = [
        {
            "id": m.id,
            "misconception": m.misconception,
            "correction": m.correction,
            "frequency": m.frequency or 1,
            "last_seen_at": m.last_seen_at.isoformat() if m.last_seen_at else None,
        }
        for m in mistakes
    ]

    return {
        "student": {
            "id": student.id,
            "name": student.name,
            "username": student.username,
            "grade": student.grade,
            "preferred_language": student.preferred_language,
            "created_at": student.created_at.isoformat() if student.created_at else None,
        },
        "subject_summaries": summaries,
        "topic_progress": topic_progress,
        "assessments": assessment_list,
        "sessions": session_list,
        "mistakes": mistake_list,
    }


ADMIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>NEB Tutor — Admin Panel</title>
  <style>
    :root {
      --bg: #f6f4ee;
      --card: #ffffff;
      --ink: #1b2420;
      --muted: #64716b;
      --accent: #1b5e43;
      --accent-soft: #e6f2ec;
      --border: #e3dfd4;
      --warn: #b45309;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--ink);
    }
    header {
      background: var(--accent);
      color: #fff;
      padding: 16px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    header h1 { margin: 0; font-size: 20px; font-weight: 700; }
    header .sub { font-size: 13px; opacity: 0.85; }
    .btn {
      background: #fff;
      color: var(--accent);
      border: none;
      padding: 8px 14px;
      border-radius: 8px;
      font-weight: 600;
      cursor: pointer;
    }
    .btn:hover { opacity: 0.92; }
    main { max-width: 1200px; margin: 20px auto; padding: 0 16px 48px; }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }
    .kpi .label { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi .val { font-size: 26px; font-weight: 700; margin-top: 6px; color: var(--accent); }
    .layout {
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 18px;
      align-items: start;
    }
    @media (max-width: 900px) {
      .layout { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }
    .card h2 { margin: 0 0 12px; font-size: 16px; }
    .search {
      width: 100%;
      padding: 9px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      margin-bottom: 12px;
      font-size: 14px;
    }
    .user-item {
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
      margin-bottom: 8px;
      cursor: pointer;
      transition: background 0.15s, border-color 0.15s;
    }
    .user-item:hover { background: #faf9f5; }
    .user-item.active { background: var(--accent-soft); border-color: var(--accent); }
    .user-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .user-name { font-weight: 700; font-size: 15px; }
    .pill {
      display: inline-block;
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
    }
    .user-meta { font-size: 12px; color: var(--muted); margin-top: 6px; display: flex; flex-wrap: wrap; gap: 10px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }
    th { font-size: 11px; text-transform: uppercase; color: var(--muted); }
    .bar-wrap { background: #ece9df; height: 8px; border-radius: 99px; overflow: hidden; min-width: 80px; }
    .bar { background: var(--accent); height: 100%; }
    .section { margin-top: 20px; }
    .section h3 { margin: 0 0 10px; font-size: 15px; color: var(--accent); }
    .empty { color: var(--muted); font-size: 13px; padding: 8px 0; }
    .chat-box {
      background: #faf9f5;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px;
      margin-top: 8px;
      max-height: 280px;
      overflow-y: auto;
    }
    .msg { margin-bottom: 8px; font-size: 13px; line-height: 1.4; }
    .msg .role { font-weight: 700; font-size: 11px; text-transform: uppercase; color: var(--muted); }
    .msg.student .role { color: var(--accent); }
    .link-btn {
      background: none;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 4px 8px;
      font-size: 12px;
      cursor: pointer;
      color: var(--accent);
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>NEB Tutor — Admin Panel</h1>
      <div class="sub">Users, study sessions, assessments &amp; progress</div>
    </div>
    <button class="btn" onclick="loadOverview()">Refresh</button>
  </header>

  <main>
    <div class="kpis" id="kpis"></div>

    <div class="layout">
      <div class="card">
        <h2>Users</h2>
        <input class="search" id="search" placeholder="Filter by name..." oninput="renderUsers()" />
        <div id="userList"><div class="empty">Loading users…</div></div>
      </div>

      <div class="card" id="detailCard">
        <div class="empty">Select a user on the left to inspect their progress.</div>
      </div>
    </div>
  </main>

  <script>
    let allStudents = [];
    let selectedId = null;

    function fmtDate(iso) {
      if (!iso) return '—';
      const d = new Date(iso);
      return isNaN(d) ? iso : d.toLocaleString();
    }

    function esc(s) {
      return String(s ?? '').replace(/[&<>"']/g, c => ({
        '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
      }[c]));
    }

    async function loadOverview() {
      const res = await fetch('/api/admin/overview');
      const data = await res.json();
      const t = data.totals || {};
      document.getElementById('kpis').innerHTML = `
        <div class="kpi"><div class="label">Users</div><div class="val">${t.students ?? 0}</div></div>
        <div class="kpi"><div class="label">Tutor Sessions</div><div class="val">${t.sessions ?? 0}</div></div>
        <div class="kpi"><div class="label">Chat Messages</div><div class="val">${t.messages ?? 0}</div></div>
        <div class="kpi"><div class="label">Assessments</div><div class="val">${t.assessments ?? 0}</div></div>
        <div class="kpi"><div class="label">Active Subjects</div><div class="val">${t.subjects ?? 0}</div></div>
      `;
      allStudents = data.students || [];
      renderUsers();
      if (!selectedId && allStudents.length > 0) {
        selectUser(allStudents[0].id);
      } else if (selectedId) {
        selectUser(selectedId);
      }
    }

    function renderUsers() {
      const q = (document.getElementById('search').value || '').toLowerCase();
      const list = allStudents.filter(s =>
        (s.name || '').toLowerCase().includes(q) ||
        (s.username || '').toLowerCase().includes(q)
      );
      const el = document.getElementById('userList');
      if (!list.length) {
        el.innerHTML = '<div class="empty">No matching users.</div>';
        return;
      }
      el.innerHTML = list.map(s => `
        <div class="user-item ${s.id === selectedId ? 'active' : ''}" onclick="selectUser(${s.id})">
          <div class="user-top">
            <span class="user-name">${esc(s.name)} <span style="color:var(--muted);font-weight:400">@${esc(s.username || '—')} · #${s.id}</span></span>
            <span class="pill">Grade ${esc(s.grade)} · ${esc(s.preferred_language)}</span>
          </div>
          <div class="user-meta">
            <span>Sessions: <b>${s.sessions_count}</b></span>
            <span>Messages: <b>${s.messages_count}</b></span>
            <span>Tests: <b>${s.assessments_count}</b></span>
            <span>Avg: <b>${s.avg_score_pct != null ? s.avg_score_pct + '%' : '—'}</b></span>
          </div>
          <div class="user-meta">Last active: ${fmtDate(s.last_active_at)}</div>
        </div>
      `).join('');
    }

    async function selectUser(id) {
      selectedId = id;
      renderUsers();
      const card = document.getElementById('detailCard');
      card.innerHTML = '<div class="empty">Loading user progress…</div>';
      const res = await fetch('/api/admin/students/' + id);
      if (!res.ok) {
        card.innerHTML = '<div class="empty">Failed to load student details.</div>';
        return;
      }
      const d = await res.json();
      const st = d.student;

      const subjRows = (d.subject_summaries || [])
        .filter(s => !(s.code || '').includes('SAMPLE'))
        .map(s => `
          <tr>
            <td><b>${esc(s.name_en)}</b></td>
            <td>${s.chapter_count}</td>
            <td>${s.topic_count}</td>
            <td style="width:160px">
              <div class="bar-wrap"><div class="bar" style="width:${Math.min(100, s.completion_pct)}%"></div></div>
            </td>
            <td>${s.completion_pct}%</td>
          </tr>
        `).join('');

      const topicRows = (d.topic_progress || []).map(p => `
        <tr>
          <td>${esc(p.subject || '—')}</td>
          <td>${esc(p.topic)}</td>
          <td><span class="pill">${esc(p.status)}</span></td>
          <td>${p.understanding_score}%</td>
          <td>${p.attempts}</td>
          <td>${fmtDate(p.last_studied_at)}</td>
        </tr>
      `).join('');

      const assessRows = (d.assessments || []).map(a => `
        <tr>
          <td>${esc(a.title)}</td>
          <td><span class="pill">${esc(a.status)}</span></td>
          <td>${a.estimated_score ?? 0} / ${a.max_score ?? 0} ${a.pct != null ? '(' + a.pct + '%)' : ''}</td>
          <td>${fmtDate(a.completed_at || a.created_at)}</td>
        </tr>
      `).join('');

      const sessRows = (d.sessions || []).map(s => `
        <tr>
          <td>${esc(s.title)}</td>
          <td>${esc(s.teaching_phase)}</td>
          <td>${s.messages_count}</td>
          <td>${fmtDate(s.last_interaction_at)}</td>
          <td><button class="link-btn" onclick="toggleChat(${s.id})">View chat</button></td>
        </tr>
        <tr id="chat-row-${s.id}" style="display:none">
          <td colspan="5"><div class="chat-box" id="chat-box-${s.id}">Loading…</div></td>
        </tr>
      `).join('');

      const mistakeRows = (d.mistakes || []).map(m => `
        <tr>
          <td>${esc(m.misconception)}</td>
          <td>${esc(m.correction || '—')}</td>
          <td>${m.frequency}</td>
          <td>${fmtDate(m.last_seen_at)}</td>
        </tr>
      `).join('');

      card.innerHTML = `
        <div class="user-top">
          <h2 style="margin:0">${esc(st.name)} <span style="color:var(--muted);font-weight:400">#${st.id}</span></h2>
          <span class="pill">Grade ${esc(st.grade)} · Lang: ${esc(st.preferred_language)}</span>
        </div>
        <div class="user-meta">Joined: ${fmtDate(st.created_at)}</div>

        <div class="section">
          <h3>Subject Progress</h3>
          ${subjRows ? `<table><thead><tr><th>Subject</th><th>Chapters</th><th>Topics</th><th>Progress</th><th>%</th></tr></thead><tbody>${subjRows}</tbody></table>` : '<div class="empty">No subjects loaded.</div>'}
        </div>

        <div class="section">
          <h3>Topic Progress</h3>
          ${topicRows ? `<table><thead><tr><th>Subject</th><th>Topic</th><th>Status</th><th>Understanding</th><th>Attempts</th><th>Last Studied</th></tr></thead><tbody>${topicRows}</tbody></table>` : '<div class="empty">No topic progress recorded yet.</div>'}
        </div>

        <div class="section">
          <h3>Practice Assessments</h3>
          ${assessRows ? `<table><thead><tr><th>Title</th><th>Status</th><th>Score</th><th>Date</th></tr></thead><tbody>${assessRows}</tbody></table>` : '<div class="empty">No assessments taken yet.</div>'}
        </div>

        <div class="section">
          <h3>Tutor Sessions</h3>
          ${sessRows ? `<table><thead><tr><th>Session</th><th>Phase</th><th>Messages</th><th>Last Active</th><th></th></tr></thead><tbody>${sessRows}</tbody></table>` : '<div class="empty">No tutor sessions yet.</div>'}
        </div>

        <div class="section">
          <h3>Recent Mistakes</h3>
          ${mistakeRows ? `<table><thead><tr><th>Misconception</th><th>Correction</th><th>Times</th><th>Last Seen</th></tr></thead><tbody>${mistakeRows}</tbody></table>` : '<div class="empty">No mistakes recorded yet.</div>'}
        </div>
      `;
    }

    async function toggleChat(sessionId) {
      const row = document.getElementById('chat-row-' + sessionId);
      const box = document.getElementById('chat-box-' + sessionId);
      if (row.style.display === 'table-row') {
        row.style.display = 'none';
        return;
      }
      row.style.display = 'table-row';
      box.innerHTML = 'Loading messages…';
      const res = await fetch('/api/tutor/sessions/' + sessionId + '/messages');
      const msgs = await res.json();
      if (!msgs.length) {
        box.innerHTML = '<div class="empty">No messages in this session.</div>';
        return;
      }
      box.innerHTML = msgs.map(m => `
        <div class="msg ${esc(m.role)}">
          <div class="role">${esc(m.role)} · ${fmtDate(m.created_at)}</div>
          <div>${esc(m.content)}</div>
        </div>
      `).join('');
    }

    loadOverview();
  </script>
</body>
</html>
"""


@ui_router.get("/admin", response_class=HTMLResponse)
def admin_panel_ui(_: None = Depends(require_admin)) -> HTMLResponse:
    return HTMLResponse(content=ADMIN_HTML)
