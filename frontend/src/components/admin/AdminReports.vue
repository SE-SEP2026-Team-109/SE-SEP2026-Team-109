<template>
  <section class="reports"><p v-if="!state.reports.length" class="card empty">No reports have been submitted.</p>
    <article v-for="r in state.reports" :key="r.id" class="card"><div class="row between"><h3>{{ r.category }}</h3><span class="badge" :class="r.status === 'resolved' ? 'accepted' : r.status === 'review' ? 'pending' : r.status === 'dismissed' ? '' : 'rejected'">{{ lbl[r.status] }}</span></div>
      <p class="muted">Reported by {{ r.reporterId ? userById(r.reporterId).name : 'an anonymous user' }} about {{ userById(r.reportedId).name }} · {{ fmt(r.createdAt) }}</p><p>{{ r.description }}</p>
      <p v-if="r.evidence" class="note">Evidence: {{ r.evidence }} (file name only)</p>
      <div class="two-col"><div><label :for="'s' + r.id">Status</label><select :id="'s' + r.id" v-model="r.status" @change="save(r, 'Report updated: ' + lbl[r.status])"><option value="open">Open</option><option value="review">Under review</option><option value="resolved">Resolved</option><option value="dismissed">Dismissed</option></select></div>
        <div><label :for="'a' + r.id">Action taken</label><input :id="'a' + r.id" v-model="r.action" placeholder="e.g. Spoke to the mentor" @change="save(r, 'Action recorded')" /></div></div></article></section>
</template>
<script setup>
import { state, userById, updateReport, toast } from '../../composables/useStore'
import { fmt } from '../../utils/helpers'
const lbl = { open: 'Open', review: 'Under review', resolved: 'Resolved', dismissed: 'Dismissed' }
// Saved on the server; the reporter is notified of status changes but never sees the action notes.
const save = async (r, msg) => { const e = await updateReport(r.id, r.status, r.action); e ? toast(e, 'err') : toast(msg) }
</script>
