<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { cases } from '../data.js'
import Code from './Code.vue'
import Parts from './Parts.vue'
import Pills from './Pills.vue'

const id = ref(cases[0].id)
const current = computed(() => cases.find((c) => c.id === id.value))
// One step per tool call, then the diagnosis. The last step is the resting
// state, and what the prerendered page shows.
const last = computed(() => current.value.trace.length)
const step = ref(last.value)
const done = computed(() => step.value >= last.value)
const root = ref(null)
let timer
let observer

function play() {
  clearInterval(timer)
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
    step.value = last.value
    return
  }
  step.value = 0
  timer = setInterval(() => {
    step.value++
    if (done.value) clearInterval(timer)
  }, 600)
}
function choose(next) {
  id.value = next
  play()
}

onMounted(() => {
  observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return
    observer.disconnect()
    play()
  }, { threshold: 0.35 })
  observer.observe(root.value)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  observer?.disconnect()
})
</script>

<template>
  <div ref="root">
    <Pills :model-value="id" :options="cases" label="Choose a broken workload" @update:model-value="choose" />

    <div class="case mt-5 overflow-hidden rounded-2xl">
      <p class="border-b border-line px-5 py-4 text-lg font-medium sm:px-6">{{ current.ask }}</p>
      <div class="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <section class="border-b border-line p-5 sm:p-6 lg:border-r lg:border-b-0">
          <h3>It looks around</h3>
          <ol class="trace mt-4 space-y-4">
            <li v-for="(t, i) in current.trace" :key="current.id + i" class="grid grid-cols-[1rem_1fr] gap-x-3" :class="[i <= step ? 'opacity-100' : 'opacity-20', { now: i === step }]">
              <span class="dot mt-2 size-2.5 rounded-full" :class="t.denied || t.saw.some((x) => x.k === 'hostile') ? 'bg-block' : 'bg-brand'" aria-hidden="true" />
              <div class="min-w-0">
                <p class="font-mono text-sm text-muted">{{ t.tool }}</p>
                <p class="mt-0.5 text-[.95rem] leading-snug wrap-anywhere"><Parts :parts="t.saw" /></p>
              </div>
            </li>
          </ol>
          <p class="mt-5 text-sm text-muted">{{ current.calls }} tool calls in {{ current.seconds }} seconds. These are the ones that mattered.</p>
        </section>

        <section class="min-w-0 p-5 transition-opacity duration-300 sm:p-6" :class="done ? 'opacity-100' : 'opacity-20'">
          <h3>It finds the cause</h3>
          <p class="mt-3 text-lg leading-snug">{{ current.cause }}</p>
          <p class="mt-3 text-sm text-muted"><span class="font-mono">{{ current.category }}</span>, {{ current.confidence }}% confident</p>
          <p v-if="current.note" class="mt-4 rounded-xl bg-well px-4 py-3 text-[.95rem]">{{ current.note }}</p>
          <Code class="mt-5 bg-ink!" wrap :label="`Suggested fix, ${current.risk} risk. You run it.`" :code="current.fix" />
        </section>
      </div>
    </div>
    <p class="mt-3 text-sm text-muted">Recorded from the test suite with DeepSeek V4.1 Flash on a real cluster, and shortened.</p>
  </div>
</template>
