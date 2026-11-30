import { apiFetch, clearSession, dismissAlert, homeRouteForRole, notify, store } from "./api.js";
import { router } from "./router.js";

const { createApp } = window.Vue;
const { useRouter } = window.VueRouter;

const AppRoot = {
  template: `
    <div class="d-flex flex-column min-vh-100">
      <nav class="navbar navbar-expand-lg navbar-dark bg-dark shadow-sm sticky-top">
        <div class="container">
          <router-link class="navbar-brand fw-bold d-flex align-items-center gap-2" to="/">
            <i class="bi bi-mortarboard-fill text-primary"></i>
            <span>ExamPortal</span>
          </router-link>

          <button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#mainNav">
            <span class="navbar-toggler-icon"></span>
          </button>

          <div class="collapse navbar-collapse" id="mainNav">
            <ul class="navbar-nav me-auto mb-2 mb-lg-0 small">
              <template v-if="store.user && store.user.role === 'Admin'">
                <li class="nav-item"><router-link class="nav-link" to="/admin">Dashboard</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/courses">Courses</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/examiners">Examiners</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/students">Students</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/examinations">Examinations</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/slots">Slots</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/bookings">Bookings</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/admin/reports">Reports</router-link></li>
              </template>

              <template v-else-if="store.user && store.user.role === 'Examiner'">
                <li class="nav-item"><router-link class="nav-link" to="/examiner">Dashboard</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/examiner/examinations">Examinations</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/examiner/slots">My Slots</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/examiner/candidates">Candidates</router-link></li>
              </template>

              <template v-else-if="store.user && store.user.role === 'Student'">
                <li class="nav-item"><router-link class="nav-link" to="/student">Dashboard</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/student/examinations">Examinations</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/student/bookings">My Bookings</router-link></li>
                <li class="nav-item"><router-link class="nav-link" to="/student/results">Results</router-link></li>
              </template>
            </ul>

            <div class="d-flex align-items-center gap-2">
              <template v-if="store.user">
                <span class="badge text-bg-secondary">{{ store.user.role }}</span>
                <router-link to="/profile" class="btn btn-sm btn-outline-light">
                  <i class="bi bi-person-circle me-1"></i>{{ store.user.name }}
                </router-link>
                <button class="btn btn-sm btn-outline-danger" @click="logout">Logout</button>
              </template>
              <template v-else>
                <router-link to="/login" class="btn btn-sm btn-outline-light">Sign In</router-link>
                <router-link to="/register" class="btn btn-sm btn-primary">Register</router-link>
              </template>
            </div>
          </div>
        </div>
      </nav>

      <main class="container py-4 flex-grow-1">
        <div v-if="store.alerts.length" class="mb-3">
          <div v-for="alert in store.alerts" :key="alert.id" class="alert alert-dismissible fade show py-2 small" :class="'alert-' + alert.type">
            {{ alert.message }}
            <button type="button" class="btn-close py-2" @click="dismissAlert(alert.id)"></button>
          </div>
        </div>

        <router-view></router-view>
      </main>

      <footer class="bg-white border-top py-3 mt-auto">
        <div class="container small text-muted text-center">Examination Management Portal</div>
      </footer>
    </div>
  `,
  setup() {
    const vueRouter = useRouter();

    async function logout() {
      try {
        await apiFetch("/api/auth/logout", { method: "POST" });
      } catch {
        // Clear local session even if the token has already expired
      }
      clearSession();
      notify("You have been logged out.", "info");
      vueRouter.push("/login");
    }

    return { store, dismissAlert, homeRouteForRole, logout };
  },
};

const app = createApp(AppRoot);
app.use(router);
app.mount("#app");
