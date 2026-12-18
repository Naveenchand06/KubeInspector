<script setup>
// A row of buttons with one choice, for example machines or context sizes.
defineProps({ options: { type: Array, required: true }, label: { type: String, required: true }, small: Boolean })
const model = defineModel({ required: true })
</script>

<template>
  <div class="flex flex-wrap gap-2" role="group" :aria-label="label">
    <button
      v-for="o in options" :key="o.id" type="button" :aria-pressed="o.id === model"
      class="rounded-full border font-medium transition-colors"
      :class="[small ? 'px-3.5 py-1.5 text-sm' : 'px-4 py-2 text-[.95rem]', o.id === model ? 'border-text bg-text text-ink' : 'border-line bg-panel hover:border-text']"
      @click="model = o.id"
    >{{ o.label }}</button>
  </div>
</template>
