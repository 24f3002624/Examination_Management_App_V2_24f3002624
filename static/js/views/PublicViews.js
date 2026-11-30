import { apiFetch, homeRouteForRole, notify, runWithFlag, setSession, statusBadge, store, updateStoredUser } from "../api.js";

export const HomeView = {
  data() {
    return { store, examinations: [], loading: true };
  },
  created() {
    this.loadPublic();
  },
  methods: {
    statusBadge,
    homeRouteForRole,
    loadPublic() {
      return runWithFlag(this, "loading", async () => {
        const data = await apiFetch("/api/public/examinations");
        this.examinations = data.examinations || [];
      });
    },
  },
  template: `
    <div>
      <div class="p-4 p-md-5 mb-4 rounded-3 bg-white border shadow-sm">
        <h1 class="display-6 fw-bold mb-2">Examination Management Portal</h1>
        <p class="lead text-muted mb-3">Schedule examinations, book evaluation slots, and view published results.</p>
        <div class="d-flex flex-wrap gap-2">
          <router-link v-if="store.user" :to="homeRouteForRole(store.user.role)" class="btn btn-primary">
            Open {{ store.user.role }} Workspace
          </router-link>
          <template v-else>
            <router-link to="/login" class="btn btn-primary">Sign In</router-link>
            <router-link to="/register" class="btn btn-outline-secondary">Student Registration</router-link>
          </template>
        </div>
      </div>

      <div class="card border-0 shadow-sm">
        <div class="card-header bg-white d-flex justify-content-between align-items-center">
          <h6 class="mb-0 fw-bold">Upcoming &amp; Open Examinations</h6>
          <button class="btn btn-sm btn-outline-secondary" @click="loadPublic" :disabled="loading">Refresh</button>
        </div>
        <div class="card-body">
          <div v-if="loading" class="text-center py-3 text-muted">Loading...</div>
          <div v-else-if="!examinations.length" class="text-center py-3 text-muted">No open examinations right now.</div>
          <div v-else class="row g-3">
            <div v-for="exam in examinations" :key="exam.id" class="col-md-6 col-lg-4">
              <div class="card h-100 border">
                <div class="card-body small">
                  <div class="d-flex justify-content-between mb-2">
                    <span class="badge text-bg-light border text-dark">{{ exam.course_code }}</span>
                    <span class="badge" :class="statusBadge(exam.status)">{{ exam.status }}</span>
                  </div>
                  <h6 class="fw-bold mb-1">{{ exam.title }}</h6>
                  <div class="text-muted">{{ exam.course_name }}</div>
                  <div class="text-secondary mt-2">
                    {{ exam.exam_type }} &middot; {{ exam.duration_minutes }} min &middot; {{ exam.exam_date }} &middot; Slots: {{ exam.available_slots }}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const LoginView = {
  data() {
    return { email: "", password: "", submitting: false, errorMsg: "" };
  },
  methods: {
    fillDemo(email, password) {
      this.email = email;
      this.password = password;
      this.errorMsg = "";
    },
    async submitLogin() {
      this.errorMsg = "";
      this.submitting = true;
      try {
        const data = await apiFetch("/api/auth/login", {
          method: "POST",
          body: { email: this.email, password: this.password },
        });
        setSession(data.access_token, data.user);
        notify(`Welcome back, ${data.user.name}.`, "success");
        this.$router.push(homeRouteForRole(data.user.role));
      } catch (err) {
        this.errorMsg = err.message;
      } finally {
        this.submitting = false;
      }
    },
  },
  template: `
    <div class="row justify-content-center">
      <div class="col-md-5">
        <div class="card border-0 shadow-sm">
          <div class="card-body p-4">
            <h4 class="fw-bold mb-3">Sign In</h4>
            <div v-if="errorMsg" class="alert alert-danger py-2 small">{{ errorMsg }}</div>
            <form @submit.prevent="submitLogin">
              <div class="mb-3">
                <label class="form-label">Email</label>
                <input v-model.trim="email" type="email" class="form-control" required />
              </div>
              <div class="mb-3">
                <label class="form-label">Password</label>
                <input v-model="password" type="password" class="form-control" required />
              </div>
              <button class="btn btn-primary w-100" type="submit" :disabled="submitting">
                {{ submitting ? 'Signing in...' : 'Sign In' }}
              </button>
            </form>
            <div class="d-flex justify-content-between small mt-3 mb-2">
              <span class="text-muted">New student?</span>
              <router-link to="/register">Register</router-link>
            </div>
            <div class="bg-light rounded p-2 small d-flex flex-wrap gap-2 align-items-center">
              <span class="fw-semibold">Demo:</span>
              <button type="button" class="btn btn-sm btn-outline-danger" @click="fillDemo('admin@example.com', 'Admin@123')">Admin</button>
              <button type="button" class="btn btn-sm btn-outline-primary" @click="fillDemo('examiner@example.com', 'Examiner@123')">Examiner</button>
              <button type="button" class="btn btn-sm btn-outline-success" @click="fillDemo('student@example.com', 'Student@123')">Student</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const RegisterView = {
  data() {
    return {
      name: "",
      student_id_code: "",
      email: "",
      contact_details: "",
      password: "",
      confirm_password: "",
      submitting: false,
      errorMsg: "",
    };
  },
  methods: {
    async submitRegister() {
      this.errorMsg = "";
      if (this.password.length < 8) {
        this.errorMsg = "Password must be at least 8 characters.";
        return;
      }
      if (this.password !== this.confirm_password) {
        this.errorMsg = "Passwords do not match.";
        return;
      }

      this.submitting = true;
      try {
        await apiFetch("/api/auth/register", {
          method: "POST",
          body: {
            name: this.name,
            email: this.email,
            password: this.password,
            role: "Student",
            contact_details: this.contact_details,
            student_id_code: this.student_id_code,
          },
        });
        notify("Registration successful. Please sign in.", "success");
        this.$router.push("/login");
      } catch (err) {
        this.errorMsg = err.message;
      } finally {
        this.submitting = false;
      }
    },
  },
  template: `
    <div class="row justify-content-center">
      <div class="col-md-6">
        <div class="card border-0 shadow-sm">
          <div class="card-body p-4">
            <h4 class="fw-bold mb-3">Student Registration</h4>
            <div v-if="errorMsg" class="alert alert-danger py-2 small">{{ errorMsg }}</div>
            <form @submit.prevent="submitRegister" class="row g-3">
              <div class="col-md-6"><label class="form-label">Full Name *</label><input v-model.trim="name" class="form-control" required /></div>
              <div class="col-md-6"><label class="form-label">Roll / ID Code</label><input v-model.trim="student_id_code" class="form-control" /></div>
              <div class="col-md-6"><label class="form-label">Email *</label><input v-model.trim="email" type="email" class="form-control" required /></div>
              <div class="col-md-6"><label class="form-label">Contact</label><input v-model.trim="contact_details" class="form-control" /></div>
              <div class="col-md-6"><label class="form-label">Password *</label><input v-model="password" type="password" class="form-control" required minlength="8" /></div>
              <div class="col-md-6"><label class="form-label">Confirm Password *</label><input v-model="confirm_password" type="password" class="form-control" required minlength="8" /></div>
              <div class="col-12">
                <button class="btn btn-primary w-100" type="submit" :disabled="submitting">
                  {{ submitting ? 'Creating account...' : 'Create Student Account' }}
                </button>
              </div>
            </form>
            <div class="text-center small mt-3">Already registered? <router-link to="/login">Sign In</router-link></div>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const ProfileView = {
  data() {
    return {
      loading: true,
      saving: false,
      form: {
        role: "",
        name: "",
        email: "",
        contact_details: "",
        student_id_code: "",
        department: "",
        qualification: "",
        current_password: "",
        new_password: "",
        confirm_password: "",
      },
    };
  },
  created() {
    runWithFlag(this, "loading", async () => {
      const data = await apiFetch("/api/profile");
      const user = data.user || {};
      const profile = user.examiner_profile || {};

      this.form.role = user.role || "";
      this.form.name = user.name || "";
      this.form.email = user.email || "";
      this.form.contact_details = user.contact_details || profile.contact_details || "";
      this.form.student_id_code = user.student_id_code || "";
      this.form.department = profile.department || user.department || "";
      this.form.qualification = profile.qualification || user.qualification || "";
    });
  },
  methods: {
    async saveProfile() {
      if (this.form.new_password && this.form.new_password !== this.form.confirm_password) {
        notify("New password and confirmation do not match.", "danger");
        return;
      }

      await runWithFlag(this, "saving", async () => {
        const data = await apiFetch("/api/profile", { method: "PUT", body: this.form });
        updateStoredUser(data.user);
        this.form.current_password = "";
        this.form.new_password = "";
        this.form.confirm_password = "";
        notify("Profile updated.", "success");
      });
    },
  },
  template: `
    <div class="row justify-content-center">
      <div class="col-lg-8">
        <div class="card border-0 shadow-sm">
          <div class="card-header bg-white d-flex justify-content-between align-items-center">
            <h5 class="mb-0 fw-bold">My Profile</h5>
            <span class="badge text-bg-primary">{{ form.role }}</span>
          </div>
          <div class="card-body p-4">
            <div v-if="loading" class="text-center py-4 text-muted">Loading...</div>
            <form v-else @submit.prevent="saveProfile" class="row g-3">
              <div class="col-md-6"><label class="form-label">Full Name *</label><input v-model.trim="form.name" class="form-control" required /></div>
              <div class="col-md-6"><label class="form-label">Email *</label><input v-model.trim="form.email" type="email" class="form-control" required /></div>
              <div class="col-md-6"><label class="form-label">Contact</label><input v-model.trim="form.contact_details" class="form-control" /></div>
              <div v-if="form.role === 'Student'" class="col-md-6"><label class="form-label">Roll Code</label><input v-model.trim="form.student_id_code" class="form-control" /></div>
              <template v-if="form.role === 'Examiner'">
                <div class="col-md-6"><label class="form-label">Department</label><input v-model.trim="form.department" class="form-control" /></div>
                <div class="col-12"><label class="form-label">Qualification</label><input v-model.trim="form.qualification" class="form-control" /></div>
              </template>
              <div class="col-12"><hr class="my-1" /><h6 class="fw-semibold mb-0">Change Password</h6></div>
              <div class="col-md-4"><label class="form-label small">Current</label><input v-model="form.current_password" type="password" class="form-control" /></div>
              <div class="col-md-4"><label class="form-label small">New</label><input v-model="form.new_password" type="password" class="form-control" minlength="8" /></div>
              <div class="col-md-4"><label class="form-label small">Confirm New</label><input v-model="form.confirm_password" type="password" class="form-control" minlength="8" /></div>
              <div class="col-12 text-end">
                <button class="btn btn-primary" type="submit" :disabled="saving">{{ saving ? 'Saving...' : 'Save Changes' }}</button>
              </div>
            </form>
          </div>
        </div>
      </div>
    </div>
  `,
};
