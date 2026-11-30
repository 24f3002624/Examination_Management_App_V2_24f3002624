import { homeRouteForRole, restoreSession, store } from "./api.js";
import { HomeView, LoginView, ProfileView, RegisterView } from "./views/PublicViews.js";
import {
  AdminBookingsView, AdminCoursesView, AdminDashboardView, AdminExaminationsView,
  AdminExaminersView, AdminReportsView, AdminRubricsView, AdminSlotsView, AdminStudentsView,
} from "./views/AdminViews.js";
import {
  ExaminerCandidatesView, ExaminerDashboardView, ExaminerExamsView, ExaminerSlotsView,
} from "./views/ExaminerViews.js";
import {
  StudentBookingsView, StudentDashboardView, StudentExamsView, StudentResultsView,
} from "./views/StudentViews.js";

const { createRouter, createWebHistory } = window.VueRouter;

const routes = [
  { path: "/", component: HomeView },
  { path: "/login", component: LoginView, meta: { guestOnly: true } },
  { path: "/register", component: RegisterView, meta: { guestOnly: true } },
  { path: "/profile", component: ProfileView, meta: { requiresAuth: true } },

  { path: "/admin", component: AdminDashboardView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/courses", component: AdminCoursesView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/examiners", component: AdminExaminersView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/students", component: AdminStudentsView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/examinations", component: AdminExaminationsView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/examinations/:id/rubrics", component: AdminRubricsView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/slots", component: AdminSlotsView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/bookings", component: AdminBookingsView, meta: { requiresAuth: true, role: "Admin" } },
  { path: "/admin/reports", component: AdminReportsView, meta: { requiresAuth: true, role: "Admin" } },

  { path: "/examiner", component: ExaminerDashboardView, meta: { requiresAuth: true, role: "Examiner" } },
  { path: "/examiner/examinations", component: ExaminerExamsView, meta: { requiresAuth: true, role: "Examiner" } },
  { path: "/examiner/slots", component: ExaminerSlotsView, meta: { requiresAuth: true, role: "Examiner" } },
  { path: "/examiner/candidates", component: ExaminerCandidatesView, meta: { requiresAuth: true, role: "Examiner" } },

  { path: "/student", component: StudentDashboardView, meta: { requiresAuth: true, role: "Student" } },
  { path: "/student/examinations", component: StudentExamsView, meta: { requiresAuth: true, role: "Student" } },
  { path: "/student/bookings", component: StudentBookingsView, meta: { requiresAuth: true, role: "Student" } },
  { path: "/student/results", component: StudentResultsView, meta: { requiresAuth: true, role: "Student" } },

  { path: "/:pathMatch(.*)*", redirect: "/" },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
  linkActiveClass: "active",
});

router.beforeEach(async (to) => {
  if (!store.authReady) {
    await restoreSession();
  }

  const user = store.user;
  if (to.meta.guestOnly && user) return homeRouteForRole(user.role);
  if (to.meta.requiresAuth && !user) return "/login";
  if (to.meta.role && user && user.role !== to.meta.role) return homeRouteForRole(user.role);
  return true;
});
