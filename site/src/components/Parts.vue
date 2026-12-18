<script setup>
defineProps({ parts: { type: Array, required: true } })
</script>

<template><span v-for="(x, i) in parts" :key="i" :class="x.k">{{ x.t }}</span></template>
