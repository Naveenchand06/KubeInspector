// KubeInspector web UI. Vanilla JS, no build step.
//
// XSS rule for this file: model and cluster output are untrusted. They are
// written with textContent / createElement. The only HTML path is Markdown,
// and it always goes marked -> DOMPurify before reaching innerHTML
// (see renderMarkdown). Never assign untrusted strings to innerHTML.
"use strict";

(function () {
    const $ = (id) => document.getElementById(id);
    const resultsArea = $("results-area");
    const emptyState = $("empty-state");
    const form = $("ask-form");
    const promptInput = $("prompt-input");
    const nsInput = $("namespace-input");
    const submitBtn = $("submit-btn");
    const tokenInput = $("token-input");
    const TOKEN_KEY = "kubeinspector.token";

    const DEFAULT_HINTS = [
        ["Pod crashes", "Why is the frontend pod crashing?"],
        ["Pending pods", "Why are pods in the default namespace stuck in Pending?"],
        ["Warning events", "Are there any warning events in the cluster?"],
        ["Service endpoints", "Why does my Service have no endpoints?"],
    ];

    // ---------------------------------------------------------------- DOM helpers
    function el(tag, opts = {}, children = []) {
        const node = document.createElement(tag);
        if (opts.className) node.className = opts.className;
        if (opts.text !== undefined) node.textContent = String(opts.text);
        if (opts.attrs) for (const [k, v] of Object.entries(opts.attrs)) node.setAttribute(k, v);
        for (const child of children) if (child) node.appendChild(child);
        return node;
    }

    function scrollDown() { resultsArea.scrollTop = resultsArea.scrollHeight; }

    // The single sanitizing sink for model-produced Markdown.
    if (window.DOMPurify) {
        window.DOMPurify.addHook("afterSanitizeAttributes", (node) => {
            if (node.tagName === "A") {
                node.setAttribute("rel", "noopener noreferrer nofollow");
                node.setAttribute("target", "_blank");
            }
        });
    }
    function renderMarkdown(text) {
        const div = el("div", { className: "markdown" });
        if (!window.marked || !window.DOMPurify) {
            div.textContent = text;  // fail safe, never fail open
            return div;
        }
        const html = window.marked.parse(String(text), { async: false, gfm: true });
        div.innerHTML = window.DOMPurify.sanitize(html, {
            USE_PROFILES: { html: true },
            FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "iframe", "img"],
            FORBID_ATTR: ["style", "srcset"],
        });
        return div;
    }

    function addMessage(role, bodyNode) {
        emptyState.classList.add("hidden");
        const isUser = role === "user";
        const msg = el("div", { className: "message" }, [
            el("div", { className: `avatar ${isUser ? "user" : "agent"}`, text: isUser ? "You" : "KI" }),
            el("div", { className: "message-content" }, [
                el("div", { className: "message-label", text: isUser ? "You" : "KubeInspector" }),
                bodyNode,
            ]),
        ]);
        resultsArea.appendChild(msg);
        scrollDown();
        return msg;
    }

    function errorBubble(message) {
        return el("div", { className: "bubble error", text: message });
    }

    // ---------------------------------------------------------------- config
    async function loadConfig() {
        try {
            const res = await fetch("/api/config");
            if (!res.ok) return;
            const cfg = await res.json();
            const badges = $("badges");
            const policy = el("span", {
                className: `badge ${cfg.write_enabled ? "danger" : "ok"}`,
                text: cfg.write_enabled ? "READ-WRITE" : "READ-ONLY",
                attrs: { title: "Cluster access policy" },
            });
            badges.appendChild(policy);
            badges.appendChild(el("span", { className: "badge", text: `${cfg.llm_provider}: ${cfg.llm_model}` }));
            if (cfg.self_hosted_llm) badges.appendChild(el("span", { className: "badge info", text: "self-hosted LLM" }));
            if (cfg.demo_mode) badges.appendChild(el("span", { className: "badge info", text: "demo sandbox" }));
            if (cfg.write_enabled) $("write-banner").classList.remove("hidden");
            if (cfg.auth_required) {
                $("auth-row").classList.remove("hidden");
                tokenInput.value = sessionStorage.getItem(TOKEN_KEY) || "";
            }
            const presets = (cfg.preset_prompts || []).map((p) => [p.length > 40 ? p.slice(0, 40) + "…" : p, p]);
            renderHints(presets.length ? presets : DEFAULT_HINTS);
        } catch (_) {
            renderHints(DEFAULT_HINTS);
        }
    }

    function renderHints(hints) {
        const container = $("hints");
        container.replaceChildren();
        for (const [label, prompt] of hints) {
            const chip = el("button", { className: "hint-chip", text: label, attrs: { type: "button", title: prompt } });
            chip.addEventListener("click", () => { promptInput.value = prompt; form.requestSubmit(); });
            container.appendChild(chip);
        }
    }

    // ---------------------------------------------------------------- rendering
    function toolLine(container, ev) {
        const args = Object.entries(ev.args || {}).map(([k, v]) => `${k}=${v}`).join(" ");
        const line = el("div", { className: "tool-status", attrs: { "data-call": ev.call_id || "" } }, [
            el("div", { className: "spinner" }),
            el("span", { text: `${ev.tool} ${args}`.trim() }),
        ]);
        container.appendChild(line);
    }

    function finishToolLine(container, ev) {
        const line = [...container.querySelectorAll(".tool-status")]
            .find((n) => n.getAttribute("data-call") === (ev.call_id || ""));
        if (!line) return;
        const icon = ev.ok ? "✓" : ev.note === "denied" ? "⛔" : ev.note === "budget" ? "⏱" : "✗";
        line.firstChild.replaceWith(el("span", { text: icon }));
        if (!ev.ok) line.classList.add(ev.note === "denied" ? "denied" : "failed");
        if (ev.note) line.appendChild(el("span", { text: `(${ev.note})` }));
    }

    function section(title, children) {
        return el("div", { className: "diag-section" }, [el("h3", { text: title }), ...children]);
    }

    function codeBlock(text) {
        const pre = el("pre", {}, [el("code", { text })]);
        const btn = el("button", { className: "copy-btn", text: "copy", attrs: { type: "button" } });
        btn.addEventListener("click", async () => {
            try { await navigator.clipboard.writeText(text); btn.textContent = "copied"; } catch (_) { /* ignore */ }
        });
        return el("div", { className: "code-block" }, [pre, btn]);
    }

    function renderDiagnosis(d) {
        const pct = Math.round((Number(d.confidence) || 0) * 100);
        const root = el("div", { className: "diagnosis" }, [
            el("div", { className: "diag-summary", text: d.summary }),
            el("div", { className: "diag-meta" }, [
                el("span", { className: "chip", text: d.failure_category }),
                el("span", { className: "confidence" }, [
                    el("span", { text: `confidence ${pct}%` }),
                    el("span", { className: "confidence-bar" }, [
                        el("span", { className: "confidence-fill", attrs: { "data-pct": String(pct) } }),
                    ]),
                ]),
            ]),
        ]);
        // Width set via CSSOM (allowed by CSP), not an inline style attribute.
        root.querySelector(".confidence-fill").style.width = `${pct}%`;

        root.appendChild(section("Root cause", [el("div", { text: d.root_cause })]));

        if (d.affected_resources && d.affected_resources.length) {
            root.appendChild(section("Affected resources", [el("ul", {}, d.affected_resources.map((r) =>
                el("li", { className: "mono", text: `${r.kind}/${r.name}${r.namespace ? `  (ns ${r.namespace})` : ""}` })))]));
        }
        if (d.evidence && d.evidence.length) {
            root.appendChild(section("Evidence", [el("ul", {}, d.evidence.map((e) =>
                el("li", {}, [el("span", { className: "evidence-tool", text: `[${e.tool}] ` }), el("span", { text: e.observation })])))]));
        }
        if (d.remediation && d.remediation.length) {
            root.appendChild(section("Proposed remediation", d.remediation.map((r) => el("div", { className: "remediation" }, [
                el("span", { className: `risk risk-${r.risk}`, text: `risk: ${r.risk}` }),
                el("div", { text: r.description }),
                r.command ? codeBlock(r.command) : null,
                r.command ? el("div", { className: "not-executed", text: "Not executed by KubeInspector. Review before running." }) : null,
            ]))));
        }
        if (d.details_markdown) root.appendChild(section("Details", [renderMarkdown(d.details_markdown)]));
        if (d.security_notes && d.security_notes.length) {
            root.appendChild(section("Security notes", d.security_notes.map((n) => el("div", { className: "security-note", text: n }))));
        }
        if (d.playbooks_used && d.playbooks_used.length) {
            root.appendChild(el("div", { className: "usage", text: `playbooks: ${d.playbooks_used.join(", ")}` }));
        }
        return root;
    }

    // ---------------------------------------------------------------- SSE stream
    function handleEvent(ev, ui) {
        switch (ev.type) {
            case "metadata": break;
            case "tool_start": toolLine(ui.tools, ev); break;
            case "tool_end": finishToolLine(ui.tools, ev); break;
            case "text": ui.progress.appendChild(el("div", { className: "progress-text", text: ev.content })); break;
            case "security": ui.progress.appendChild(el("div", { className: "security-note", text: `⚠ ${ev.message} (${ev.tool})` })); break;
            case "approval_required":
                ui.progress.appendChild(el("div", { className: "approval", text: `Approval required: ${ev.tool} ${JSON.stringify(ev.args)}. ${ev.message}` }));
                break;
            case "diagnosis": ui.body.appendChild(renderDiagnosis(ev.diagnosis)); break;
            case "usage":
                ui.body.appendChild(el("div", { className: "usage", text:
                    `tool calls ${ev.tool_calls} · denied ${ev.denied_tool_calls} · LLM calls ${ev.llm_calls} · tokens ${ev.total_tokens} · redactions ${ev.redactions} · ${ev.elapsed_seconds}s` }));
                break;
            case "error": ui.body.appendChild(errorBubble(ev.message || "Investigation failed.")); break;
            case "done": break;
        }
        scrollDown();
    }

    async function investigate(prompt, namespace) {
        addMessage("user", el("div", { className: "bubble user", text: namespace ? `${prompt}  [ns: ${namespace}]` : prompt }));
        const body = el("div", { className: "bubble" });
        const tools = el("div");
        const progress = el("div");
        body.append(tools, progress);
        const ui = { body, tools, progress };
        addMessage("agent", body);

        const headers = { "Content-Type": "application/json" };
        const token = tokenInput.value.trim();
        if (token) { headers.Authorization = `Bearer ${token}`; sessionStorage.setItem(TOKEN_KEY, token); }

        let res;
        try {
            res = await fetch("/api/investigate", {
                method: "POST", headers, body: JSON.stringify(namespace ? { prompt, namespace } : { prompt }),
            });
        } catch (_) {
            body.appendChild(errorBubble("Cannot reach the KubeInspector server."));
            return;
        }
        if (!res.ok) {
            let detail = `Request failed (${res.status})`;
            try { const j = await res.json(); if (typeof j.detail === "string") detail = j.detail; } catch (_) { /* keep default */ }
            if (res.status === 401) detail = "Authentication required: enter the API token above.";
            body.appendChild(errorBubble(detail));
            return;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const chunks = buffer.split("\n\n");
            buffer = chunks.pop();
            for (const chunk of chunks) {
                const line = chunk.split("\n").find((l) => l.startsWith("data: "));
                if (!line) continue;
                try { handleEvent(JSON.parse(line.slice(6)), ui); } catch (_) { /* skip malformed */ }
            }
        }
        tools.querySelectorAll(".spinner").forEach((s) => s.replaceWith(el("span", { text: "·" })));
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const prompt = promptInput.value.trim();
        const namespace = nsInput.value.trim();
        if (!prompt) return;
        promptInput.value = "";
        submitBtn.disabled = true;
        try { await investigate(prompt, namespace || null); }
        finally { submitBtn.disabled = false; promptInput.focus(); }
    });

    loadConfig();
    promptInput.focus();
})();
