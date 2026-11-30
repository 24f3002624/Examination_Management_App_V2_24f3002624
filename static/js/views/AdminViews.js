import { apiFetch, downloadBlob, fetchTextWithAuth, notify, runWithFlag, statusBadge } from "../api.js";

function createChart(canvasEl, type, labels, datasets) {
  if (!window.Chart || !canvasEl) return null;
  return new window.Chart(canvasEl, {
    type,
    data: { labels, datasets },
    options: { responsive: true, maintainAspectRatio: false },
  });
}

export const AdminDashboardView = {
  data() {
    return {
      loading: true,
      jobBusy: false,
      kpiCards: [],
      chartsData: {},
      redisInfo: { connected: false, emp_cached_keys: 0 },
      notifications: [],
      htmlPreview: "",
      charts: [],
    };
  },
  created() {
    this.loadDashboard();
  },
  beforeUnmount() {
    this.destroyCharts();
  },
  methods: {
    statusBadge,
    destroyCharts() {
      for (const chart of this.charts) {
        if (chart) chart.destroy();
      }
      this.charts = [];
    },
    renderCharts() {
      this.destroyCharts();
      const popular = this.chartsData.popular_examinations || [];
      const workload = this.chartsData.examiner_workload || [];
      const trends = this.chartsData.booking_trends || [];

      const popularLabels = popular.length ? popular.map((x) => `${x.course_code}: ${x.title.slice(0, 16)}`) : ["No Data"];
      const popularCounts = popular.length ? popular.map((x) => x.booking_count) : [0];
      const workLabels = workload.length ? workload.map((x) => x.name) : ["No Data"];
      const workSlots = workload.length ? workload.map((x) => x.slot_count) : [0];
      const workStudents = workload.length ? workload.map((x) => x.student_count) : [0];
      const trendLabels = trends.length ? trends.map((x) => x.day) : ["Today"];
      const trendCounts = trends.length ? trends.map((x) => x.count) : [0];

      this.charts = [
        createChart(this.$refs.popularCanvas, "bar", popularLabels, [
          { label: "Bookings", data: popularCounts, backgroundColor: "#0d6efd" },
        ]),
        createChart(this.$refs.workloadCanvas, "bar", workLabels, [
          { label: "Slots", data: workSlots, backgroundColor: "#6c757d" },
          { label: "Candidates", data: workStudents, backgroundColor: "#198754" },
        ]),
        createChart(this.$refs.trendCanvas, "line", trendLabels, [
          { label: "Bookings / Day", data: trendCounts, borderColor: "#0dcaf0", fill: false },
        ]),
      ];
    },
    async loadDashboard() {
      await runWithFlag(this, "loading", async () => {
        const data = await apiFetch("/api/admin/dashboard");
        const stats = data.stats || {};
        this.kpiCards = [
          { label: "Active Courses", value: `${stats.active_courses}/${stats.total_courses}`, tone: "" },
          { label: "Examinations", value: stats.total_examinations, tone: "kpi-info" },
          { label: "Examiners", value: `${stats.active_examiners}/${stats.total_examiners}`, tone: "kpi-warning" },
          { label: "Students", value: stats.total_students, tone: "" },
          { label: "Active Bookings", value: stats.active_bookings, tone: "kpi-dark" },
          { label: "Evaluations", value: stats.completed_evaluations, tone: "kpi-success" },
        ];
        this.chartsData = data.charts || {};
        this.redisInfo = data.redis || { connected: false, emp_cached_keys: 0 };
        this.notifications = data.recent_notifications || [];
      });
      this.$nextTick(() => this.renderCharts());
    },
    runAction(url, body, message) {
      return runWithFlag(this, "jobBusy", async () => {
        const data = await apiFetch(url, { method: "POST", body });
        notify(data.task_id ? `${message} (${data.task_id})` : message, "success");
        await this.loadDashboard();
      });
    },
    async previewHtml() {
      try {
        this.htmlPreview = await fetchTextWithAuth("/api/admin/reports/monthly/preview?format=html");
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async downloadPdf() {
      try {
        await downloadBlob("/api/admin/reports/monthly/preview?format=pdf", "monthly_report.pdf");
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex flex-wrap justify-content-between align-items-center mb-4 gap-2">
        <h3 class="fw-bold mb-0">Admin Dashboard</h3>
        <div class="d-flex gap-2">
          <button class="btn btn-sm btn-outline-primary" @click="runAction('/api/admin/jobs/daily-reminders', { days_ahead: 7 }, 'Daily reminders queued')" :disabled="jobBusy">Daily Reminders</button>
          <button class="btn btn-sm btn-outline-success" @click="runAction('/api/admin/jobs/monthly-report', {}, 'Monthly report queued')" :disabled="jobBusy">Send Monthly Report</button>
          <button class="btn btn-sm btn-outline-secondary" @click="runAction('/api/admin/cache/clear', {}, 'Cache cleared')" :disabled="jobBusy">Clear Cache</button>
        </div>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <template v-else>
        <div class="row g-3 mb-4">
          <div class="col-6 col-md-4 col-xl-2" v-for="card in kpiCards" :key="card.label">
            <div class="card border-0 shadow-sm kpi-card h-100" :class="card.tone">
              <div class="card-body">
                <div class="text-muted small">{{ card.label }}</div>
                <div class="fs-4 fw-bold">{{ card.value }}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="row g-4 mb-4">
          <div class="col-lg-4"><div class="card border-0 shadow-sm"><div class="card-header bg-white py-2 fw-semibold small">Popular Exams</div><div class="card-body"><div class="chart-container"><canvas ref="popularCanvas"></canvas></div></div></div></div>
          <div class="col-lg-4"><div class="card border-0 shadow-sm"><div class="card-header bg-white py-2 fw-semibold small">Examiner Workload</div><div class="card-body"><div class="chart-container"><canvas ref="workloadCanvas"></canvas></div></div></div></div>
          <div class="col-lg-4"><div class="card border-0 shadow-sm"><div class="card-header bg-white py-2 fw-semibold small">Booking Trends</div><div class="card-body"><div class="chart-container"><canvas ref="trendCanvas"></canvas></div></div></div></div>
        </div>

        <div class="row g-4">
          <div class="col-lg-4">
            <div class="card border-0 shadow-sm h-100">
              <div class="card-body small">
                <h6 class="fw-bold">Redis &amp; Reports</h6>
                <div class="mb-2">
                  Redis:
                  <span class="badge" :class="redisInfo.connected ? 'text-bg-success' : 'text-bg-secondary'">
                    {{ redisInfo.connected ? 'Connected' : 'Fallback' }}
                  </span>
                  ({{ redisInfo.emp_cached_keys }} keys)
                </div>
                <div class="d-grid gap-2">
                  <button class="btn btn-sm btn-outline-primary" @click="previewHtml">Preview HTML Report</button>
                  <button class="btn btn-sm btn-outline-success" @click="downloadPdf">Download PDF Report</button>
                  <router-link to="/admin/reports" class="btn btn-sm btn-outline-secondary">Reports &amp; Logs</router-link>
                </div>
              </div>
            </div>
          </div>

          <div class="col-lg-8">
            <div class="card border-0 shadow-sm h-100">
              <div class="card-header bg-white fw-bold small">Recent Notifications</div>
              <table class="table table-sm mb-0 small">
                <thead class="table-light"><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th></tr></thead>
                <tbody>
                  <tr v-if="!notifications.length"><td colspan="4" class="text-center py-3 text-muted">No notifications yet.</td></tr>
                  <tr v-else v-for="n in notifications" :key="n.id">
                    <td>{{ n.channel }}</td><td>{{ n.recipient }}</td><td>{{ n.subject }}</td>
                    <td><span class="badge" :class="statusBadge(n.status)">{{ n.status }}</span></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div v-if="htmlPreview" class="card border-primary shadow-sm mt-4">
          <div class="card-header bg-white d-flex justify-content-between py-2">
            <strong>Monthly HTML Preview</strong>
            <button type="button" class="btn-close" @click="htmlPreview = ''"></button>
          </div>
          <iframe :srcdoc="htmlPreview" style="width:100%;height:360px;border:0;"></iframe>
        </div>
      </template>
    </div>
  `,
};

export const AdminCoursesView = {
  data() {
    return { loading: true, saving: false, courses: [], editingId: null, q: "", statusFilter: "", form: { course_code: "", course_name: "", description: "", status: "Active" } };
  },
  created() {
    this.loadCourses();
  },
  methods: {
    statusBadge,
    loadCourses() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.statusFilter) params.set("status", this.statusFilter);
        const data = await apiFetch(`/api/admin/courses?${params}`);
        this.courses = data.courses || [];
      });
    },
    resetForm() {
      this.editingId = null;
      this.form = { course_code: "", course_name: "", description: "", status: "Active" };
    },
    startEdit(course) {
      this.editingId = course.id;
      this.form = { course_code: course.course_code, course_name: course.course_name, description: course.description || "", status: course.status };
    },
    saveCourse() {
      return runWithFlag(this, "saving", async () => {
        const url = this.editingId ? `/api/admin/courses/${this.editingId}` : "/api/admin/courses";
        const method = this.editingId ? "PUT" : "POST";
        await apiFetch(url, { method, body: this.form });
        notify(this.editingId ? "Course updated." : "Course created.", "success");
        this.resetForm();
        await this.loadCourses();
      });
    },
    async deleteCourse(courseId) {
      if (!window.confirm("Delete this course?")) return;
      try {
        await apiFetch(`/api/admin/courses/${courseId}`, { method: "DELETE" });
        notify("Course deleted.", "success");
        await this.loadCourses();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Courses</h3>
      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body">
          <form class="row g-2 small" @submit.prevent="saveCourse">
            <div class="col-md-2"><input v-model.trim="form.course_code" class="form-control form-control-sm" placeholder="Code *" required /></div>
            <div class="col-md-3"><input v-model.trim="form.course_name" class="form-control form-control-sm" placeholder="Course Name *" required /></div>
            <div class="col-md-4"><input v-model.trim="form.description" class="form-control form-control-sm" placeholder="Description" /></div>
            <div class="col-md-1"><select v-model="form.status" class="form-select form-select-sm"><option>Active</option><option>Inactive</option></select></div>
            <div class="col-md-2 d-flex gap-1">
              <button class="btn btn-primary btn-sm flex-grow-1" type="submit" :disabled="saving">{{ editingId ? 'Update' : 'Add' }}</button>
              <button v-if="editingId" type="button" class="btn btn-outline-secondary btn-sm" @click="resetForm">X</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="card-header bg-white py-2">
          <form class="row g-2" @submit.prevent="loadCourses">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search courses..." /></div>
            <div class="col-md-3"><select v-model="statusFilter" class="form-select form-select-sm"><option value="">All</option><option>Active</option><option>Inactive</option></select></div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Filter</button></div>
          </form>
        </div>
        <table class="table table-hover align-middle mb-0 small">
          <thead class="table-light"><tr><th>Code</th><th>Name</th><th>Status</th><th>Exams</th><th class="text-end">Actions</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="5" class="text-center py-4 text-muted">Loading...</td></tr>
            <tr v-else-if="!courses.length"><td colspan="5" class="text-center py-4 text-muted">No courses found.</td></tr>
            <tr v-else v-for="c in courses" :key="c.id">
              <td><strong>{{ c.course_code }}</strong></td>
              <td>{{ c.course_name }}<div class="text-muted">{{ c.description }}</div></td>
              <td><span class="badge" :class="statusBadge(c.status)">{{ c.status }}</span></td>
              <td>{{ c.examination_count }}</td>
              <td class="text-end">
                <button class="btn btn-sm btn-outline-primary me-1" @click="startEdit(c)">Edit</button>
                <button class="btn btn-sm btn-outline-danger" @click="deleteCourse(c.id)">Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

export const AdminExaminersView = {
  data() {
    return {
      loading: true,
      saving: false,
      examiners: [],
      editingId: null,
      q: "",
      statusFilter: "",
      form: { name: "", email: "", password: "", contact_details: "", department: "", qualification: "" },
    };
  },
  created() {
    this.loadExaminers();
  },
  methods: {
    statusBadge,
    loadExaminers() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.statusFilter) params.set("status", this.statusFilter);
        const data = await apiFetch(`/api/admin/examiners?${params}`);
        this.examiners = data.examiners || [];
      });
    },
    resetForm() {
      this.editingId = null;
      this.form = { name: "", email: "", password: "", contact_details: "", department: "", qualification: "" };
    },
    startEdit(ex) {
      this.editingId = ex.id;
      this.form = {
        name: ex.name,
        email: ex.email,
        password: "",
        contact_details: ex.contact_details || "",
        department: ex.department || "",
        qualification: ex.qualification || "",
      };
    },
    saveExaminer() {
      return runWithFlag(this, "saving", async () => {
        const url = this.editingId ? `/api/admin/examiners/${this.editingId}` : "/api/admin/examiners";
        const body = { ...this.form };
        if (this.editingId && !body.password) delete body.password;
        const method = this.editingId ? "PUT" : "POST";
        await apiFetch(url, { method, body });
        notify(this.editingId ? "Examiner updated." : "Examiner created.", "success");
        this.resetForm();
        await this.loadExaminers();
      });
    },
    async toggleStatus(examinerId) {
      try {
        const data = await apiFetch(`/api/admin/examiners/${examinerId}/toggle-status`, { method: "POST" });
        notify(data.message, "success");
        await this.loadExaminers();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Examiners</h3>
      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body">
          <form class="row g-2 small" @submit.prevent="saveExaminer">
            <div class="col-md-3"><input v-model.trim="form.name" class="form-control form-control-sm" placeholder="Full Name *" required /></div>
            <div class="col-md-3"><input v-model.trim="form.email" type="email" class="form-control form-control-sm" placeholder="Email *" required /></div>
            <div class="col-md-2"><input v-model="form.password" type="password" minlength="8" class="form-control form-control-sm" :placeholder="editingId ? 'New Password' : 'Password *'" :required="!editingId" /></div>
            <div class="col-md-2"><input v-model.trim="form.contact_details" class="form-control form-control-sm" placeholder="Contact" /></div>
            <div class="col-md-2"><input v-model.trim="form.department" class="form-control form-control-sm" placeholder="Department *" required /></div>
            <div class="col-md-9"><input v-model.trim="form.qualification" class="form-control form-control-sm" placeholder="Qualification" /></div>
            <div class="col-md-3 d-flex gap-1">
              <button class="btn btn-primary btn-sm flex-grow-1" type="submit" :disabled="saving">{{ editingId ? 'Save' : 'Create' }}</button>
              <button v-if="editingId" type="button" class="btn btn-outline-secondary btn-sm" @click="resetForm">X</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="card-header bg-white py-2">
          <form class="row g-2" @submit.prevent="loadExaminers">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search examiners..." /></div>
            <div class="col-md-3"><select v-model="statusFilter" class="form-select form-select-sm"><option value="">All</option><option>Active</option><option>Inactive</option></select></div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Search</button></div>
          </form>
        </div>
        <table class="table table-hover align-middle mb-0 small">
          <thead class="table-light"><tr><th>Examiner</th><th>Department</th><th>Activity</th><th>Status</th><th class="text-end">Actions</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="5" class="text-center py-4 text-muted">Loading...</td></tr>
            <tr v-else-if="!examiners.length"><td colspan="5" class="text-center py-4 text-muted">No examiners found.</td></tr>
            <tr v-else v-for="ex in examiners" :key="ex.id">
              <td><strong>{{ ex.name }}</strong><div class="text-muted">{{ ex.email }}</div></td>
              <td>{{ ex.department || '-' }}<div class="text-muted">{{ ex.qualification }}</div></td>
              <td>{{ ex.total_slots }} slots &middot; {{ ex.total_evaluations }} evals</td>
              <td><span class="badge" :class="statusBadge(ex.status)">{{ ex.status }}</span></td>
              <td class="text-end">
                <button class="btn btn-sm btn-outline-primary me-1" @click="startEdit(ex)">Edit</button>
                <button class="btn btn-sm" :class="ex.is_active === 1 ? 'btn-outline-danger' : 'btn-outline-success'" @click="toggleStatus(ex.id)">
                  {{ ex.is_active === 1 ? 'Deactivate' : 'Activate' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

export const AdminStudentsView = {
  data() {
    return { loading: true, students: [], q: "" };
  },
  created() {
    this.loadStudents();
  },
  methods: {
    loadStudents() {
      return runWithFlag(this, "loading", async () => {
        const query = this.q ? `?q=${encodeURIComponent(this.q)}` : "";
        const data = await apiFetch(`/api/admin/students${query}`);
        this.students = data.students || [];
      });
    },
    async toggleStatus(studentId) {
      try {
        const data = await apiFetch(`/api/admin/students/${studentId}/toggle-status`, { method: "POST" });
        notify(data.message, "success");
        await this.loadStudents();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Students</h3>
      <div class="card border-0 shadow-sm">
        <div class="card-header bg-white py-2">
          <form class="row g-2" @submit.prevent="loadStudents">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search ID, name, email, roll code..." /></div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Search</button></div>
          </form>
        </div>
        <table class="table table-hover align-middle mb-0 small">
          <thead class="table-light"><tr><th>Student</th><th>Roll Code</th><th>Bookings</th><th>Status</th><th class="text-end">Action</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="5" class="text-center py-4 text-muted">Loading...</td></tr>
            <tr v-else-if="!students.length"><td colspan="5" class="text-center py-4 text-muted">No students found.</td></tr>
            <tr v-else v-for="s in students" :key="s.id">
              <td><strong>{{ s.name }}</strong><div class="text-muted">{{ s.email }}</div></td>
              <td>{{ s.student_id_code || '-' }}</td>
              <td>{{ s.total_bookings }} ({{ s.active_bookings || 0 }} active, {{ s.completed_bookings || 0 }} done)</td>
              <td><span class="badge" :class="s.is_active === 1 ? 'text-bg-success' : 'text-bg-secondary'">{{ s.is_active === 1 ? 'Active' : 'Inactive' }}</span></td>
              <td class="text-end">
                <button class="btn btn-sm" :class="s.is_active === 1 ? 'btn-outline-danger' : 'btn-outline-success'" @click="toggleStatus(s.id)">
                  {{ s.is_active === 1 ? 'Deactivate' : 'Activate' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

function createBlankExamForm() {
  return {
    course_id: "",
    title: "",
    exam_type: "Viva",
    duration_minutes: 30,
    max_marks: 100,
    exam_date: "",
    slot_creation_start: "",
    slot_creation_end: "",
    slot_booking_start: "",
    slot_booking_end: "",
    status: "Slot Creation",
    description: "",
    instructions: "",
    examiner_ids: [],
  };
}

export const AdminExaminationsView = {
  data() {
    return {
      loading: true,
      saving: false,
      showForm: false,
      editingId: null,
      examinations: [],
      courses: [],
      examiners: [],
      q: "",
      statusFilter: "",
      form: createBlankExamForm(),
    };
  },
  computed: {
    activeExaminers() {
      return this.examiners.filter((ex) => ex.is_active === 1);
    },
  },
  created() {
    this.loadData();
  },
  methods: {
    statusBadge,
    examinerNamesText(exam) {
      const list = exam.assigned_examiners || [];
      return list.length ? list.map((ex) => ex.name).join(", ") : "Open to all";
    },
    loadData() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.statusFilter) params.set("status", this.statusFilter);

        const [examsData, coursesData, examinersData] = await Promise.all([
          apiFetch(`/api/admin/examinations?${params}`),
          apiFetch("/api/admin/courses"),
          apiFetch("/api/admin/examiners"),
        ]);
        this.examinations = examsData.examinations || [];
        this.courses = coursesData.courses || [];
        this.examiners = examinersData.examiners || [];
      });
    },
    resetForm() {
      this.editingId = null;
      this.form = createBlankExamForm();
    },
    editExam(exam) {
      this.editingId = exam.id;
      this.showForm = true;
      this.form = {
        ...createBlankExamForm(),
        ...exam,
        course_id: String(exam.course_id),
        examiner_ids: [...(exam.examiner_ids || [])],
      };
    },
    saveExam() {
      return runWithFlag(this, "saving", async () => {
        const url = this.editingId ? `/api/admin/examinations/${this.editingId}` : "/api/admin/examinations";
        const method = this.editingId ? "PUT" : "POST";
        const body = { ...this.form, course_id: Number(this.form.course_id) };
        await apiFetch(url, { method, body });
        notify(this.editingId ? "Examination updated." : "Examination created.", "success");
        this.resetForm();
        this.showForm = false;
        await this.loadData();
      });
    },
    async examAction(examId, endpoint, body) {
      try {
        const data = await apiFetch(`/api/admin/examinations/${examId}/${endpoint}`, { method: "POST", body });
        notify(data.message, "success");
        await this.loadData();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async deleteExam(examId) {
      if (!window.confirm("Delete this examination?")) return;
      try {
        await apiFetch(`/api/admin/examinations/${examId}`, { method: "DELETE" });
        notify("Deleted.", "success");
        await this.loadData();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <h3 class="fw-bold mb-0">Examinations</h3>
        <button class="btn btn-primary btn-sm" @click="showForm = !showForm; if (!showForm) resetForm()">
          {{ showForm ? 'Hide Form' : 'New Examination' }}
        </button>
      </div>

      <div v-if="showForm" class="card border-primary shadow-sm mb-3">
        <div class="card-body">
          <form class="row g-2 small" @submit.prevent="saveExam">
            <div class="col-md-4">
              <label class="form-label">Course *</label>
              <select v-model="form.course_id" class="form-select form-select-sm" required>
                <option value="">Select...</option>
                <option v-for="c in courses" :key="c.id" :value="String(c.id)">{{ c.course_code }} - {{ c.course_name }}</option>
              </select>
            </div>
            <div class="col-md-5"><label class="form-label">Title *</label><input v-model.trim="form.title" class="form-control form-control-sm" required /></div>
            <div class="col-md-3">
              <label class="form-label">Type</label>
              <select v-model="form.exam_type" class="form-select form-select-sm">
                <option>Viva</option><option>Practical</option><option>Project Demo</option>
                <option>Assessment</option><option>Lab Evaluation</option><option>Oral Test</option>
              </select>
            </div>
            <div class="col-md-2"><label class="form-label">Minutes</label><input v-model.number="form.duration_minutes" type="number" min="5" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><label class="form-label">Max Marks</label><input v-model.number="form.max_marks" type="number" min="1" step="0.5" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><label class="form-label">Exam Date *</label><input v-model="form.exam_date" type="date" class="form-control form-control-sm" required /></div>
            <div class="col-md-3">
              <label class="form-label">Status</label>
              <select v-model="form.status" class="form-select form-select-sm" :disabled="Boolean(editingId)">
                <option>Draft</option>
                <option>Slot Creation</option>
                <option v-if="editingId && form.status !== 'Draft' && form.status !== 'Slot Creation'" :value="form.status">{{ form.status }}</option>
              </select>
            </div>
            <div class="col-md-3"><label class="form-label">Creation Start</label><input v-model="form.slot_creation_start" type="date" class="form-control form-control-sm" /></div>
            <div class="col-md-3"><label class="form-label">Creation End</label><input v-model="form.slot_creation_end" type="date" class="form-control form-control-sm" /></div>
            <div class="col-md-3"><label class="form-label">Booking Start</label><input v-model="form.slot_booking_start" type="date" class="form-control form-control-sm" /></div>
            <div class="col-md-3"><label class="form-label">Booking End</label><input v-model="form.slot_booking_end" type="date" class="form-control form-control-sm" /></div>
            <div class="col-md-6"><input v-model.trim="form.description" class="form-control form-control-sm" placeholder="Description" /></div>
            <div class="col-md-6"><input v-model.trim="form.instructions" class="form-control form-control-sm" placeholder="Instructions" /></div>
            <div class="col-12 d-flex flex-wrap gap-3 align-items-center">
              <strong>Examiners:</strong>
              <label v-for="ex in activeExaminers" :key="ex.id" class="form-check-label d-flex gap-1">
                <input type="checkbox" class="form-check-input" :value="ex.id" v-model="form.examiner_ids" />{{ ex.name }}
              </label>
            </div>
            <div class="col-12 text-end"><button type="submit" class="btn btn-primary btn-sm" :disabled="saving">{{ editingId ? 'Update' : 'Create' }}</button></div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body py-2">
          <form class="row g-2" @submit.prevent="loadData">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search examinations..." /></div>
            <div class="col-md-3">
              <select v-model="statusFilter" class="form-select form-select-sm">
                <option value="">All Statuses</option>
                <option>Draft</option><option>Slot Creation</option><option>Booking Open</option><option>Closed</option><option>Completed</option>
              </select>
            </div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Filter</button></div>
          </form>
        </div>
      </div>

      <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
      <div v-else class="d-flex flex-column gap-3">
        <div v-for="exam in examinations" :key="exam.id" class="card border-0 shadow-sm">
          <div class="card-body small">
            <div class="d-flex justify-content-between mb-1">
              <div>
                <span class="badge text-bg-light border text-dark me-1">{{ exam.course_code }}</span>
                <span class="badge text-bg-info me-1">{{ exam.exam_type }}</span>
                <span class="badge me-1" :class="statusBadge(exam.status)">{{ exam.status }}</span>
                <span v-if="exam.results_published === 1" class="badge text-bg-success">Published</span>
              </div>
              <span class="text-muted">Date: {{ exam.exam_date }} &middot; Rubrics: {{ exam.rubric_count }} &middot; Slots: {{ exam.slot_count }} &middot; Bookings: {{ exam.booking_count }}</span>
            </div>
            <h6 class="fw-bold mb-1">{{ exam.title }}</h6>
            <div class="text-muted mb-2">Examiners: {{ examinerNamesText(exam) }}</div>
            <div class="d-flex flex-wrap gap-2">
              <router-link :to="'/admin/examinations/' + exam.id + '/rubrics'" class="btn btn-sm btn-outline-dark">Rubrics</router-link>
              <button class="btn btn-sm btn-outline-primary" @click="editExam(exam)">Edit</button>
              <button v-if="exam.status === 'Draft'" class="btn btn-sm btn-outline-warning" @click="examAction(exam.id, 'slot-creation', { action: 'open' })">Open Creation</button>
              <button v-if="exam.status === 'Slot Creation'" class="btn btn-sm btn-outline-success" @click="examAction(exam.id, 'slot-creation', { action: 'close', open_booking: true })">Open Booking</button>
              <button v-if="exam.status === 'Closed'" class="btn btn-sm btn-success" @click="examAction(exam.id, 'booking-window', { action: 'open' })">Reopen Booking</button>
              <button v-if="exam.status === 'Booking Open'" class="btn btn-sm btn-outline-secondary" @click="examAction(exam.id, 'booking-window', { action: 'close' })">Close Booking</button>
              <button v-if="exam.results_published === 0" class="btn btn-sm btn-outline-success" @click="examAction(exam.id, 'publish', {})">Publish Results</button>
              <button v-if="exam.status === 'Draft' && exam.booking_count === 0" class="btn btn-sm btn-outline-danger ms-auto" @click="deleteExam(exam.id)">Delete</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const AdminRubricsView = {
  data() {
    return { loading: true, exam: {}, rubrics: [], editingId: null, form: { criterion: "", max_marks: 20, weightage: 20, description: "" } };
  },
  computed: {
    rubricSum() {
      let total = 0;
      for (const r of this.rubrics) total += Number(r.max_marks || 0);
      return total;
    },
  },
  created() {
    this.loadRubrics();
  },
  methods: {
    loadRubrics() {
      return runWithFlag(this, "loading", async () => {
        const data = await apiFetch(`/api/admin/examinations/${this.$route.params.id}/rubrics`);
        this.exam = data.examination || {};
        this.rubrics = data.rubrics || [];
      });
    },
    resetForm() {
      this.editingId = null;
      this.form = { criterion: "", max_marks: 20, weightage: 20, description: "" };
    },
    editRubric(rubric) {
      this.editingId = rubric.id;
      this.form = { criterion: rubric.criterion, max_marks: rubric.max_marks, weightage: rubric.weightage, description: rubric.description || "" };
    },
    async saveRubric() {
      try {
        const url = this.editingId ? `/api/admin/rubrics/${this.editingId}` : `/api/admin/examinations/${this.$route.params.id}/rubrics`;
        const method = this.editingId ? "PUT" : "POST";
        await apiFetch(url, { method, body: this.form });
        notify(this.editingId ? "Rubric updated." : "Rubric added.", "success");
        this.resetForm();
        await this.loadRubrics();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async deleteRubric(rubricId) {
      if (!window.confirm("Delete criterion?")) return;
      try {
        await apiFetch(`/api/admin/rubrics/${rubricId}`, { method: "DELETE" });
        notify("Deleted.", "success");
        await this.loadRubrics();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex justify-content-between align-items-center mb-3">
        <div>
          <h3 class="fw-bold mb-0">Rubrics</h3>
          <small class="text-muted" v-if="exam.title">{{ exam.title }} &middot; {{ rubricSum }} / {{ exam.max_marks }} Marks</small>
        </div>
        <router-link to="/admin/examinations" class="btn btn-sm btn-outline-secondary">Back</router-link>
      </div>

      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body">
          <form class="row g-2 small" @submit.prevent="saveRubric">
            <div class="col-md-4"><input v-model.trim="form.criterion" class="form-control form-control-sm" placeholder="Criterion *" required /></div>
            <div class="col-md-2"><input v-model.number="form.max_marks" type="number" step="0.5" min="0.5" class="form-control form-control-sm" required /></div>
            <div class="col-md-2"><input v-model.number="form.weightage" type="number" step="0.5" min="0" class="form-control form-control-sm" /></div>
            <div class="col-md-2"><input v-model.trim="form.description" class="form-control form-control-sm" placeholder="Description" /></div>
            <div class="col-md-2 d-flex gap-1">
              <button class="btn btn-primary btn-sm flex-grow-1" type="submit">{{ editingId ? 'Save' : 'Add' }}</button>
              <button v-if="editingId" type="button" class="btn btn-outline-secondary btn-sm" @click="resetForm">X</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <table class="table table-hover align-middle mb-0 small">
          <thead class="table-light"><tr><th>Criterion</th><th>Max</th><th>Weight</th><th>Description</th><th class="text-end">Actions</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="5" class="text-center py-4 text-muted">Loading...</td></tr>
            <tr v-else v-for="r in rubrics" :key="r.id">
              <td><strong>{{ r.criterion }}</strong></td><td>{{ r.max_marks }}</td><td>{{ r.weightage }}%</td><td>{{ r.description || '-' }}</td>
              <td class="text-end">
                <button class="btn btn-sm btn-outline-primary me-1" @click="editRubric(r)">Edit</button>
                <button class="btn btn-sm btn-outline-danger" @click="deleteRubric(r.id)">Delete</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

export const AdminSlotsView = {
  data() {
    return { loading: true, slots: [], examiners: [], q: "", statusFilter: "", reassignChoice: {} };
  },
  computed: {
    activeExaminers() {
      return this.examiners.filter((ex) => ex.is_active === 1);
    },
  },
  created() {
    this.loadSlots();
  },
  methods: {
    statusBadge,
    loadSlots() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.statusFilter) params.set("status", this.statusFilter);

        const [slotsData, examinersData] = await Promise.all([
          apiFetch(`/api/admin/slots?${params}`),
          apiFetch("/api/admin/examiners"),
        ]);
        this.slots = slotsData.slots || [];
        this.examiners = examinersData.examiners || [];
      });
    },
    async reassignSlot(slotId) {
      const targetId = this.reassignChoice[slotId];
      if (!targetId) {
        notify("Select a target examiner first.", "warning");
        return;
      }
      try {
        const data = await apiFetch(`/api/admin/slots/${slotId}/reassign`, {
          method: "POST",
          body: { new_examiner_id: Number(targetId) },
        });
        notify(data.message, "success");
        await this.loadSlots();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Slots</h3>
      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body py-2">
          <form class="row g-2" @submit.prevent="loadSlots">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search slots..." /></div>
            <div class="col-md-3">
              <select v-model="statusFilter" class="form-select form-select-sm">
                <option value="">All</option><option>Available</option><option>Full</option><option>Cancelled</option><option>Completed</option>
              </select>
            </div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Filter</button></div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="table-responsive">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light"><tr><th>Examination</th><th>Slot Time</th><th>Examiner</th><th>Seats</th><th>Status</th><th class="text-end">Reassign</th></tr></thead>
            <tbody>
              <tr v-if="loading"><td colspan="6" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!slots.length"><td colspan="6" class="text-center py-4 text-muted">No slots found.</td></tr>
              <tr v-else v-for="s in slots" :key="s.slot_id">
                <td><strong>{{ s.exam_title }}</strong> <span class="badge text-bg-light border text-dark">{{ s.course_code }}</span></td>
                <td>{{ s.slot_date }} ({{ s.start_time }}-{{ s.end_time }})</td>
                <td>{{ s.examiner_name }}</td>
                <td>{{ s.active_booked_count }} / {{ s.capacity }}</td>
                <td><span class="badge" :class="statusBadge(s.slot_status)">{{ s.slot_status }}</span></td>
                <td class="text-end">
                  <div class="d-inline-flex gap-1">
                    <select v-model="reassignChoice[s.slot_id]" class="form-select form-select-sm" style="width:160px">
                      <option value="">Examiner...</option>
                      <option v-for="ex in activeExaminers" :key="ex.id" :value="ex.id">{{ ex.name }}</option>
                    </select>
                    <button class="btn btn-sm btn-outline-primary" @click="reassignSlot(s.slot_id)">Apply</button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `,
};

export const AdminBookingsView = {
  data() {
    return { loading: true, bookings: [], q: "", statusFilter: "", rescheduleTarget: null, availableSlots: [], selectedNewSlotId: "" };
  },
  created() {
    this.loadBookings();
  },
  methods: {
    statusBadge,
    loadBookings() {
      return runWithFlag(this, "loading", async () => {
        const params = new URLSearchParams();
        if (this.q) params.set("q", this.q);
        if (this.statusFilter) params.set("status", this.statusFilter);
        const data = await apiFetch(`/api/admin/bookings?${params}`);
        this.bookings = data.bookings || [];
      });
    },
    async openReschedule(booking) {
      this.rescheduleTarget = booking;
      this.selectedNewSlotId = "";
      try {
        const data = await apiFetch(`/api/admin/bookings/${booking.booking_id}/available-slots`);
        this.availableSlots = data.slots || [];
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async confirmReschedule() {
      if (!this.rescheduleTarget || !this.selectedNewSlotId) return;
      try {
        const data = await apiFetch(`/api/admin/bookings/${this.rescheduleTarget.booking_id}/reschedule`, {
          method: "POST",
          body: { new_slot_id: Number(this.selectedNewSlotId) },
        });
        notify(data.message, "success");
        this.rescheduleTarget = null;
        await this.loadBookings();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <h3 class="fw-bold mb-3">Bookings</h3>
      <div class="card border-0 shadow-sm mb-3">
        <div class="card-body py-2">
          <form class="row g-2" @submit.prevent="loadBookings">
            <div class="col-md-5"><input v-model.trim="q" class="form-control form-control-sm" placeholder="Search bookings..." /></div>
            <div class="col-md-3">
              <select v-model="statusFilter" class="form-select form-select-sm"><option value="">All</option><option>Booked</option><option>Completed</option><option>Cancelled</option></select>
            </div>
            <div class="col-md-2"><button class="btn btn-sm btn-outline-primary w-100" type="submit">Filter</button></div>
          </form>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="table-responsive">
          <table class="table table-hover align-middle mb-0 small">
            <thead class="table-light"><tr><th>Student</th><th>Examination</th><th>Slot &amp; Examiner</th><th>Status</th><th>Marks</th><th class="text-end">Action</th></tr></thead>
            <tbody>
              <tr v-if="loading"><td colspan="6" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!bookings.length"><td colspan="6" class="text-center py-4 text-muted">No bookings found.</td></tr>
              <tr v-else v-for="b in bookings" :key="b.booking_id">
                <td><strong>{{ b.student_name }}</strong><div class="text-muted">{{ b.student_email }}</div></td>
                <td>{{ b.exam_title }} <span class="badge text-bg-light border text-dark">{{ b.course_code }}</span></td>
                <td>{{ b.slot_date }} ({{ b.start_time }}-{{ b.end_time }})<div class="text-muted">{{ b.examiner_name }}</div></td>
                <td><span class="badge" :class="statusBadge(b.booking_status)">{{ b.booking_status }}</span></td>
                <td>{{ b.total_marks !== null ? b.total_marks : '-' }}</td>
                <td class="text-end">
                  <button v-if="b.booking_status === 'Booked'" class="btn btn-sm btn-outline-primary" @click="openReschedule(b)">Reschedule</button>
                  <span v-else>-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="rescheduleTarget" class="card border-primary shadow-sm mt-3">
        <div class="card-body small">
          <div class="d-flex justify-content-between mb-2">
            <strong>Reschedule #{{ rescheduleTarget.booking_id }} ({{ rescheduleTarget.student_name }})</strong>
            <button type="button" class="btn-close" @click="rescheduleTarget = null"></button>
          </div>
          <div v-if="!availableSlots.length" class="text-muted">No open alternative slots available.</div>
          <div v-else class="d-flex gap-2">
            <select v-model="selectedNewSlotId" class="form-select form-select-sm" style="max-width:420px">
              <option value="">Select slot...</option>
              <option v-for="s in availableSlots" :key="s.id" :value="s.id">
                {{ s.slot_date }} {{ s.start_time }}-{{ s.end_time }} &middot; {{ s.examiner_name }} ({{ s.capacity - s.active_booked_count }} left)
              </option>
            </select>
            <button class="btn btn-sm btn-primary" @click="confirmReschedule">Confirm</button>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const AdminReportsView = {
  data() {
    return { loading: true, month: new Date().toISOString().slice(0, 7), examinations: [], examiners: [], notifications: [], htmlPreview: "" };
  },
  created() {
    this.loadReports();
  },
  methods: {
    statusBadge,
    loadReports() {
      return runWithFlag(this, "loading", async () => {
        const query = this.month ? `?month=${encodeURIComponent(this.month)}` : "";
        const [reportsData, notifsData] = await Promise.all([
          apiFetch(`/api/admin/reports${query}`),
          apiFetch("/api/admin/notifications"),
        ]);
        this.examinations = reportsData.examinations || [];
        this.examiners = reportsData.examiners || [];
        this.notifications = notifsData.notifications || [];
      });
    },
    async previewHtml() {
      const monthParam = this.month ? `&month=${encodeURIComponent(this.month)}` : "";
      try {
        this.htmlPreview = await fetchTextWithAuth(`/api/admin/reports/monthly/preview?format=html${monthParam}`);
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async downloadPdf() {
      const monthParam = this.month ? `&month=${encodeURIComponent(this.month)}` : "";
      try {
        await downloadBlob(`/api/admin/reports/monthly/preview?format=pdf${monthParam}`, `monthly_report_${this.month || "current"}.pdf`);
      } catch (err) {
        notify(err.message, "danger");
      }
    },
    async dispatchMonthlyEmail() {
      try {
        const data = await apiFetch("/api/admin/jobs/monthly-report", { method: "POST", body: { month: this.month } });
        notify(`Queued (${data.task_id}).`, "success");
        await this.loadReports();
      } catch (err) {
        notify(err.message, "danger");
      }
    },
  },
  template: `
    <div>
      <div class="d-flex flex-wrap justify-content-between align-items-center mb-3 gap-2">
        <h3 class="fw-bold mb-0">Reports &amp; Notifications</h3>
        <div class="d-flex flex-wrap gap-2">
          <input v-model="month" type="month" class="form-control form-control-sm" style="width:160px" />
          <button class="btn btn-sm btn-primary" @click="loadReports">Load</button>
          <button class="btn btn-sm btn-outline-primary" @click="previewHtml">HTML</button>
          <button class="btn btn-sm btn-outline-success" @click="downloadPdf">PDF</button>
          <button class="btn btn-sm btn-success" @click="dispatchMonthlyEmail">Send Email</button>
        </div>
      </div>

      <div v-if="htmlPreview" class="card border-primary shadow-sm mb-3">
        <div class="card-header bg-white d-flex justify-content-between py-2">
          <strong>Monthly HTML Report</strong>
          <button type="button" class="btn-close" @click="htmlPreview = ''"></button>
        </div>
        <iframe :srcdoc="htmlPreview" style="width:100%;height:360px;border:0;"></iframe>
      </div>

      <div class="card border-0 shadow-sm mb-3">
        <div class="table-responsive">
          <table class="table table-hover mb-0 small">
            <thead class="table-light"><tr><th>Examination</th><th>Status</th><th>Slots</th><th>Pending / Done</th><th>Avg Marks</th><th>Range</th></tr></thead>
            <tbody>
              <tr v-if="loading"><td colspan="6" class="text-center py-4 text-muted">Loading...</td></tr>
              <tr v-else-if="!examinations.length"><td colspan="6" class="text-center py-4 text-muted">No records.</td></tr>
              <tr v-else v-for="e in examinations" :key="e.id">
                <td><strong>{{ e.title }}</strong> <span class="badge text-bg-light border text-dark">{{ e.course_code }}</span></td>
                <td><span class="badge" :class="statusBadge(e.status)">{{ e.status }}</span></td>
                <td>{{ e.total_slots }}</td>
                <td>{{ e.pending_bookings }} / {{ e.completed_bookings }}</td>
                <td>{{ e.avg_marks !== null ? e.avg_marks + ' / ' + e.max_marks : '-' }}</td>
                <td>{{ e.lowest_marks !== null ? e.lowest_marks + ' - ' + e.highest_marks : '-' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="row g-3">
        <div class="col-lg-5">
          <div class="card border-0 shadow-sm">
            <div class="card-header bg-white py-2 fw-bold small">Active Examiners</div>
            <table class="table table-sm mb-0 small">
              <thead class="table-light"><tr><th>Name</th><th>Slots</th><th>Evals</th></tr></thead>
              <tbody>
                <tr v-for="ex in examiners" :key="ex.id"><td>{{ ex.name }}</td><td>{{ ex.slots_created }}</td><td>{{ ex.evaluations_completed }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="col-lg-7">
          <div class="card border-0 shadow-sm">
            <div class="card-header bg-white py-2 fw-bold small">Notification Logs</div>
            <table class="table table-sm mb-0 small">
              <thead class="table-light"><tr><th>Channel</th><th>Recipient</th><th>Subject</th><th>Status</th></tr></thead>
              <tbody>
                <tr v-for="n in notifications" :key="n.id">
                  <td>{{ n.channel }}</td><td>{{ n.recipient }}</td><td>{{ n.subject }}</td>
                  <td><span class="badge" :class="statusBadge(n.status)">{{ n.status }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  `,
};
