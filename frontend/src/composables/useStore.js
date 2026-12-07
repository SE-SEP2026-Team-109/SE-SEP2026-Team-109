import { reactive, watch } from 'vue'
import { seed } from '../data/mock'
import {
  ApiError, getToken, setToken, setUnauthorizedHandler, apiLogin, apiMe, apiRegister, apiUpdateProfile, apiSetMyTags,
  apiChangePassword, apiTags, apiAdminTags, apiSuggestTag, apiAdminCreateTag, apiAdminUpdateTag, apiMentors, apiRequests,
  apiCreateRequest, apiWithdraw, apiDecide, apiMentoring, apiNotifications, apiMarkRead, apiMarkAllRead, apiAdminUsers,
  apiVerifyMentor,
  apiGoals, apiCreateGoal, apiUpdateGoal, apiGoalStatus, apiDeleteGoal, apiOpenGoals, apiStudentGoals,
  apiMySlots, apiAddSlot, apiUpdateSlot, apiRemoveSlot, apiMentorSlots,
  apiSessions, apiBookSession, apiLogSession, apiConfirmSession, apiDeclineSession, apiCancelSession, apiRescheduleSession, apiSessionNotes,
  apiAddAction, apiActionStatus, apiDeleteAction,
  apiSessionFeedback, apiFinalFeedback, apiEditFeedback, apiMyFeedback, apiMentorFeedback, apiStaffFeedback, apiSendPlatformFeedback, apiPlatformFeedback,
  apiCreateReport, apiMyReports, apiAdminReports, apiAdminUpdateReport, apiRequestDeletion, apiSetUserStatus,
  apiSupplyDemand, apiStuckRequests, apiUnmatchedStudents
} from '../api'
import {
  toUser, toRequest, toMentorship, toNotification, toTag, toGoal, toSlot, toSession, toFeedback, toPlatformFeedback, toReport,
  toAnonStudent, toStuck, toSupplyRow, VIS_TO_API, GOAL_STATUS_TO_API, scoresToApi, REPORT_CATEGORIES, REPORT_STATUS_TO_API
} from './adapters'
import { COURSE_BY_DEGREE, COURSE_LEVEL_BY_PROGRAMME, STUDENT_TYPE_BY_EMPLOYMENT } from '../utils/helpers'

/* ============================================================================
   HOW DATA WORKS NOW (Sprint 1 + Sprint 2 integration)
   - Users, profiles, tags, mentor directory, requests, mentorships, notifications (Sprint 1) and
     goals, availability, sessions, action items, feedback, platform feedback, reports, account
     deletion, user status and coordinator insights (Sprint 2) come from the Flask API and are
     saved in the SQLite database. `state` is only an in-memory copy (cache) of what the server
     returned, refreshed after every change.
   - Only features with no table in the Milestone 2 design stay in the browser (localStorage
     under LOCAL_KEY): coordinator groups, coordinator messages, the admin audit list and the
     coordinator to-do list. See docs/frontend-integration.md.
   ============================================================================ */
const LOCAL_KEY = 'mentorconnect_local_v2'
const LOCAL_SLICES = ['groups', 'messages', 'audit', 'todos']
const SERVER_SLICES = {
  users: [], requests: [], mentorships: [], notifications: [], tags: [],
  goals: [], openGoalsList: [], availability: [], sessions: [], feedback: [], platformFeedback: [], reports: [],
  stuck: [], unmatched: [], supplyDemandRows: []
}
function emptyLocal() {
  return { groups: {}, messages: [], audit: [], todos: {}, criteria: seed().criteria }
}
function load() {
  let local = emptyLocal()
  try { const saved = JSON.parse(localStorage.getItem(LOCAL_KEY)); if (saved && typeof saved === 'object') local = { ...local, ...saved } } catch (e) { /* ignore corrupt data */ }
  return { sessionId: null, ready: false, loading: false, ...structuredClone(SERVER_SLICES), ...local, criteria: seed().criteria }
}
export const state = reactive(load())
watch(() => LOCAL_SLICES.map(k => state[k]), () => {
  try { localStorage.setItem(LOCAL_KEY, JSON.stringify(Object.fromEntries(LOCAL_SLICES.map(k => [k, state[k]])))) } catch (e) { /* storage unavailable */ }
}, { deep: true })
export const resetDemo = () => { try { localStorage.removeItem(LOCAL_KEY) } catch (e) { /* ignore */ } location.href = location.pathname }

export const toasts = reactive([])
export function toast(msg, type = 'ok') { const t = { id: Math.random(), msg, type }; toasts.push(t); setTimeout(() => toasts.splice(toasts.indexOf(t), 1), 3500) }

export const DAY = 864e5, MAX_PENDING = 3, EXPIRY_DAYS = 14, RETENTION_DAYS = 30, EDIT_WINDOW = 15 * 60 * 1000
const uid = p => p + Math.random().toString(36).slice(2, 8)
export const me = () => state.users.find(u => u.id === state.sessionId)
export const userById = id => state.users.find(u => u.id === id) || { id, name: 'Unknown user', role: '', email: '' }
export const live = u => u.active !== false && !u.purged
// A mentor is visible to students only when profile is complete, admin-verified and the account is live.
export const mentors = () => state.users.filter(u => u.role === 'mentor' && u.title && u.verified && live(u))
export const activeMentees = id => state.mentorships.filter(m => m.mentorId === id && m.active)
// The server tells us how many mentees each mentor has (students cannot see other students' mentorships).
export const activeCount = m => (m.activeCount ?? activeMentees(m.id).length)
export const openSlots = m => (m.paused ? 0 : Math.max(0, m.capacity - activeCount(m)))
export const pendingOf = sid => state.requests.filter(r => r.studentId === sid && r.status === 'pending')
// Local-only notification (used by the browser-only coordinator messages). Server notifications replace these on refresh.
export const notify = (userId, text, link) => state.notifications.unshift({ id: uid('n'), userId, text, link, read: false, at: Date.now(), local: true })
const log = (actor, text) => state.audit.unshift({ id: uid('au'), at: Date.now(), actor: typeof actor === 'string' ? actor : actor.name, text })
export const myMentorships = uidv => state.mentorships.filter(m => m.active && (m.studentId === uidv || m.mentorId === uidv))
export const mentorshipOf = (a, b) => state.mentorships.find(m => m.active && ((m.studentId === a && m.mentorId === b) || (m.studentId === b && m.mentorId === a)))
// Same alias the server uses for anonymous students (Student #<id>).
export const aliasOf = id => 'Student #' + id
export const relayEmail = id => 'student-' + [...id].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 9973, 7).toString(36) + '@relay.mentorconnect.demo'
export const fmtDT = t => new Date(t).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
const errText = e => (e instanceof ApiError ? e.message : (e && e.message) || 'Something went wrong. Please try again.')

/* ---------- loading data from the server ---------- */
// Insert or update a user in the cache. A user's own record is never replaced by a less complete copy.
function upsertUser(dto) {
  if (!dto) return null
  const fresh = toUser(dto)
  const i = state.users.findIndex(u => u.id === fresh.id)
  if (i < 0) { state.users.push(fresh); return fresh }
  const old = state.users[i]
  if (old.id === state.sessionId && !fresh.email) return old
  Object.assign(old, fresh)
  return old
}
async function loadRequests() {
  const list = await apiRequests()
  list.forEach(r => { upsertUser(r.student); upsertUser(r.mentor) })
  state.requests = list.map(toRequest)
}
async function loadMentorships() {
  const list = await apiMentoring()
  list.forEach(m => { upsertUser(m.student); upsertUser(m.mentor) })
  state.mentorships = list.map(toMentorship)
}
async function loadNotifications() {
  const id = state.sessionId
  state.notifications = (await apiNotifications()).map(n => toNotification(n, id))
}
async function loadTags(admin) { state.tags = (await (admin ? apiAdminTags() : apiTags())).map(toTag) }
async function loadMe() { const u = upsertUser(await apiMe()); state.sessionId = u.id; return u }

/* ---------- Sprint 2 loaders ---------- */
const uniqById = list => [...new Map(list.map(x => [x.id, x])).values()]
async function loadGoals() {
  const u = me(); if (!u) return
  if (u.role === 'student') { state.goals = (await apiGoals()).map(toGoal); return }
  state.openGoalsList = (await apiOpenGoals()).map(toGoal)
  // Mentors see goals of their mentees and of students who sent them a request; staff see every non-private goal.
  const ids = new Set()
  if (u.role === 'mentor') {
    state.mentorships.filter(m => m.mentorId === u.id).forEach(m => ids.add(m.studentId))
    state.requests.filter(r => r.mentorId === u.id).forEach(r => ids.add(r.studentId))
  } else {
    state.users.filter(x => x.role === 'student').forEach(x => ids.add(x.id))
    state.mentorships.forEach(m => ids.add(m.studentId)); state.requests.forEach(r => ids.add(r.studentId))
    state.unmatched.forEach(s => ids.add(s.id))
  }
  const lists = await Promise.allSettled([...ids].filter(Boolean).map(id => apiStudentGoals(id)))
  state.goals = uniqById(lists.filter(r => r.status === 'fulfilled').flatMap(r => r.value.map(toGoal)))
}
async function loadAvailability() {
  const u = me(); if (!u) return
  if (u.role === 'mentor') { state.availability = (await apiMySlots()).map(toSlot); return }
  if (u.role === 'student') {
    const mids = state.mentorships.filter(m => m.active && m.studentId === u.id).map(m => m.mentorId)
    state.availability = (await Promise.all(mids.map(id => apiMentorSlots(id)))).flat().map(toSlot)
  }
}
async function loadSessions() {
  const u = me(); if (!u || !['student', 'mentor'].includes(u.role)) return
  const list = await apiSessions()
  list.forEach(s => { upsertBrief(s.student); upsertBrief(s.mentor) })
  state.sessions = list.map(toSession)
}
// Session partners arrive as {id, name, role}; add them to the cache only if unknown.
function upsertBrief(b) { if (b && !state.users.some(x => x.id === String(b.id))) state.users.push({ id: String(b.id), name: b.name, role: b.role, email: '' }) }
async function loadFeedback() {
  const u = me(); if (!u) return
  if (u.role === 'student' || u.role === 'mentor') {
    const d = await apiMyFeedback()
    state.feedback = uniqById([...d.given, ...d.received].map(f => toFeedback(f, u.id)))
  } else {
    state.feedback = (await apiStaffFeedback()).map(f => toFeedback(f, u.id))
    state.platformFeedback = (await apiPlatformFeedback()).map(toPlatformFeedback)
  }
}
// Public final feedback on a mentor's profile (students, staff).
export async function loadMentorFeedback(mentorId) {
  try {
    const list = (await apiMentorFeedback(mentorId)).map(f => toFeedback(f, state.sessionId, mentorId))
    state.feedback = uniqById([...state.feedback.filter(f => !(f.toId === mentorId && f.fromId === null)), ...list])
  } catch (e) { /* profile still shows without feedback */ }
}
async function loadReports() {
  const u = me(); if (!u) return
  state.reports = u.role === 'admin' ? (await apiAdminReports()).map(r => toReport(r)) : (await apiMyReports()).map(r => toReport(r, u.id))
}
async function loadInsights() {
  const u = me(); if (!u || !['coordinator', 'admin'].includes(u.role)) return
  const [stuck, unmatched, sd] = await Promise.all([apiStuckRequests(), apiUnmatchedStudents(), apiSupplyDemand()])
  state.stuck = stuck.map(toStuck); state.supplyDemandRows = sd.map(toSupplyRow)
  // Admins can see real names (they have the user list); coordinators see the anonymous alias.
  state.unmatched = unmatched.map(toAnonStudent).map(s => (u.role === 'admin' && state.users.some(x => x.id === s.id) ? { ...userById(s.id), alias: s.alias } : s))
}
async function loadSprint2() {
  await loadInsights()
  const results = await Promise.allSettled([loadGoals(), loadAvailability(), loadSessions(), loadFeedback(), loadReports()])
  const failed = results.find(r => r.status === 'rejected')
  if (failed) throw failed.reason
}

// Loads everything the signed-in role needs. Called after login, on page refresh and after changes.
export async function refresh() {
  const u = me(); if (!u) return
  const jobs = [loadNotifications(), loadTags(u.role === 'admin'), loadMe()]
  if (u.role === 'student' || u.role === 'coordinator' || u.role === 'admin') jobs.push(apiMentors().then(r => r.items.forEach(upsertUser)))
  if (u.role === 'admin') jobs.push(apiAdminUsers().then(list => list.forEach(upsertUser)))
  jobs.push(loadRequests(), loadMentorships())
  const results = await Promise.allSettled(jobs)
  // Sprint 2 data depends on the mentorships/requests just loaded (e.g. which mentor's slots to fetch).
  results.push(...await Promise.allSettled([loadSprint2()]))
  const failed = results.find(r => r.status === 'rejected')
  if (failed) toast(errText(failed.reason), 'err')
}

// Runs once when the app starts: if a saved token is still valid, restore the session.
export async function initSession() {
  setUnauthorizedHandler(message => {
    if (!state.sessionId) return
    clearServerState(); setToken(null)
    toast(message || 'Your session has expired. Please sign in again.', 'err')
    location.hash = '#/login'
  })
  if (getToken()) {
    try { await loadMe(); await refresh() } catch (e) { setToken(null); clearServerState() }
  }
  // The registration page needs the approved tag list before anyone signs in (GET /api/tags is public).
  if (!state.sessionId) { try { await loadTags(false) } catch (e) { /* page still works; tags just appear empty */ } }
  state.ready = true
}
function clearServerState() {
  const tags = state.tags.filter(t => t.status === 'approved') // public list, still useful on the login/register pages
  Object.assign(state, structuredClone(SERVER_SLICES)); state.sessionId = null; state.tags = tags
}

/* ---------- accounts (C1 Auth, C2 Profile) ---------- */
export async function login(email, password) {
  try {
    const res = await apiLogin(email.trim(), password)
    setToken(res.access_token)
    clearServerState()
    const u = upsertUser(res.user); state.sessionId = u.id
    await refresh()
    return { user: me() }
  } catch (e) { setToken(null); return { error: errText(e) } }
}
export const logout = () => { setToken(null); clearServerState() }

// Kept for pages that call it (Abhinava's API version); now simply re-reads the profile.
export async function loadProfile() { if (me()) { try { await loadMe() } catch (e) { /* keep cached copy */ } } }
// Saves profile fields, then (optionally) the tag selection. Returns an error message or null.
export async function saveProfile(body, tagNames) {
  if (!me()) return 'You must be signed in to save your profile.'
  try {
    upsertUser(await apiUpdateProfile(body))
    if (tagNames) upsertUser(await apiSetMyTags(tagNames))
    return null
  } catch (e) { return errText(e) }
}
// Mentor capacity (1-10) and pause toggle (US-04).
export async function saveMentorSettings(patch) { return saveProfile({ mentor: patch }) }

export async function register({ name, email, password, role, extra = {} }) {
  const un = (extra.username || '').trim().toLowerCase()
  if (!usernameOk(un)) return 'Choose a username of 3 to 20 lowercase letters, numbers or underscores.'
  const payload = { email: email.trim(), password, role, username: un, name: name.trim(), phone: extra.phone || null }
  if (role === 'student') {
    Object.assign(payload, {
      rollno: extra.rollNo || null, courselevel: COURSE_LEVEL_BY_PROGRAMME[extra.programme] || null,
      course: COURSE_BY_DEGREE[extra.degree] || null, student_type: STUDENT_TYPE_BY_EMPLOYMENT[extra.employment] || null
    })
  } else if (role === 'mentor') {
    Object.assign(payload, {
      designation: extra.title, company: extra.company, experience: Number(extra.years) || 0, bio: extra.bio,
      industry: extra.industry || null, career_area: extra.careerArea || null, support_types: extra.support || [],
      expertise: extra.expertise || [], capacity: Number(extra.capacity), linkedin: extra.linkedin || null,
      level_completed: COURSE_LEVEL_BY_PROGRAMME[extra.completed] || null, year_completed: extra.gradYear ? Number(extra.gradYear) : null
    })
  }
  try { await apiRegister(payload); return null } catch (e) { return errText(e) }
}

/* ---------- requests (C5) and mentorships (C6) ---------- */
// The server enforces every rule (50-1500 chars, 3 pending, capacity, one mentor...). We only show its message.
export async function submitRequest(sid, mid, message) {
  try { await apiCreateRequest(mid, message.trim()); await Promise.all([loadRequests(), apiMentors().then(r => r.items.forEach(upsertUser))]); return null } catch (e) { return errText(e) }
}
export async function withdraw(id) {
  try { await apiWithdraw(id); await loadRequests(); return null } catch (e) { return errText(e) }
}
// to = 'accepted' | 'rejected'; reason is optional (US-08).
export async function decide(id, mid, to, reason = '') {
  try {
    await apiDecide(id, to === 'accepted' ? 'accept' : 'reject', reason.trim())
    await Promise.all([loadRequests(), loadMentorships(), loadMe()])
    await Promise.allSettled([loadGoals()])
    return null
  } catch (e) { return errText(e) }
}
/* ---------- notifications (C13) ---------- */
export async function markRead(n) {
  if (n.read) return
  n.read = true
  if (!n.local) { try { await apiMarkRead(n.id) } catch (e) { n.read = false; toast(errText(e), 'err') } }
}
export async function markAllRead() {
  state.notifications.filter(n => n.userId === state.sessionId).forEach(n => { n.read = true })
  try { await apiMarkAllRead() } catch (e) { toast(errText(e), 'err'); await loadNotifications() }
}

// All scheduled work (request expiry, reminders, completing past sessions, auto-ending mentorships,
// anonymising deleted accounts) runs on the SERVER: `flask run-jobs` / `flask run-scheduler`
// (backend/app/services/jobs.py). The router still calls runExpiry() on navigation; it is a no-op.
export function runExpiry() { /* server-side - see backend/app/services/jobs.py */ }

/* ---------- goals (C7, US-10) ---------- */
export const VIS = [['me', 'Private (only me)'], ['all', 'All mentors (anonymous)'], ['mentor', 'Only my mentor']]
// Coordinators can see every goal that is not private (the server only returns those).
export const coordinatorGoals = () => state.goals.filter(g => g.visibility !== 'me')
export const openGoals = () => state.openGoalsList
const mut = async (fn, ...reloads) => {
  try { const out = await fn(); await Promise.allSettled([...reloads.map(r => r()), loadNotifications()]); return out === undefined ? null : out } catch (e) { return errText(e) }
}
export async function addGoal(sid, title, target, description = '', visibility = 'me', tags = []) {
  if (title.trim().length < 3) return 'Give the goal a title of at least 3 characters.'
  if (!target) return 'Choose a target date that is today or later.'
  return mut(async () => { await apiCreateGoal({ title: title.trim(), description: description.trim() || null, deadline: target, visibility: VIS_TO_API[visibility], tags }) }, loadGoals)
}
export async function updateGoal(id, patch) {
  const body = { title: patch.title, description: patch.description || null, deadline: patch.target, visibility: VIS_TO_API[patch.visibility], tags: patch.tags }
  return mut(async () => { await apiUpdateGoal(id, body) }, loadGoals)
}
export async function setGoalStatus(id, status) { return mut(async () => { await apiGoalStatus(id, GOAL_STATUS_TO_API[status]) }, loadGoals) }
export async function deleteGoal(id) { return mut(async () => { await apiDeleteGoal(id) }, loadGoals) }

/* ---------- availability (C8) and sessions (C9, US-12/US-13) ---------- */
const iso = v => new Date(v).toISOString()
function slotTimes(start, end) {
  const s = new Date(start), e = new Date(end)
  if (!start || !end || isNaN(s) || isNaN(e)) return 'Choose a start and end time.'
  if (e <= s) return 'The end time must be after the start time.'
  return null
}
export async function addSlot(mid, start, end) { const er = slotTimes(start, end); if (er) return er; return mut(async () => { await apiAddSlot(iso(start), iso(end)) }, loadAvailability) }
export async function updateSlot(id, mid, start, end) { const er = slotTimes(start, end); if (er) return er; return mut(async () => { await apiUpdateSlot(id, iso(start), iso(end)) }, loadAvailability) }
export async function removeSlot(id) { return mut(async () => { await apiRemoveSlot(id) }, loadAvailability) }
// A student REQUESTS a slot. It stays pending until the mentor confirms it.
export async function requestSession(slotId) { return mut(async () => { await apiBookSession(slotId) }, loadSessions, loadAvailability) }
export async function respondSession(id, mentorId, accept, reason = '') {
  return mut(async () => { await (accept ? apiConfirmSession(id) : apiDeclineSession(id, reason)) }, loadSessions, loadAvailability)
}
const part = (s, u) => s && (s.studentId === u || s.mentorId === u)
export const sessionsOf = u => state.sessions.filter(s => part(s, u)).sort((a, b) => a.start - b.start)
export async function cancelSession(id) { return mut(async () => { await apiCancelSession(id) }, loadSessions, loadAvailability) }
// A student's reschedule needs the mentor to confirm again; a mentor's change is confirmed straight away (server rule).
export async function rescheduleSession(id, actor, newSlotId) { return mut(async () => { await apiRescheduleSession(id, newSlotId) }, loadSessions, loadAvailability) }
export async function logNotes(id, actor, notes) {
  if (notes.trim().length < 10) return 'Write a short summary of at least 10 characters.'
  return mut(async () => { await apiSessionNotes(id, notes.trim()) }, loadSessions)
}
export async function logPastSession(msId, actor, date, time, notes) {
  if (!msId) return 'Choose a mentorship.'
  const start = new Date(`${date}T${time || '10:00'}`); if (!date || isNaN(start)) return 'Choose a date and time.'
  if (notes.trim().length < 10) return 'Write a short summary of at least 10 characters.'
  return mut(async () => { await apiLogSession({ mentoring_id: Number(msId), start_time: start.toISOString(), duration_minutes: 60, notes: notes.trim() }) }, loadSessions)
}
/* ---------- action items (C10) ---------- */
export async function addItem(id, actor, text, assignee) {
  if (!id) return 'Choose a completed session.'
  if (text.trim().length < 3) return 'Describe the action item (at least 3 characters).'
  return mut(async () => { await apiAddAction(id, text.trim(), assignee) }, loadSessions)
}
export async function deleteItem(sessionId, actor, itemId) { return mut(async () => { await apiDeleteAction(itemId) }, loadSessions) }
export async function toggleItem(sessionId, actorRole, itemId) {
  const s = state.sessions.find(x => x.id === sessionId), it = s && s.items.find(i => i.id === itemId)
  if (!it) return 'Action item not found.'
  return mut(async () => { await apiActionStatus(itemId, !it.done) }, loadSessions)
}
export const allItems = u => sessionsOf(u).filter(s => s.status === 'completed').flatMap(s => s.items.map(i => ({ ...i, sessionId: s.id, sessionStart: s.start, other: userById(s.studentId === u ? s.mentorId : s.studentId).name })))

/* ---------- feedback (C11, US-14) ---------- */
// Completed sessions the user has not given feedback on yet, newest first.
export const feedbackDue = u => state.sessions.filter(s => s.status === 'completed' && part(s, u) && !state.feedback.some(f => f.sessionId === s.id && f.fromId === u)).sort((a, b) => b.start - a.start)
export async function giveFeedback({ mentorshipId, kind, sessionId, scores, comments, isPublic }) {
  if (state.criteria.some(c => !(scores[c] >= 1 && scores[c] <= 5))) return 'Rate every criterion from 1 to 5.'
  if (comments.length > 500) return 'Comments are limited to 500 characters.'
  const body = { ...scoresToApi(scores), comments: comments.trim() }
  if (kind === 'session') {
    if (!sessionId) return 'Choose a completed session.'
    return mut(async () => { await apiSessionFeedback(sessionId, body) }, loadFeedback)
  }
  if (!mentorshipId) return 'Choose the mentorship.'
  return mut(async () => { await apiFinalFeedback(mentorshipId, { ...body, is_public: !!isPublic }) }, loadFeedback)
}
export async function editFeedback(id, actor, patch) {
  if (state.criteria.some(c => !(patch.scores[c] >= 1 && patch.scores[c] <= 5))) return 'Rate every criterion from 1 to 5.'
  if (patch.comments.length > 500) return 'Comments are limited to 500 characters.'
  return mut(async () => { await apiEditFeedback(id, { ...scoresToApi(patch.scores), comments: patch.comments.trim(), is_public: !!patch.isPublic }) }, loadFeedback)
}
// Stored without any user id on the server: anonymous.
export async function sendPlatformFeedback(text) {
  if (text.trim().length < 10) return 'Write at least 10 characters.'
  return mut(async () => { await apiSendPlatformFeedback(text.trim()) })
}
export const avgScore = f => { const v = Object.values(f.scores).filter(x => x != null); return v.length ? (v.reduce((a, b) => a + b, 0) / v.length).toFixed(1) : '–' }

/* ---------- tags, criteria (C3) ---------- */
export const approvedTags = () => state.tags.filter(t => t.status === 'approved').map(t => t.name)
export async function suggestTag(name) {
  const n = name.trim(); if (n.length < 2) return 'Tag names need at least 2 characters.'
  try { const t = await apiSuggestTag(n); if (me()?.role === 'admin') state.tags.push(toTag(t)); return null } catch (e) { return errText(e) }
}
export async function addTag(name) {
  const n = name.trim(); if (n.length < 2) return 'Tag names need at least 2 characters.'
  try { await apiAdminCreateTag(n); await loadTags(true); return null } catch (e) { return errText(e) }
}
export async function approveTag(id) { try { await apiAdminUpdateTag(id, { action: 'approve' }); await loadTags(true); return null } catch (e) { return errText(e) } }
export async function rejectTag(id) { try { await apiAdminUpdateTag(id, { action: 'reject' }); await loadTags(true); return null } catch (e) { return errText(e) } }
// No merge API exists (open decision D-07).
export function mergeTags(fromId, toId) {
  const a = state.tags.find(t => t.id === fromId), b = state.tags.find(t => t.id === toId); if (!a || !b || a === b) return 'Choose two different tags.'
  return 'Merging tags is not available yet (open decision D-07). Edit or reject the duplicate instead.'
}

/* ---------- reports (C12, US-15), accounts (C14, US-16) ---------- */
export const REPORT_CATS = REPORT_CATEGORIES.map(c => c[1])
export async function submitReport(reporterId, reportedId, category, description, evidence, keepAnonymous = false) {
  if (!reportedId) return 'Choose who you are reporting.'
  if (!category) return 'Choose a category.'
  if (description.trim().length < 20) return 'Describe what happened in at least 20 characters.'
  const key = (REPORT_CATEGORIES.find(c => c[1] === category) || [category])[0]
  const ms = mentorshipOf(reporterId, reportedId)
  return mut(async () => {
    await apiCreateReport({ reported_user_id: Number(reportedId), category: key, description: description.trim(), mentoring_id: ms ? Number(ms.id) : null, attachment: evidence || null, keep_anonymous: !!keepAnonymous })
  }, loadReports)
}
export async function updateReport(id, status, action) {
  return mut(async () => { await apiAdminUpdateReport(id, { status: REPORT_STATUS_TO_API[status], actions: action || null }) }, loadReports)
}
// Admin block / unblock (server closes pending requests and ends mentorships of a blocked user).
export async function setActive(userId, active, admin, reason = '') {
  const u = userById(userId)
  const err = await mut(async () => { upsertUser(await apiSetUserStatus(userId, active ? 'active' : 'deactive', reason)) }, loadRequests, loadMentorships)
  if (!err) log(admin, `${active ? 'Reactivated' : 'Blocked'} ${u.name}`)
  return err
}
// Mentor verification is saved on the server (admin only). The server also notifies the mentor.
export async function verifyMentor(id, admin) {
  try { upsertUser(await apiVerifyMentor(id, 'verified')); log(admin, `Verified mentor ${userById(id).name}`); return null } catch (e) { return errText(e) }
}
// Withdraws pending requests, ends mentorships and schedules anonymisation after 30 days (server).
export async function requestDeletion() { try { await apiRequestDeletion(); return null } catch (e) { return errText(e) } }

/* ---------- matching, coordination (C15, US-11) ---------- */
// The coordinator suggests a mentor: this creates a request the mentor still has to accept (M2 C5).
export async function assignMentor(studentId, mentorId) {
  const m = userById(mentorId)
  if (m.paused) return 'This mentor has paused new requests.'
  if (openSlots(m) < 1) return '409 Conflict: this mentor has no open place, so the assignment was blocked.'
  const msg = 'The programme coordinator suggested this match based on the student\'s interests and your expertise. Please review and reply.'
  return mut(async () => { await apiCreateRequest(mentorId, msg, studentId) }, loadRequests, loadInsights, () => apiMentors().then(r => r.items.forEach(upsertUser)))
}
// Coordinator groups and messages have no table in the M2 design: browser-only.
export function assignGroup(coordId, msId) { const g = state.groups[coordId] || (state.groups[coordId] = []); if (!g.includes(msId)) g.push(msId) }
export function unassignGroup(coordId, msId) { state.groups[coordId] = (state.groups[coordId] || []).filter(x => x !== msId) }
export function contactStudent(coord, studentId, text) {
  if (text.trim().length < 10) return 'Write a message of at least 10 characters.'
  state.messages.push({ id: uid('msg'), fromId: coord.id, toId: studentId, text: text.trim(), at: Date.now() }); return null
}
export const stuckRequests = () => state.stuck
export const unmatchedStudents = () => state.unmatched
export const supplyDemandRows = () => state.supplyDemandRows

/* ---------- account details ---------- */
export const usernameOk = v => /^[a-z0-9_]{3,20}$/.test(v)
export const usernameTaken = (v, exceptId) => state.users.some(u => u.id !== exceptId && (u.username || '').toLowerCase() === v.toLowerCase())
export async function setUsername(id, v) {
  const n = v.trim().toLowerCase()
  if (!usernameOk(n)) return 'Username must be 3 to 20 characters: lowercase letters, numbers or underscores.'
  return saveProfile({ username: n })
}
export async function changePassword(id, current, next) {
  if (!(next.length >= 8 && /[A-Za-z]/.test(next) && /\d/.test(next))) return 'The new password needs at least 8 characters, with letters and numbers.'
  if (next === current) return 'Choose a password that is different from the current one.'
  try { await apiChangePassword(current, next); return null } catch (e) { return errText(e) }
}
export async function setPhoto(id, dataUrl) { const err = await saveProfile({ photo: dataUrl || '' }); if (err) toast(err, 'err'); return err }
// Coordinator to-do list: browser-only (no table in the M2 design; open decision D-06).
const todosOf = id => (state.todos[id] || (state.todos[id] = []))
export const userTodos = id => state.todos[id] || []
export function addTodo(id, text) { if (text.trim().length < 2) return 'Write a short task.'; todosOf(id).push({ id: uid('t'), text: text.trim(), done: false }); return null }
export const toggleTodo = (id, tid) => { const t = todosOf(id).find(x => x.id === tid); if (t) t.done = !t.done }
export const removeTodo = (id, tid) => { state.todos[id] = todosOf(id).filter(x => x.id !== tid) }
