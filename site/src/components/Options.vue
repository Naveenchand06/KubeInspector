<script setup>
import { computed, ref } from 'vue'
import groups from '../options.json'

const query = ref('')
const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return groups
  return groups
    .map((g) => ({ ...g, rows: g.rows.filter((r) => `${r.name} ${r.value} ${r.text}`.toLowerCase().includes(q)) }))
    .filter((g) => g.rows.length)
})
</script>

<template>
  <div>
    <label class="block max-w-md">
      <span class="sr-only">Search the settings</span>
      <input v-model="query" type="search" placeholder="Search, for example token or timeout" class="w-full rounded-full border border-line bg-panel px-5 py-2.5 placeholder:text-muted" />
    </label>
    <div class="mt-8 space-y-3" aria-live="polite">
      <details v-for="(g, i) in shown" :key="g.name" class="card group" :open="!!query.trim() || i === 0">
        <summary class="flex list-none items-center gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <svg viewBox="0 0 16 16" class="size-4 text-muted transition-transform group-open:rotate-90" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3l5 5-5 5" /></svg>
          <span class="text-lg font-semibold">{{ g.name }}</span>
          <span class="ml-auto text-sm text-muted">{{ g.rows.length }} {{ g.rows.length === 1 ? 'setting' : 'settings' }}</span>
        </summary>
        <dl class="border-t border-line px-5">
          <div v-for="r in g.rows" :key="r.name" class="grid gap-x-6 gap-y-1 border-b border-line py-3.5 last:border-0 md:grid-cols-[18.5rem_1fr]">
            <dt class="min-w-0"><code class="font-mono text-[.84rem] font-medium wrap-anywhere">{{ r.name }}</code><span class="block text-sm text-muted">{{ r.sometimes ? 'Depends on your setup' : r.value === 'unset' ? 'Not set' : `Default: ${r.value}` }}</span></dt>
            <dd class="text-[.95rem] text-muted">{{ r.text }}</dd>
          </div>
        </dl>
      </details>
      <p v-if="!shown.length" class="text-muted">No setting matches “{{ query }}”.</p>
    </div>
  </div>
</template>
