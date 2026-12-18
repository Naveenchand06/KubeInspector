<script setup>
import { computed, ref } from 'vue'
import { methods, policies, providers, steps } from '../install.js'
import Code from './Code.vue'
import Pills from './Pills.vue'

const method = ref('helm')
const provider = ref('gemini')
const policy = ref('read-only')
const list = computed(() => steps(method.value, provider.value, policy.value))
const help = (options, id) => options.find((o) => o.id === id).help
</script>

<template>
  <div class="grid items-start gap-8 lg:grid-cols-[19rem_minmax(0,1fr)] lg:gap-12">
    <div class="space-y-7 lg:sticky lg:top-24">
      <div>
        <h3 class="mb-3">Where it runs</h3>
        <Pills v-model="method" small :options="methods" label="Where it runs" />
        <p class="mt-3 text-[.95rem] text-muted">{{ help(methods, method) }}</p>
      </div>
      <div>
        <h3 class="mb-3">Which LLM it uses</h3>
        <Pills v-model="provider" small :options="providers" label="Which LLM it uses" />
        <p class="mt-3 text-[.95rem] text-muted">{{ help(providers, provider) }}</p>
      </div>
      <div>
        <h3 class="mb-3">What it may do</h3>
        <Pills v-model="policy" small :options="policies" label="What it may do" />
        <p class="mt-3 text-[.95rem] text-muted">{{ help(policies, policy) }}</p>
      </div>
    </div>
    <ol class="min-w-0 space-y-6">
      <li v-for="(s, i) in list" :key="s.title">
        <Code :label="`${i + 1}. ${s.title}`" :code="s.code" />
        <p v-if="s.note" class="mt-3 text-[.95rem] text-muted">{{ s.note }}</p>
      </li>
    </ol>
  </div>
</template>
