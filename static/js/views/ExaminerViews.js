import { apiFetch, notify, runWithFlag, statusBadge } from "../api.js";

export const ExaminerDashboardView = {
  data() {
    return { loading: true, stats: {}, pendingCandidates: [] };
  },
  computed: {
    kpiCards() {
      return [
        { label: "Assigned Exams", value: this.stats.assigned_examinations || 0, tone: "" },
        { label: "Created Slots", value: this.stats.created_slots || 0, tone: "kpi-info" },
        { label: "Pending Evals", value: this.stats.pending_evaluations || 0, tone: "kpi-warning" },
        { label: "Completed Evals", value: this.stats.completed_evaluations || 0, tone: "kpi-success" },
      ];
    },
  },
  created() {
    runWithFlag(this, "loading", async () => {
      const data = await apiFetch("/api/examiner/dashboard");
      this.stats = data.stats || {};
      this.pendingCandidates = data.pending_candidates || [];
    });
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-4">
        <h3 class="fw-bold mb-0">Examiner Dashboard</h3>
        <div class="d-flex gap-2">
          <router-link to="/examiner/slots" class="btn btn-primary btn-sm">Manage Slots</router-link>
          <router-link to="/examiner/candidates" class="btn btn-outline-success btn-sm">Evaluate Candidates</router-link>
        </div>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <template v-else>
        <div class="row g-3 mb-4">
          <div class="col-6 col-lg-3" v-for="card in kpiCards" :key="card.label">
            <div class="card border-0 shadow-sm kpi-card h-100" :class="card.tone">
              <div class="card-body">
                <div class="text-muted small">{{ card.label }}</div>
                <div class="fs-3 fw-bold">{{ card.value }}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="card border-0 shadow-sm">
          <div class="card-header bg-white fw-bold d-flex justify-content-between">
            <span>Pending Candidates</span>
            <router-link to="/examiner/candidates" class="small">View All</router-link>
          </div>
          <div v-if="!pendingCandidates.length" class="p-4 text-center text-muted small">No pending evaluations.</div>
          <table v-else class="table table-hover align-middle mb-0 small">
            <thead class="table-light"><tr><th>Student</th><th>Examination</th><th>Slot</th><th class="text-end">Action</th></tr></thead>
            <tbody>
              <tr v-for="c in pendingCandidates" :key="c.booking_id">
                <td><div class="fw-semibold">{{ c.student_name }}</div><small class="text-muted">{{ c.student_email }}</small></td>
                <td>{{ c.examination_title }}</td>
                <td>{{ c.slot_date }} ({{ c.start_time }}-{{ c.end_time }})</td>
                <td class="text-end"><router-link to="/examiner/candidates" class="btn btn-sm btn-primary">Evaluate</router-link></td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
  `,
};

export const ExaminerExamsView = {
  data() {
    return { loading: true, examinations: [] };
  },
  created() {
    this.loadExams();
  },
  methods: {
    statusBadge,
    loadExams() {
      return runWithFlag(this, "loading", async () => {
        const data = await apiFetch("/api/examiner/examinations");
        this.examinations = data.examinations || [];
      });
    },
    async markCompleted(examId) {
      if (!window.confirm("Mark examination Completed?")) return;
      try {
        const data = await apiFetch(`/api/examiner/examinations/${examId}/complete`, { method: "POST" });
        notify(data.message, "success");
        await this.loadExams();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h3 class="fw-bold mb-0">Assigned Examinations</h3>
        <router-link to="/examiner/slots" class="btn btn-primary btn-sm">Manage Slots</router-link>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <div v-else-if="!examinations.length" class="card card-body text-center text-muted">No assigned examinations.</div>
      <div v-else class="d-flex flex-column gap-3">
        <div v-for="exam in examinations" :key="exam.id" class="card border-0 shadow-sm">
          <div class="card-body small">
            <div class="d-flex justify-content-between mb-2">
              <div>
                <span class="badge text-bg-light border text-dark me-1">{{ exam.course_code }}</span>
                <span class="badge text-bg-primary me-1">{{ exam.exam_type }}</span>
                <span class="badge" :class="statusBadge(exam.status)">{{ exam.status }}</span>
              </div>
              <span class="text-muted">Date: <strong>{{ exam.exam_date }}</strong> &middot; Max: {{ exam.max_marks }}</span>
            </div>
            <h6 class="fw-bold mb-1">{{ exam.title }}</h6>
            <div class="text-muted mb-2">
              Window: {{ exam.slot_creation_start || 'Open' }}..{{ exam.slot_creation_end || 'Open' }}
              &middot; Slots: {{ exam.my_slot_count }}
              &middot; Pending: {{ exam.my_pending_evaluations }}
            </div>
            <div v-if="exam.rubrics && exam.rubrics.length" class="mb-2">
              <span v-for="r in exam.rubrics" :key="r.id" class="badge text-bg-light border text-dark me-1">{{ r.criterion }} ({{ r.max_marks }}m)</span>
            </div>
            <div class="d-flex gap-2">
              <router-link v-if="exam.status === 'Slot Creation'" to="/examiner/slots" class="btn btn-sm btn-outline-primary">Add Slots</router-link>
              <router-link to="/examiner/candidates" class="btn btn-sm btn-outline-secondary">Candidates</router-link>
              <button v-if="exam.status !== 'Completed' && exam.status !== 'Draft'" class="btn btn-sm btn-outline-success ms-auto" @click="markCompleted(exam.id)">Mark Completed</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const ExaminerSlotsView = {
  data() {
    return {
      loading: true,
      saving: false,
      slots: [],
      examinations: [],
      editingSlotId: null,
      form: { examination_id: "", slot_date: "", start_time: "10:00", end_time: "10:30", capacity: 3, meeting_link: "" },
    };
  },
  computed: {
    editableExams() {
      return this.examinations.filter((exam) => exam.status === "Slot Creation");
    },
  },
  created() {
    this.loadAll();
  },
  methods: {
    statusBadge,
    loadAll() {
      return runWithFlag(this, "loading", async () => {
        const [slotsData, examsData] = await Promise.all([
          apiFetch("/api/examiner/slots"),
          apiFetch("/api/examiner/examinations"),
        ]);
        this.slots = slotsData.slots || [];
        this.examinations = examsData.examinations || [];
      });
    },
    startEdit(slot) {
      this.editingSlotId = slot.id;
      this.form = {
        examination_id: String(slot.examination_id),
        slot_date: slot.slot_date,
        start_time: slot.start_time,
        end_time: slot.end_time,
        capacity: slot.capacity,
        meeting_link: slot.meeting_link || "",
      };
    },
    cancelEdit() {
      this.editingSlotId = null;
      this.form = { examination_id: "", slot_date: "", start_time: "10:00", end_time: "10:30", capacity: 3, meeting_link: "" };
    },
    async submitSlot() {
      await runWithFlag(this, "saving", async () => {
        const url = this.editingSlotId ? `/api/examiner/slots/${this.editingSlotId}` : "/api/examiner/slots";
        const body = {
          slot_date: this.form.slot_date,
          start_time: this.form.start_time,
          end_time: this.form.end_time,
          capacity: Number(this.form.capacity),
          meeting_link: this.form.meeting_link,
        };
        if (!this.editingSlotId) body.examination_id = Number(this.form.examination_id);

        const method = this.editingSlotId ? "PUT" : "POST";
        await apiFetch(url, { method, body });
        notify(this.editingSlotId ? "Slot updated." : "Slot created.", "success");
        this.cancelEdit();
        await this.loadAll();
      });
    },
    async deleteSlot(slotId) {
      if (!window.confirm("Delete this slot?")) return;
      try {
        await apiFetch(`/api/examiner/slots/${slotId}`, { method: "DELETE" });
        notify("Slot deleted.", "success");
        await this.loadAll();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">My Slots</h3>

      <div class="card border-0 shadow-sm mb-4">
        <div class="card-header bg-white d-flex justify-content-between align-items-center small fw-bold">
          <span>{{ editingSlotId ? 'Edit Slot #' + editingSlotId : 'Create Slot' }}</span>
          <button v-if="editingSlotId" class="btn btn-sm btn-outline-secondary" @click="cancelEdit">Cancel</button>
        </div>
        <div class="card-body">
          <form class="row g-2 small" @submit.prevent="submitSlot">
            <div class="col-md-4">
              <select v-model="form.examination_id" class="form-select form-select-sm" :disabled="Boolean(editingSlotId)" required>
                <option value="">Select examination...</option>
                <option v-for="e in editableExams" :key="e.id" :value="String(e.id)">{{ e.course_code }} - {{ e.title }} ({{ e.exam_date }})</option>
              </select>
            </div>
            <div class="col-md-2"><input v-model="form.slot_date" type="date" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><input v-model="form.start_time" type="time" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><input v-model="form.end_time" type="time" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><input v-model.number="form.capacity" type="number" min="1" max="50" class="form-control form-control-sm" required /></div>
            <div class="col-md-9"><input v-model.trim="form.meeting_link" type="url" class="form-control form-control-sm" placeholder="Meeting link" /></div>
            <div class="col-md-3">
              <button class="btn btn-primary btn-sm w-100" type="submit" :disabled="saving || (!editingSlotId && !editableExams.length)">
                {{ editingSlotId ? 'Update Slot' : 'Create Slot' }}
              </button>
            </div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="table-responsive">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr><th>Examination</th><th>Phase</th><th>Date &amp; Time</th><th>Booked/Cap</th><th>Status</th><th class="text-end">Actions</th></tr>
            </thead>
            <tbody>
              <tr v-if="loading"><td colspan="6" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!slots.length"><td colspan="6" class="text-center py-4 text-muted">No slots created.</td></tr>
              <tr v-else v-for="s in slots" :key="s.id">
                <td><strong>{{ s.exam_title }}</strong> <span class="badge text-bg-light border text-dark">{{ s.course_code }}</span></td>
                <td><span class="badge" :class="statusBadge(s.exam_status)">{{ s.exam_status }}</span></td>
                <td>{{ s.slot_date }} ({{ s.start_time }}-{{ s.end_time }})</td>
                <td>{{ s.active_booked_count }} / {{ s.capacity }}</td>
                <td><span class="badge" :class="statusBadge(s.status)">{{ s.status }}</span></td>
                <td class="text-end">
                  <template v-if="s.can_edit">
                    <button class="btn btn-sm btn-outline-primary me-1" @click="startEdit(s)">Edit</button>
                    <button class="btn btn-sm btn-outline-danger" @click="deleteSlot(s.id)">Delete</button>
                  </template>
                  <span v-else class="text-muted">Locked</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `,
};

export const ExaminerCandidatesView = {
  data() {
    return { loading: true, submitting: false, candidates: [], active: null, statusFilter: "", scores: {}, remarks: "" };
  },
  computed: {
    calculatedTotal() {
      if (!this.active || !this.active.rubrics) return 0;
      let total = 0;
      for (const rubric of this.active.rubrics) {
        total += Number(this.scores[rubric.id] || 0);
      }
      return total;
    },
  },
  created() {
    this.loadCandidates();
  },
  methods: {
    statusBadge,
    loadCandidates() {
      return runWithFlag(this, "loading", async () => {
        const query = this.statusFilter ? `?status=${encodeURIComponent(this.statusFilter)}` : "";
        const data = await apiFetch(`/api/examiner/candidates${query}`);
        this.candidates = data.candidates || [];
      });
    },
    openEvaluation(candidate) {
      this.active = candidate;
      this.remarks = candidate.remarks || "";
      this.scores = {};
      for (const rubric of candidate.rubrics || []) {
        this.scores[rubric.id] = 0;
      }
    },
    async submitEvaluation() {
      await runWithFlag(this, "submitting", async () => {
        const scoreList = [];
        for (const rubric of this.active.rubrics || []) {
          scoreList.push({ rubric_id: rubric.id, marks_awarded: Number(this.scores[rubric.id] || 0) });
        }

        await apiFetch(`/api/examiner/evaluate/${this.active.booking_id}`, {
          method: "POST",
          body: { remarks: this.remarks, scores: scoreList },
        });
        notify("Evaluation saved.", "success");
        this.active = null;
        await this.loadCandidates();
      });
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h3 class="fw-bold mb-0">Candidates</h3>
        <select v-model="statusFilter" class="form-select form-select-sm" style="width:200px" @change="loadCandidates">
          <option value="">All Statuses</option>
          <option value="Booked">Pending</option>
          <option value="Completed">Evaluated</option>
        </select>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="table-responsive">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr><th>Student</th><th>Examination</th><th>Slot</th><th>Status</th><th>Marks</th><th class="text-end">Action</th></tr>
            </thead>
            <tbody>
              <tr v-if="loading"><td colspan="6" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!candidates.length"><td colspan="6" class="text-center py-4 text-muted">No candidates found.</td></tr>
              <tr v-else v-for="c in candidates" :key="c.booking_id">
                <td><strong>{{ c.student_name }}</strong><div class="text-muted">{{ c.student_email }}</div></td>
                <td>{{ c.examination_title }} <span class="badge text-bg-light border text-dark">{{ c.course_code }}</span></td>
                <td>{{ c.slot_date }} ({{ c.start_time }}-{{ c.end_time }})</td>
                <td><span class="badge" :class="statusBadge(c.booking_status)">{{ c.booking_status }}</span></td>
                <td>{{ c.total_marks !== null ? c.total_marks + ' / ' + c.exam_max_marks : '-' }}</td>
                <td class="text-end">
                  <button v-if="c.booking_status === 'Booked'" class="btn btn-sm btn-primary" @click="openEvaluation(c)">Evaluate</button>
                  <span v-else class="badge text-bg-light border text-dark">Evaluated</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="active" class="card border-primary shadow mt-4">
        <div class="card-header bg-primary text-white d-flex justify-content-between">
          <strong>Evaluate: {{ active.student_name }} ({{ active.examination_title }})</strong>
          <button type="button" class="btn-close btn-close-white" @click="active = null"></button>
        </div>
        <div class="card-body">
          <form @submit.prevent="submitEvaluation" class="row g-3 small">
            <div v-for="r in active.rubrics" :key="r.id" class="col-md-6">
              <label class="form-label fw-semibold">{{ r.criterion }} (Max: {{ r.max_marks }})</label>
              <input v-model.number="scores[r.id]" type="number" step="0.5" min="0" :max="r.max_marks" class="form-control form-control-sm" required />
            </div>
            <div class="col-12"><strong>Total: {{ calculatedTotal }} / {{ active.exam_max_marks }}</strong></div>
            <div class="col-12"><textarea v-model.trim="remarks" rows="2" class="form-control form-control-sm" placeholder="Remarks"></textarea></div>
            <div class="col-12 text-end"><button type="submit" class="btn btn-success btn-sm" :disabled="submitting">Save Evaluation</button></div>
          </form>
        </div>
      </div>
    </div>
  `,
};
