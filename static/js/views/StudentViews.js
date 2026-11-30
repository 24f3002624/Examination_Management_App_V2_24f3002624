import { apiFetch, downloadBlob, notify, runWithFlag, statusBadge } from "../api.js";

export const StudentDashboardView = {
  data() {
    return { loading: true, exporting: false, stats: {}, upcoming: [], exports: [], pollTimer: null };
  },
  computed: {
    kpiCards() {
      return [
        { label: "Open Exams", value: this.stats.available_examinations || 0, tone: "" },
        { label: "Available Slots", value: this.stats.available_slots || 0, tone: "kpi-info" },
        { label: "Upcoming", value: this.stats.upcoming_examinations || 0, tone: "kpi-warning" },
        { label: "Active Bookings", value: this.stats.booked_slots || 0, tone: "" },
        { label: "Published Results", value: this.stats.published_results || 0, tone: "kpi-success" },
      ];
    },
  },
  created() {
    this.loadDashboard();
  },
  beforeUnmount() {
    if (this.pollTimer) clearTimeout(this.pollTimer);
  },
  methods: {
    statusBadge,
    loadDashboard() {
      return runWithFlag(this, "loading", async () => {
        const data = await apiFetch("/api/student/dashboard");
        this.stats = data.stats || {};
        this.upcoming = data.upcoming_examinations || [];
        this.exports = data.recent_exports || [];
      });
    },
    async triggerExport() {
      await runWithFlag(this, "exporting", async () => {
        const response = await apiFetch("/api/student/exports/history", { method: "POST" });
        const job = response.job;
        this.exports.unshift(job);

        if (job.status === "Completed") {
          notify("CSV export ready.", "success");
        } else {
          notify("CSV export started.", "info");
          this.pollStatus(job.task_id, 0);
        }
      });
    },
    async pollStatus(taskId, tries) {
      if (tries > 25) return;
      try {
        const response = await apiFetch(`/api/student/exports/${taskId}/status`);
        const job = response.job;
        const index = this.exports.findIndex((item) => item.task_id === taskId);
        if (index !== -1) this.exports[index] = { ...this.exports[index], ...job };

        if (job.status === "Completed") notify("CSV export ready.", "success");
        else if (job.status === "Failed") notify(job.error_message || "Export failed.", "danger");
        else this.pollTimer = setTimeout(() => this.pollStatus(taskId, tries + 1), 1000);
      } catch {
        // Stop polling if the user logs out or navigates away
      }
    },
    async downloadExport(taskId) {
      try {
        await downloadBlob(`/api/student/exports/${taskId}/download`, "examination_history.csv");
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-4">
        <h3 class="fw-bold mb-0">Student Dashboard</h3>
        <div class="d-flex gap-2">
          <router-link to="/student/examinations" class="btn btn-primary btn-sm">Browse &amp; Book</router-link>
          <router-link to="/student/results" class="btn btn-outline-success btn-sm">Results</router-link>
        </div>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <template v-else>
        <div class="row g-3 mb-4">
          <div class="col-6 col-xl" v-for="card in kpiCards" :key="card.label">
            <div class="card border-0 shadow-sm kpi-card h-100" :class="card.tone">
              <div class="card-body">
                <div class="text-muted small">{{ card.label }}</div>
                <div class="fs-3 fw-bold">{{ card.value }}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="row g-4">
          <div class="col-lg-7">
            <div class="card border-0 shadow-sm h-100">
              <div class="card-header bg-white fw-bold d-flex justify-content-between">
                <span>Upcoming Sessions</span>
                <router-link to="/student/bookings" class="small">Manage</router-link>
              </div>
              <div v-if="!upcoming.length" class="p-4 text-center text-muted small">No upcoming bookings.</div>
              <table v-else class="table table-hover align-middle mb-0 small">
                <thead class="table-light"><tr><th>Exam</th><th>Date &amp; Time</th><th>Examiner</th><th>Link</th></tr></thead>
                <tbody>
                  <tr v-for="item in upcoming" :key="item.booking_id">
                    <td><strong>{{ item.exam_title }}</strong> <span class="badge text-bg-light border text-dark">{{ item.course_code }}</span></td>
                    <td>{{ item.slot_date }} ({{ item.start_time }}-{{ item.end_time }})</td>
                    <td>{{ item.examiner_name }}</td>
                    <td>
                      <a v-if="item.meeting_link" :href="item.meeting_link" target="_blank" rel="noopener">Join</a>
                      <span v-else>-</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div class="col-lg-5">
            <div class="card border-0 shadow-sm h-100">
              <div class="card-header bg-white d-flex justify-content-between align-items-center">
                <span class="fw-bold small">History CSV Export</span>
                <button class="btn btn-sm btn-outline-primary" @click="triggerExport" :disabled="exporting">Export CSV</button>
              </div>
              <div class="card-body small">
                <div v-if="!exports.length" class="text-muted text-center py-3">No exports yet.</div>
                <div v-for="job in exports" :key="job.task_id" class="d-flex justify-content-between align-items-center border-bottom py-2">
                  <div>
                    <span class="badge me-2" :class="statusBadge(job.status)">{{ job.status }}</span>
                    <span class="text-muted">{{ job.created_at }}</span>
                  </div>
                  <button v-if="job.status === 'Completed'" class="btn btn-sm btn-success" @click="downloadExport(job.task_id)">Download</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </template>
    </div>
  `,
};

export const StudentExamsView = {
  data() {
    return { loading: true, bookingSlotId: null, examinations: [], courses: [], q: "", course_id: "", exam_type: "" };
  },
  created() {
    this.loadExams();
  },
  methods: {
    loadExams() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.course_id) params.set("course_id", this.course_id);
        if (this.exam_type) params.set("exam_type", this.exam_type);

        const data = await apiFetch(`/api/student/examinations?${params.toString()}`);
        this.examinations = data.examinations || [];
        this.courses = data.courses || [];
      });
    },
    resetFilters() {
      this.q = "";
      this.course_id = "";
      this.exam_type = "";
      this.loadExams();
    },
    async bookSlot(slotId) {
      this.bookingSlotId = slotId;
      try {
        const data = await apiFetch(`/api/student/book/${slotId}`, { method: "POST" });
        notify(data.message, "success");
        await this.loadExams();
      } catch (err) {
        notify(err.message, "danger");
      } finally {
        this.bookingSlotId = null;
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h3 class="fw-bold mb-0">Available Examinations</h3>
        <router-link to="/student/bookings" class="btn btn-outline-primary btn-sm">My Bookings</router-link>
      </div>

      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body py-2">
          <form class="row g-2" @submit.prevent="loadExams">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search title or course..." /></div>
            <div class="col-md-3">
              <select v-model="course_id" class="form-select form-select-sm">
                <option value="">All Courses</option>
                <option v-for="c in courses" :key="c.id" :value="String(c.id)">{{ c.course_code }} - {{ c.course_name }}</option>
              </select>
            </div>
            <div class="col-md-2">
              <select v-model="exam_type" class="form-select form-select-sm">
                <option value="">All Types</option>
                <option>Viva</option><option>Practical</option><option>Project Demo</option>
                <option>Assessment</option><option>Lab Evaluation</option><option>Oral Test</option>
              </select>
            </div>
            <div class="col-md-2 d-flex gap-1">
              <button class="btn btn-primary btn-sm flex-grow-1" type="submit">Filter</button>
              <button class="btn btn-outline-secondary btn-sm" type="button" @click="resetFilters">Reset</button>
            </div>
          </form>
        </div>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <div v-else-if="!examinations.length" class="card card-body text-center text-muted">No open examinations found.</div>
      <div v-else class="d-flex flex-column gap-3">
        <div v-for="exam in examinations" :key="exam.id" class="card border-0 shadow-sm">
          <div class="card-body small">
            <div class="d-flex justify-content-between mb-2">
              <div>
                <span class="badge text-bg-light border text-dark me-1">{{ exam.course_code }}</span>
                <span class="badge text-bg-info me-1">{{ exam.exam_type }}</span>
                <span v-if="exam.already_booked" class="badge text-bg-success">Booked</span>
              </div>
              <span class="text-muted">Date: <strong>{{ exam.exam_date }}</strong> &middot; Max: {{ exam.max_marks }}</span>
            </div>
            <h6 class="fw-bold">{{ exam.title }}</h6>
            <div v-if="exam.rubrics && exam.rubrics.length" class="mb-2">
              <span v-for="r in exam.rubrics" :key="r.id" class="badge text-bg-light border text-dark me-1">{{ r.criterion }} ({{ r.max_marks }}m)</span>
            </div>
            <div v-if="!exam.booking_window_open" class="text-danger mb-2">{{ exam.booking_window_message }}</div>
            <table v-if="exam.slots && exam.slots.length" class="table table-sm mb-0">
              <thead class="table-light"><tr><th>Date &amp; Time</th><th>Examiner</th><th>Seats</th><th class="text-end">Action</th></tr></thead>
              <tbody>
                <tr v-for="slot in exam.slots" :key="slot.slot_id">
                  <td>{{ slot.slot_date }} ({{ slot.start_time }}-{{ slot.end_time }})</td>
                  <td>{{ slot.examiner_name }}</td>
                  <td>{{ slot.available_seats }} / {{ slot.capacity }}</td>
                  <td class="text-end">
                    <button
                      class="btn btn-sm btn-primary"
                      :disabled="exam.already_booked || !exam.booking_window_open || bookingSlotId === slot.slot_id"
                      @click="bookSlot(slot.slot_id)"
                    >{{ exam.already_booked ? 'Booked' : 'Book Slot' }}</button>
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="text-muted">No available future slots.</div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const StudentBookingsView = {
  data() {
    return { loading: true, mode: "all", bookings: [], cancellingId: null };
  },
  created() {
    this.loadBookings();
  },
  methods: {
    statusBadge,
    loadBookings() {
      return runWithFlag(this, "loading", async () => {
        const url = this.mode === "upcoming" ? "/api/student/upcoming" : "/api/student/bookings";
        const data = await apiFetch(url);
        this.bookings = data.bookings || [];
      });
    },
    setMode(nextMode) {
      this.mode = nextMode;
      this.loadBookings();
    },
    async cancelBooking(bookingId) {
      if (!window.confirm("Cancel this slot booking?")) return;
      this.cancellingId = bookingId;
      try {
        const data = await apiFetch(`/api/student/bookings/${bookingId}/cancel`, { method: "POST" });
        notify(data.message, "success");
        await this.loadBookings();
      } catch (err) {
        notify(err.message, "danger");
      } finally {
        this.cancellingId = null;
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h3 class="fw-bold mb-0">My Bookings</h3>
        <div class="btn-group btn-group-sm">
          <button class="btn" :class="mode === 'all' ? 'btn-primary' : 'btn-outline-primary'" @click="setMode('all')">All</button>
          <button class="btn" :class="mode === 'upcoming' ? 'btn-primary' : 'btn-outline-primary'" @click="setMode('upcoming')">Upcoming</button>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="table-responsive">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light">
              <tr><th>Examination</th><th>Slot</th><th>Examiner</th><th>Link</th><th>Status</th><th>Marks</th><th class="text-end">Action</th></tr>
            </thead>
            <tbody>
              <tr v-if="loading"><td colspan="7" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!bookings.length"><td colspan="7" class="text-center py-4 text-muted">No bookings found.</td></tr>
              <tr v-else v-for="b in bookings" :key="b.booking_id">
                <td><strong>{{ b.exam_title }}</strong> <span class="badge text-bg-light border text-dark">{{ b.course_code }}</span></td>
                <td>{{ b.slot_date }} ({{ b.start_time }}-{{ b.end_time }})</td>
                <td>{{ b.examiner_name }}</td>
                <td>
                  <a v-if="b.meeting_link && b.booking_status === 'Booked'" :href="b.meeting_link" target="_blank" rel="noopener">Join</a>
                  <span v-else>-</span>
                </td>
                <td><span class="badge" :class="statusBadge(b.booking_status)">{{ b.booking_status }}</span></td>
                <td>{{ b.results_published === 1 && b.total_marks !== null ? b.total_marks + ' / ' + b.max_marks : '-' }}</td>
                <td class="text-end">
                  <button v-if="b.can_cancel" class="btn btn-sm btn-outline-danger" :disabled="cancellingId === b.booking_id" @click="cancelBooking(b.booking_id)">Cancel</button>
                  <span v-else>-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `,
};

export const StudentResultsView = {
  data() {
    return { loading: true, results: [] };
  },
  created() {
    runWithFlag(this, "loading", async () => {
      const data = await apiFetch("/api/student/results");
      this.results = data.results || [];
    });
  },
  methods: {
    async downloadScorecard(bookingId) {
      try {
        await downloadBlob(`/api/student/results/${bookingId}/scorecard`, `scorecard_${bookingId}.pdf`);
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Published Results</h3>
      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <div v-else-if="!results.length" class="card card-body text-center text-muted">No published results yet.</div>
      <div v-else class="d-flex flex-column gap-3">
        <div v-for="res in results" :key="res.booking_id" class="card border-0 shadow-sm">
          <div class="card-body small">
            <div class="d-flex justify-content-between align-items-start mb-2">
              <div>
                <span class="badge text-bg-light border text-dark me-1">{{ res.course_code }}</span>
                <span class="badge text-bg-success">Published</span>
                <h5 class="fw-bold mt-1 mb-0">{{ res.examination_title }}</h5>
                <div class="text-muted">Examiner: {{ res.examiner_name }} &middot; {{ res.slot_date }}</div>
              </div>
              <div class="text-end">
                <div class="fs-5 fw-bold text-success">{{ res.total_marks }} / {{ res.max_marks }}</div>
                <button class="btn btn-sm btn-outline-primary mt-1" @click="downloadScorecard(res.booking_id)">Download PDF</button>
              </div>
            </div>
            <table v-if="res.rubric_scores && res.rubric_scores.length" class="table table-sm table-bordered mb-2">
              <thead class="table-light"><tr><th>Criterion</th><th>Weightage</th><th>Awarded</th><th>Max</th></tr></thead>
              <tbody>
                <tr v-for="s in res.rubric_scores" :key="s.criterion">
                  <td>{{ s.criterion }}</td><td>{{ s.weightage }}%</td><td>{{ s.marks_awarded }}</td><td>{{ s.max_marks }}</td>
                </tr>
              </tbody>
            </table>
            <div v-if="res.remarks" class="bg-light rounded p-2"><strong>Remarks:</strong> {{ res.remarks }}</div>
          </div>
        </div>
      </div>
    </div>
  `,
};
