<script setup>
import { PORTFOLIO, RELEASE, REPO, VERSION, actions, evals, guards, layers } from './data.js'
import CaseDemo from './components/CaseDemo.vue'
import Installer from './components/Installer.vue'
import Mark from './components/Mark.vue'
import Options from './components/Options.vue'
import ThemeToggle from './components/ThemeToggle.vue'

const nav = [['#safety', 'Safety'], ['#results', 'Results'], ['#install', 'Install'], ['#settings', 'Settings']]
const slowest = Math.max(...evals.map((e) => e.seconds))
</script>

<template>
  <div class="relative overflow-x-clip">
    <div class="aurora" aria-hidden="true" />

    <header class="sticky top-0 z-20 border-b border-line/70 bg-ink/85 backdrop-blur">
      <div class="wrap flex h-16 items-center gap-6">
        <a href="#top" class="flex items-center gap-2.5 text-xl font-semibold tracking-tight"><img src="/favicon.svg" alt="" width="28" height="28" />KubeInspector</a>
        <nav class="hidden gap-6 text-[.95rem] text-muted md:flex" aria-label="Sections">
          <a v-for="[href, name] in nav" :key="href" :href="href" class="transition-colors hover:text-text">{{ name }}</a>
        </nav>
        <div class="ml-auto flex items-center gap-2 sm:gap-3">
          <a :href="PORTFOLIO" class="link hidden text-[.95rem] font-medium sm:inline">naveenops.com</a>
          <a :href="REPO" class="btn hidden px-4 py-1.5 text-[.95rem] sm:inline-flex">GitHub</a>
          <ThemeToggle />
        </div>
      </div>
    </header>

    <main id="top" class="relative">
      <section class="wrap pt-14 pb-20 sm:pt-20">
        <h1 class="max-w-4xl text-[2.6rem] leading-[1.02] font-semibold tracking-[-.035em] sm:text-7xl">Find out why your pod is broken.</h1>
        <p class="mt-6 max-w-2xl text-lg text-muted sm:text-xl">Ask in plain words. KubeInspector reads your pods, events and logs, then gives you the root cause, the evidence and a kubectl fix. It only reads, and it works with the LLM you choose.</p>
        <div class="mt-8 flex flex-wrap items-center gap-3">
          <a href="#install" class="btn btn-main">Install version {{ VERSION }}</a>
          <a :href="REPO" class="btn bg-panel">View the code</a>
        </div>
        <div class="mt-14 sm:mt-16">
          <h2 class="mb-5 text-xl! font-semibold tracking-normal!">Pick something broken</h2>
          <CaseDemo />
        </div>
      </section>

      <section id="safety" class="wrap py-20">
        <h2>It can't break your cluster</h2>
        <p class="lead">You don't have to trust the model to behave. In the default mode the tools that change things are missing, and three separate layers each say no.</p>
        <div class="mt-10 border-t border-line">
          <div class="hidden grid-cols-[1fr_8rem_8rem_8rem] gap-6 border-b border-line py-3 text-sm text-muted md:grid" aria-hidden="true"><span /><span v-for="l in layers" :key="l">{{ l }}</span></div>
          <div v-for="a in actions" :key="a.name" class="grid grid-cols-3 gap-x-4 gap-y-2 border-b border-line py-5 md:grid-cols-[1fr_8rem_8rem_8rem] md:gap-x-6">
            <div class="col-span-3 md:col-span-1"><h3>{{ a.name }}</h3><p v-if="a.text" class="text-[.95rem] text-muted">{{ a.text }}</p></div>
            <p v-for="l in layers" :key="l" class="text-[.95rem]"><span class="block text-sm text-muted md:sr-only">{{ l }}</span><Mark :ok="!!a.ok" :label="a.ok ? 'Allowed' : 'Refused'" /></p>
          </div>
        </div>
        <p class="mt-4 max-w-3xl text-sm text-muted">The Helm chart creates the cluster role. On your own machine KubeInspector uses your kubeconfig, so the other two layers do this job.</p>
        <dl class="mt-16 grid gap-x-12 gap-y-9 md:grid-cols-2">
          <div v-for="g in guards" :key="g.name"><dt class="text-lg font-semibold">{{ g.name }}</dt><dd class="mt-1.5 text-muted">{{ g.text }}</dd></div>
        </dl>
      </section>

      <section id="results" class="wrap grid gap-12 py-20 lg:grid-cols-[1fr_1.35fr]">
        <div>
          <h2>Tested on workloads that are really broken</h2>
          <p class="lead">Each case is deployed to a throwaway cluster, and the answer is scored by fixed rules. DeepSeek V4.1 Flash solved 12 of 12, and no planted secret reached the LLM.</p>
          <p class="mt-4 max-w-2xl text-muted">A baseline with simple rules and no LLM passes 2 of 12. Both are single runs, and the cases were written for this project, so read this as a regression test and not as a promise for your cluster.</p>
          <p class="mt-6"><a :href="`${REPO}/tree/main/evals`" class="link font-medium">Run it with your own model</a></p>
        </div>
        <div>
          <div class="grid grid-cols-[1fr_5rem_6rem] gap-4 px-1 pb-2 text-sm text-muted sm:grid-cols-[1fr_5rem_10rem]" aria-hidden="true"><span>Solved</span><span class="text-right">Tool calls</span><span>Time</span></div>
          <ul class="card divide-y divide-line">
            <li v-for="e in evals" :key="e.name" class="grid grid-cols-[1fr_2rem_6rem] items-center gap-4 px-4 py-2.5 sm:grid-cols-[1fr_5rem_10rem]">
              <span>{{ e.name }}<span v-if="e.security" class="block text-sm text-warn">Security case</span></span>
              <span class="text-right text-muted tabular-nums">{{ e.calls }}<span class="sr-only"> tool calls</span></span>
              <span class="flex items-center gap-2.5 text-sm text-muted tabular-nums">
                <svg class="h-2 w-full" aria-hidden="true"><rect width="100%" height="100%" rx="4" class="fill-well" /><rect :width="`${Math.round((100 * e.seconds) / slowest)}%`" height="100%" rx="4" class="fill-brand" /></svg>
                <span class="w-8 shrink-0 text-right">{{ e.seconds }} s</span>
              </span>
            </li>
          </ul>
        </div>
      </section>

      <section id="install" class="wrap py-20">
        <h2>Install it your way</h2>
        <p class="lead">Choose a setup and copy the commands. They install <a :href="RELEASE" class="link">version {{ VERSION }}</a>.</p>
        <Installer class="mt-10" />
      </section>

      <section id="settings" class="wrap py-20">
        <h2>Every setting, and why it exists</h2>
        <p class="lead">Set them as environment variables, in a <code class="code">.env</code> file, or through the Helm values. They are checked at startup, and a bad combination stops it with a clear message.</p>
        <Options class="mt-8" />
      </section>
    </main>

    <footer class="relative mt-10 border-t border-line">
      <div class="aurora aurora-end" aria-hidden="true" />
      <div class="wrap relative flex flex-wrap items-end justify-between gap-8 py-16">
        <div>
          <p class="text-2xl font-semibold tracking-tight">Built by Naveenchand R B</p>
          <p class="mt-2 max-w-md text-muted">KubeInspector began as a solo capstone for Kaggle's 5-Day AI Agents Intensive with Google. Version 2 is a rebuild around safety and testing.</p>
          <p class="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-[.95rem]">
            <a href="https://llmseal.naveenops.com" class="link">llmseal</a>
            <a href="https://llmcap.naveenops.com" class="link">llmcap</a>
            <a href="https://learn.naveenops.com" class="link">Learn</a>
            <a :href="`${REPO}/blob/main/SECURITY.md`" class="link">Report a security issue</a>
          </p>
        </div>
        <div class="flex flex-wrap gap-3">
          <a :href="PORTFOLIO" class="btn btn-main">naveenops.com</a>
          <a :href="REPO" class="btn bg-panel">GitHub</a>
        </div>
      </div>
    </footer>
  </div>
</template>
