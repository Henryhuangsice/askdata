import { createApp } from "vue";
import { createRouter, createWebHistory } from "vue-router";
import "./style.css";
import App from "./App.vue";
import ChatView from "./views/ChatView.vue";
import ReviewView from "./views/ReviewView.vue";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "home", component: ChatView },
    { path: "/c/:id", name: "chat", component: ChatView },
    { path: "/review", name: "review", component: ReviewView },
    { path: "/:rest(.*)", redirect: "/" },
  ],
});

createApp(App).use(router).mount("#app");
