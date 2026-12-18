<script setup>
defineProps({ ok: Boolean, label: { type: String, required: true } })
</script>

<template>
  <span class="inline-flex items-center gap-1.5 font-medium" :class="ok ? 'text-pass' : 'text-block'">
    <svg viewBox="0 0 16 16" class="size-3.5 shrink-0" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="ok ? 'M3.5 8.5l3 3 6-7' : 'M4 4l8 8M12 4l-8 8'" /></svg>
    {{ label }}
  </span>
</template>
