// Adapters: translate backend JSON (snake_case, numeric ids, ISO dates, enum values) into the
// object shapes the existing pages already use (camelCase, string ids, millisecond timestamps,
// UI labels). Keeping all translation here means the pages did not have to change.
import { DEGREE_BY_COURSE, PROGRAMME_BY_COURSE_LEVEL, EMPLOYMENT_BY_STUDENT_TYPE } from '../utils/helpers'

const ms = iso => (iso ? Date.parse(iso) : null)
export const sid = v => (v === null || v === undefined ? v : String(v)) // ids are strings in the UI (route params are strings)

export function toUser(d) {
  const u = {
    id: sid(d.id), role: d.role, name: d.name || d.username || 'Unnamed user', username: d.username || '',
    email: d.email || '', phone: d.phone || '', photo: d.photo || '', status: d.status,
    active: d.status === 'active', deletionRequestedAt: d.status === 'to_be_deleted' ? ms(d.delete_time) || Date.now() : undefined,
    tags: (d.tags || []).map(t => t.name)
  }
  if (d.student) {
    const s = d.student
    Object.assign(u, {
      programme: s.courselevel ? (PROGRAMME_BY_COURSE_LEVEL[s.courselevel] || '') : 'Foundation',
      degree: DEGREE_BY_COURSE[s.course] || '', employment: EMPLOYMENT_BY_STUDENT_TYPE[s.type] || '',
      rollNo: s.rollno || '', needs: s.mneeds || '', careergoal: s.careergoal || '',
      interests: u.tags, skills: (s.skills || []).map(k => ({ name: k.name, level: k.level || 1, want: !!k.want }))
    })
  } else if (d.role === 'student') Object.assign(u, { programme: '', interests: [], needs: '', skills: [] })
  if (d.mentor) {
    const m = d.mentor
    Object.assign(u, {
      title: m.designation || '', company: m.company || '', years: m.experience || 0, industry: m.industry || '',
      careerArea: m.career_area || '', bio: m.bio || '', expertise: u.tags, support: m.support_types || [],
      capacity: m.capacity, paused: !!m.pause, verified: m.veri_status === 'verified', verification: m.veri_status,
      completed: PROGRAMME_BY_COURSE_LEVEL[m.level_completed] || '', gradYear: m.year_completed, linkedin: m.linkedin || '',
      activeCount: m.active_mentees
    })
  } else if (d.role === 'mentor') Object.assign(u, { title: '', company: '', years: 0, industry: '', bio: '', expertise: [], support: [], capacity: 0, paused: false, verified: false })
  return u
}

export const toHistory = h => ({ from: h.from, to: h.to, actor: h.actor, at: ms(h.at) })

export const toRequest = d => ({
  id: sid(d.id), studentId: sid(d.sid), mentorId: sid(d.mid), status: d.status,
  message: d.student_message || '', reason: d.mentor_response || '',
  createdAt: ms(d.created_on), expiresAt: ms(d.expires_on), source: d.req_source,
  history: (d.history || []).map(toHistory)
})

export const toMentorship = d => ({
  id: sid(d.id), studentId: sid(d.sid), mentorId: sid(d.mid), active: d.status === 'active', since: ms(d.start),
  end: ms(d.end), by: d.assigned_by ? 'Coordinator' : 'Mentor',
  studentEndRequestedAt: ms(d.student_end_requested_at), mentorEndRequestedAt: ms(d.mentor_end_requested_at)
})

export const toNotification = (d, userId) => ({ id: sid(d.id), userId, text: d.message, link: d.link, read: !!d.read, at: ms(d.created_at) })

export const toTag = d => ({ id: sid(d.id), name: d.name, type: d.type, status: d.approved === false ? 'suggested' : 'approved' })

// ================= Sprint 2 adapters =================
// Goal visibility: UI codes (me / all / mentor) <-> API values. 'public' is shown like 'all'.
export const VIS_TO_API = { me: 'private', all: 'mentors', mentor: 'mentorship_only' }
const VIS_FROM_API = { private: 'me', mentors: 'all', public: 'all', mentorship_only: 'mentor' }
export const GOAL_STATUS_TO_API = { todo: 'todo', doing: 'in_progress', done: 'done' }
const GOAL_STATUS_FROM_API = { todo: 'todo', in_progress: 'doing', done: 'done' }
export const toGoal = d => ({
  id: sid(d.id), studentId: sid(d.student_id), alias: d.student_alias, mentorshipId: sid(d.mentoring_id),
  title: d.title, description: d.description || '', target: d.deadline, status: GOAL_STATUS_FROM_API[d.status] || d.status,
  visibility: VIS_FROM_API[d.visibility] || 'me', tags: d.tags || [], createdAt: ms(d.created_on)
})

// Slot status for the pages: open (free), pending (a session request holds it), booked (confirmed session).
export const toSlot = d => ({
  id: sid(d.id), mentorId: sid(d.mentor_id), start: ms(d.start_time), end: ms(d.end_time),
  status: d.booking || (d.status === 'available' ? 'open' : 'closed'), sessionId: sid(d.session_id)
})

const SESSION_STATUS = { pending: 'requested', scheduled: 'scheduled', rescheduled: 'scheduled', cancelled: 'cancelled', completed: 'completed', declined: 'declined' }
export const toAction = d => ({ id: sid(d.id), sessionId: sid(d.session_id), text: d.item, done: !!d.done, assignee: d.assigned_to, createdBy: sid(d.created_by_user) })
export const toSession = d => ({
  id: sid(d.id), mentorshipId: sid(d.mentoring_id), studentId: sid(d.student?.id), mentorId: sid(d.mentor?.id), slotId: sid(d.slot_id),
  start: ms(d.start_time), end: ms(d.end_time), status: SESSION_STATUS[d.status] || d.status, notes: d.notes || '',
  reason: d.mentor_response || '', items: (d.action_items || []).map(toAction)
})

// Feedback criteria labels used by the pages <-> API score keys.
export const CRITERIA = { Communication: 'communication', Helpfulness: 'helpfulness', Preparedness: 'preparedness' }
export const scoresToApi = s => Object.fromEntries(Object.entries(CRITERIA).map(([label, key]) => [key, s[label]]))
// The giver is known only to the giver; receivers and staff see feedback anonymously (fromId null).
export const toFeedback = (d, viewerId, receiverId) => ({
  id: sid(d.id), kind: d.kind, mentorshipId: sid(d.mentoring_id), sessionId: sid(d.session_id),
  fromId: d.given_by_me ? viewerId : null, toId: sid(d.receiver_id) || receiverId || null,
  scores: Object.fromEntries(Object.entries(CRITERIA).map(([label, key]) => [label, d.scores?.[key]])),
  comments: d.comments || '', isPublic: !!d.is_public, createdAt: ms(d.created_on)
})
export const toPlatformFeedback = d => ({ id: sid(d.id), text: d.comments, at: ms(d.created_on) })

// Report categories (labels shown in the form) and statuses.
export const REPORT_CATEGORIES = [['inappropriate_language', 'Inappropriate language'], ['harassment', 'Harassment'], ['mentor_stopped_replying', 'Mentor stopped replying'],
  ['asking_for_personal_favours', 'Asking for personal favours'], ['privacy_concern', 'Privacy concern'], ['others', 'Other']]
const REPORT_STATUS = { pending: 'open', in_review: 'review', resolved: 'resolved', dismissed: 'dismissed' }
export const REPORT_STATUS_TO_API = { open: 'pending', review: 'in_review', resolved: 'resolved', dismissed: 'dismissed' }
export const toReport = (d, reporterId) => ({
  id: sid(d.id), reporterId: d.reporter_id !== undefined ? sid(d.reporter_id) : reporterId, reportedId: sid(d.reported_user_id),
  category: (REPORT_CATEGORIES.find(c => c[0] === d.category) || [0, d.category])[1], description: d.description, evidence: d.attachment || '',
  status: REPORT_STATUS[d.status] || 'open', action: d.actions || '', anonymous: !!d.keep_anonymous, createdAt: ms(d.created_on)
})

// Unmatched students for coordinators arrive anonymised (alias, no name/email).
export const toAnonStudent = d => ({
  id: sid(d.student_id), name: d.alias, alias: d.alias, role: 'student', programme: d.courselevel ? (PROGRAMME_BY_COURSE_LEVEL[d.courselevel] || '') : 'Foundation',
  interests: d.interests || [], needs: d.needs || ''
})
export const toStuck = d => ({ id: sid(d.id), ref: 'REQ-' + d.id, status: d.status, ageDays: d.age_days, daysLeft: d.days_left, reminded: d.reminded })
export const toSupplyRow = d => ({ a: d.area, demand: d.demand, supply: d.free_places })
