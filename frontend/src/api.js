// Central API client for the MentorConnect Flask backend.
//
// Every call to the backend goes through `request()` so that:
//  - the base URL is configured in one place (VITE_API_BASE, default "/api", which the
//    Vite dev server proxies to Flask on http://127.0.0.1:5000 - see vite.config.js),
//  - the JWT is attached automatically as "Authorization: Bearer <token>",
//  - errors always become an `ApiError` with a readable message and the HTTP status,
//  - an expired/invalid token (401) signs the user out once, everywhere.
//
// The original exported function names (apiLogin, apiMe, apiRegister, apiGetProfile,
// apiUpdateProfile) written by Abhinava are kept.

const API_BASE = import.meta.env.VITE_API_BASE || '/api'
const TOKEN_KEY = 'mentorconnect_token'

export class ApiError extends Error {
  constructor(message, status, details) { super(message); this.status = status; this.details = details }
}

export const getToken = () => { try { return localStorage.getItem(TOKEN_KEY) } catch (e) { return null } }
export const setToken = t => { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) } catch (e) { /* storage unavailable */ } }

let onUnauthorized = () => {}
export const setUnauthorizedHandler = fn => { onUnauthorized = fn }

export async function request(method, path, body) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res
  try {
    res = await fetch(API_BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch (e) {
    throw new ApiError('Cannot reach the MentorConnect server. Is the backend running?', 0)
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const message = data?.error?.message || data?.detail || `Request failed (${res.status})`
    if (res.status === 401 && token) onUnauthorized(message)
    throw new ApiError(message, res.status, data?.error?.details)
  }
  return data
}

export const api = {
  get: path => request('GET', path),
  post: (path, body = {}) => request('POST', path, body),
  put: (path, body = {}) => request('PUT', path, body),
  patch: (path, body = {}) => request('PATCH', path, body),
  del: path => request('DELETE', path)
}

// ---- C1 Auth ----
export const apiRegister = payload => api.post('/auth/register', payload)
export const apiLogin = (email, password) => api.post('/auth/login', { email, password })
export const apiMe = () => api.get('/auth/me')
export const apiChangePassword = (current_password, new_password) => api.post('/auth/change-password', { current_password, new_password })
// ---- C2 Profile ----
export const apiGetProfile = () => api.get('/profile/me')
export const apiUpdateProfile = updates => api.put('/profile/me', updates)
export const apiSetMyTags = names => api.put('/profile/me/tags', { names })
// ---- C3 Tags ----
export const apiTags = () => api.get('/tags')
export const apiAdminTags = () => api.get('/admin/tags')
export const apiSuggestTag = name => api.post('/tags/suggest', { name })
export const apiAdminCreateTag = name => api.post('/admin/tags', { name })
export const apiAdminUpdateTag = (id, body) => api.patch(`/admin/tags/${id}`, body)
// ---- C4 Directory ----
export const apiMentors = (params = {}) => api.get('/mentors?' + new URLSearchParams({ page_size: 100, ...params }))
// ---- C5 Requests ----
export const apiRequests = () => api.get('/requests')
export const apiCreateRequest = (mentor_id, student_message, student_id) => api.post('/requests', { mentor_id: Number(mentor_id), student_message, ...(student_id ? { student_id: Number(student_id) } : {}) })
export const apiWithdraw = id => api.post(`/requests/${id}/withdraw`)
export const apiDecide = (id, action, reason) => api.post(`/requests/${id}/decision`, { action, reason: reason || null })
// ---- C6 Mentoring ----
export const apiMentoring = () => api.get('/mentoring')
// ---- C13 Notifications ----
export const apiNotifications = () => api.get('/notifications')
export const apiMarkRead = id => api.patch(`/notifications/${id}/read`)
export const apiMarkAllRead = () => api.patch('/notifications/read-all')
// ---- Admin ----
export const apiAdminUsers = () => api.get('/admin/users')
export const apiVerifyMentor = (id, status = 'verified') => api.patch(`/admin/mentors/${id}/verification`, { status })

// ================= Sprint 2 (US-09 to US-16) =================
// ---- C7 Goals ----
export const apiGoals = () => api.get('/goals')
export const apiCreateGoal = body => api.post('/goals', body)
export const apiUpdateGoal = (id, body) => api.put(`/goals/${id}`, body)
export const apiGoalStatus = (id, status) => api.patch(`/goals/${id}/status`, { status })
export const apiDeleteGoal = id => api.del(`/goals/${id}`)
export const apiOpenGoals = () => api.get('/goals/open')
export const apiStudentGoals = studentId => api.get(`/students/${studentId}/goals`)
// ---- C8 Availability ----
export const apiMySlots = () => api.get('/availability')
export const apiAddSlot = (start_time, end_time) => api.post('/availability', { start_time, end_time })
export const apiUpdateSlot = (id, start_time, end_time) => api.put(`/availability/${id}`, { start_time, end_time })
export const apiRemoveSlot = id => api.del(`/availability/${id}`)
export const apiMentorSlots = mentorId => api.get(`/mentors/${mentorId}/availability`)
// ---- C9 Sessions ----
export const apiSessions = () => api.get('/sessions')
export const apiBookSession = slot_id => api.post('/sessions', { slot_id: Number(slot_id) })
export const apiLogSession = body => api.post('/sessions/log', body)
export const apiConfirmSession = id => api.post(`/sessions/${id}/confirm`)
export const apiDeclineSession = (id, reason) => api.post(`/sessions/${id}/decline`, { reason: reason || null })
export const apiCancelSession = id => api.post(`/sessions/${id}/cancel`)
export const apiRescheduleSession = (id, slot_id) => api.post(`/sessions/${id}/reschedule`, { slot_id: Number(slot_id) })
export const apiSessionNotes = (id, notes) => api.put(`/sessions/${id}/notes`, { notes })
// ---- C10 Action items ----
export const apiAddAction = (sessionId, item, assigned_to) => api.post(`/sessions/${sessionId}/actions`, { item, assigned_to })
export const apiActionStatus = (id, done) => api.patch(`/actions/${id}/status`, { done })
export const apiDeleteAction = id => api.del(`/actions/${id}`)
// ---- C11 Feedback ----
export const apiSessionFeedback = (sessionId, body) => api.post(`/sessions/${sessionId}/feedback`, body)
export const apiFinalFeedback = (mentoringId, body) => api.post(`/mentoring/${mentoringId}/feedback`, body)
export const apiEditFeedback = (id, body) => api.put(`/feedback/${id}`, body)
export const apiMyFeedback = () => api.get('/feedback/mine')
export const apiMentorFeedback = mentorId => api.get(`/mentors/${mentorId}/feedback`)
export const apiStaffFeedback = () => api.get('/admin/feedback')
export const apiSendPlatformFeedback = comments => api.post('/platform-feedback', { comments })
export const apiPlatformFeedback = () => api.get('/platform-feedback')
// ---- C12 Reports ----
export const apiCreateReport = body => api.post('/reports', body)
export const apiMyReports = () => api.get('/reports/mine')
export const apiAdminReports = () => api.get('/admin/reports')
export const apiAdminUpdateReport = (id, body) => api.patch(`/admin/reports/${id}`, body)
// ---- C14 Account lifecycle ----
export const apiDeletionImpact = () => api.get('/account/deletion-impact')
export const apiRequestDeletion = () => api.post('/account/deletion-request', { confirm: true })
export const apiSetUserStatus = (id, status, reason) => api.patch(`/admin/users/${id}/status`, { status, reason: reason || null })
// ---- C15 Insights and matching ----
export const apiStats = () => api.get('/insights/stats')
export const apiSupplyDemand = () => api.get('/insights/supply-demand')
export const apiStuckRequests = () => api.get('/insights/stuck-requests')
export const apiUnmatchedStudents = () => api.get('/matching/students')
export const apiCandidates = studentId => api.get(`/matching/candidates?student=${studentId}`)
