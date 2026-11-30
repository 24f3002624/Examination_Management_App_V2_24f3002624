import { homeRouteForRole, restoreSession, store } from "./api.js";
import { HomeView, LoginView, ProfileView, RegisterView } from "./views/PublicViews.js";

const { createRouter, createWebHistory } = window.VueRouter;

const routes = [
  { path: "/", component: HomeView },
  { path: "/login", component: LoginView, meta: { guestOnly: true } },
  { path: "/register", component: RegisterView, meta: { guestOnly: true } },
  { path: "/profile", component: ProfileView, meta: { requiresAuth: true } },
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
