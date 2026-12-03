<template>
  <div class="review-page">
    <div class="inner"><ReviewConsole :headers="headers" :is-reviewer="!!state.me.is_reviewer" /></div>
  </div>
</template>

<script setup>
import ReviewConsole from "../components/ReviewConsole.vue";
import { headers, state } from "../store.js";
</script>

<style scoped>
.review-page { height: 100%; overflow-y: auto; }
.inner { max-width: 960px; margin: 0 auto; padding: 32px 24px 60px; }
</style>
