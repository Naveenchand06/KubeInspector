/*
 * kubeinspector.naveenops.com: theme toggle, copy buttons, install configurator,
 * options filter. No framework, no innerHTML: every node is built with textContent.
 */
(function () {
  'use strict';

  var REPO = 'https://github.com/Naveenchand06/KubeInspector';
  var IMAGE = 'ghcr.io/naveenchand06/kubeinspector:2.0.0';
  var CHART = 'oci://ghcr.io/naveenchand06/charts/kubeinspector';
  var MCP_VERSION = '0.2.0';
  var MCP_SHA = {
    amd64: 'cac9b4475bc94d2ba40041b9c1fc828459ad8bbc77c8b1d3804f4ed6a3ef2e61',
    arm64: '72b1c54c4781d291451daac7bde86b1aa3a1a6754563f4e0531e875c593f3705',
  };

  /* ---------------------------------------------------------------- data -- */
  var PROVIDERS = {
    gemini: {
      provider: 'gemini', keyVar: 'GOOGLE_API_KEY', keyHint: 'your-gemini-api-key', extra: '',
      help: 'Google Gemini API. Default model gemini-3.5-flash. Get a key at aistudio.google.com.',
    },
    anthropic: {
      provider: 'anthropic', keyVar: 'ANTHROPIC_API_KEY', keyHint: 'your-anthropic-api-key', extra: 'anthropic',
      help: 'Anthropic Claude API. Default model claude-sonnet-5-5.',
    },
    openai: {
      provider: 'openai', keyVar: 'OPENAI_API_KEY', keyHint: 'your-openai-api-key', extra: 'openai',
      model: 'your-model-id',
      help: 'OpenAI API. Set LLM_MODEL to the model you want; there is no default.',
    },
    deepseek: {
      provider: 'openai-compatible', keyVar: 'LLM_API_KEY', keyHint: 'your-deepseek-api-key', extra: 'openai',
      model: 'deepseek-flash', baseUrl: { all: 'https://api.deepseek.com' },
      help: 'DeepSeek V4.1 Flash through its OpenAI-compatible API. Tested: 12/12 on the eval suite.',
    },
    local: {
      provider: 'openai-compatible', keyVar: '', keyHint: '', extra: 'openai', model: 'your-model-name',
      baseUrl: {
        helm: 'http://ollama.ai.svc.cluster.local:11434/v1',
        docker: 'http://host.docker.internal:11434/v1',
        all: 'http://localhost:11434/v1',
      },
      help: 'Any OpenAI-compatible server you run (vLLM, Ollama, LM Studio). Nothing leaves your network.',
    },
  };

  var METHOD_HELP = {
    helm: 'Runs as a Deployment in your cluster with its own read-only ServiceAccount. Best for teams.',
    docker: 'Runs the web UI in a container on your machine, using your kubeconfig (mounted read-only).',
    cli: 'Ask questions from your terminal. Good for scripts, CI and cron (--json, --exit-code).',
    mcp: 'Adds a read-only “diagnose” tool to Claude Code or Claude Desktop.',
  };
  var POLICY_HELP = {
    'read-only': 'The agent can only read. Write, exec and delete tools don’t exist for it.',
    'read-write': 'Adds scale, create/update and exec. Every write pauses for human approval and is audit-logged. Delete is never possible.',
  };

  /* -------------------------------------------------------------- helpers -- */
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function codeBlock(text) {
    var wrap = el('div', 'code-block');
    var pre = el('pre');
    pre.appendChild(el('code', null, text));
    wrap.appendChild(pre);
    addCopy(wrap, pre);
    return wrap;
  }

  function addCopy(wrap, pre) {
    var btn = el('button', 'code-copy', 'Copy');
    btn.type = 'button';
    btn.setAttribute('aria-label', 'Copy code to clipboard');
    btn.addEventListener('click', function () {
      if (!navigator.clipboard) { btn.textContent = 'Press Ctrl+C'; return; }
      navigator.clipboard.writeText(pre.innerText).then(function () {
        btn.textContent = 'Copied';
        btn.classList.add('is-copied');
        setTimeout(function () { btn.textContent = 'Copy'; btn.classList.remove('is-copied'); }, 1600);
      }, function () { btn.textContent = 'Press Ctrl+C'; });
    });
    wrap.appendChild(btn);
  }

  function baseUrl(p, method) {
    if (!p.baseUrl) return '';
    return p.baseUrl[method] || p.baseUrl.all;
  }

  /** Env vars for the chosen provider/policy, as [name, value] pairs. */
  function envPairs(p, method, policy) {
    var out = [['LLM_PROVIDER', p.provider]];
    if (p.model) out.push(['LLM_MODEL', p.model]);
    var url = baseUrl(p, method);
    if (url) out.push(['LLM_BASE_URL', url]);
    if (p.keyVar) out.push([p.keyVar, p.keyHint]);
    if (policy === 'read-write') out.push(['TOOL_POLICY', 'read-write']);
    return out;
  }

  function mcpBinaryInstall() {
    return [
      '# kubernetes-mcp-server v' + MCP_VERSION + ' (pinned + checksum-verified). Linux shown;',
      '# for macOS/Windows download your file from the GitHub release page.',
      'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/")',
      'curl -fsSLo kubernetes-mcp-server \\',
      '  https://github.com/containers/kubernetes-mcp-server/releases/download/v' + MCP_VERSION + '/kubernetes-mcp-server-linux-$ARCH',
      'case $ARCH in amd64) SUM=' + MCP_SHA.amd64 + ';; arm64) SUM=' + MCP_SHA.arm64 + ';; esac',
      'echo "$SUM  kubernetes-mcp-server" | sha256sum -c -',
      'chmod +x kubernetes-mcp-server && sudo mv kubernetes-mcp-server /usr/local/bin/',
    ].join('\n');
  }

  function sourceInstall(p) {
    return [
      'git clone ' + REPO + '.git',
      'cd KubeInspector',
      'uv sync' + (p.extra ? ' --extra ' + p.extra : '') + '      # needs Python 3.11+ and uv',
    ].join('\n');
  }

  /* ---------------------------------------------------------------- steps -- */
  function steps(method, pk, policy) {
    var p = PROVIDERS[pk];
    var env = envPairs(p, method, policy);
    var s = [];
    var prerelease = {
      kind: 'insight',
      text: 'v2.0.0 isn’t released yet. The signed image and chart appear on GHCR with the first release. Until then, build the image yourself from the repository with “docker build -t kubeinspector:dev .”.',
    };

    if (method === 'helm') {
      s.push({ note: prerelease });
      var secretLines = ['kubectl create namespace kubeinspector', ''];
      if (p.keyVar) {
        secretLines.push('# Your LLM key, stored as a Kubernetes Secret (never in values.yaml)');
        secretLines.push('kubectl -n kubeinspector create secret generic kubeinspector-llm \\');
        secretLines.push('  --from-literal=' + p.keyVar + '=' + p.keyHint);
        secretLines.push('');
      }
      secretLines.push('# A random token that protects the UI and API');
      secretLines.push('kubectl -n kubeinspector create secret generic kubeinspector-api-token \\');
      secretLines.push('  --from-literal=API_AUTH_TOKEN="$(openssl rand -hex 32)"');
      s.push({ title: 'Create the namespace and secrets', code: secretLines.join('\n') });

      var helm = ['helm install kubeinspector ' + CHART + ' \\', '  --version 2.0.0 -n kubeinspector \\'];
      helm.push('  --set llm.provider=' + p.provider + ' \\');
      if (p.model) helm.push('  --set llm.model=' + p.model + ' \\');
      if (baseUrl(p, method)) helm.push('  --set llm.baseUrl=' + baseUrl(p, method) + ' \\');
      if (p.keyVar) helm.push('  --set llm.existingSecret=kubeinspector-llm \\');
      if (policy === 'read-write') helm.push('  --set toolPolicy=read-write --set rbac.write=true \\');
      helm.push('  --set api.authSecret=kubeinspector-api-token');
      s.push({ title: 'Install the chart', code: helm.join('\n') });
      if (pk === 'local') {
        s.push({ note: { kind: 'insight', text: 'The NetworkPolicy only allows LLM traffic on port 443 by default. For an in-cluster model, set networkPolicy.llmEgress.cidrs and .ports to match it.' } });
      }
      s.push({
        title: 'Open it',
        code: [
          'kubectl -n kubeinspector port-forward svc/kubeinspector 8080:8080',
          '# open http://localhost:8080 and paste the token from:',
          'kubectl -n kubeinspector get secret kubeinspector-api-token -o jsonpath="{.data.API_AUTH_TOKEN}" | base64 -d',
        ].join('\n'),
      });
      s.push({
        title: 'Optional: verify the image signature first',
        code: [
          'cosign verify ' + IMAGE + ' \\',
          "  --certificate-identity-regexp 'https://github.com/Naveenchand06/KubeInspector/.github/workflows/release.yml@.*' \\",
          '  --certificate-oidc-issuer https://token.actions.githubusercontent.com',
        ].join('\n'),
      });
      s.push({ note: { kind: 'verify', text: 'For GitOps, the repository includes an Argo CD Application in deploy/gitops/. To limit it to some namespaces, set rbac.namespaces.' } });
    }

    if (method === 'docker') {
      s.push({ note: prerelease });
      var d = ['docker run --rm -p 127.0.0.1:8080:8080 \\', '  --read-only --tmpfs /tmp --cap-drop ALL \\'];
      if (pk === 'local') d.push('  --add-host=host.docker.internal:host-gateway \\');
      env.forEach(function (kv) { d.push('  -e ' + kv[0] + '=' + kv[1] + ' \\'); });
      d.push('  -e KUBECONFIG=/home/app/.kube/config \\');
      d.push('  -v ~/.kube/config:/home/app/.kube/config:ro \\');
      d.push('  ' + IMAGE);
      s.push({ title: 'Run the container', code: d.join('\n') });
      s.push({ title: 'Open it', code: 'open http://localhost:8080' });
      s.push({ note: { kind: 'insight', text: 'Using kind or minikube? The kubeconfig points at 127.0.0.1, which a container can’t reach. Add --network host, or install with Helm instead.' } });
    }

    if (method === 'cli' || method === 'mcp') {
      s.push({ title: 'Get the code', code: sourceInstall(p) });
      s.push({ title: 'Install the Kubernetes MCP server', code: mcpBinaryInstall() });
    }

    if (method === 'cli') {
      var exp = env.map(function (kv) { return 'export ' + kv[0] + '=' + kv[1]; });
      s.push({ title: 'Configure (or put these in a .env file)', code: exp.join('\n') });
      s.push({
        title: 'Ask a question',
        code: [
          'uv run kubeinspector ask "why is checkout crashing?" -n shop',
          'uv run kubeinspector ask "anything broken?" -n prod --json        # machine-readable',
          'uv run kubeinspector ask "health check" -n prod --exit-code       # exit 3 if a problem is found',
          'uv run kubeinspector serve                                       # web UI on http://127.0.0.1:8080',
          'uv run kubeinspector config                                      # show the effective settings',
        ].join('\n'),
      });
    }

    if (method === 'mcp') {
      var add = ['claude mcp add kubeinspector \\'];
      env.forEach(function (kv) { add.push('  -e ' + kv[0] + '=' + kv[1] + ' \\'); });
      add.push('  -- uv --directory "$PWD" run kubeinspector mcp-serve');
      s.push({ title: 'Add it to Claude Code (run inside the KubeInspector folder)', code: add.join('\n') });
      var envObj = {};
      env.forEach(function (kv) { envObj[kv[0]] = kv[1]; });
      envObj.KUBECONFIG = '/home/you/.kube/config';
      var json = { mcpServers: { kubeinspector: {
        command: 'uv', args: ['--directory', '/path/to/KubeInspector', 'run', 'kubeinspector', 'mcp-serve'], env: envObj,
      } } };
      s.push({ title: 'Or Claude Desktop: claude_desktop_config.json', code: JSON.stringify(json, null, 2) });
      s.push({ note: { kind: 'verify', text: 'Then ask Claude: “Use kubeinspector to find out why pods in shop are crashing.” It calls diagnose(question, namespace) and gets the checked diagnosis.' } });
    }

    if (policy === 'read-write') {
      s.push({ note: { kind: 'signal', text: 'Read-write mode: the UI shows a red banner, and the agent can propose scale, create/update or exec calls. Each one pauses until a person approves it. Delete and kubeconfig access are never available. Most teams never need this mode.' } });
    }
    return s;
  }

  /* ------------------------------------------------------------ rendering -- */
  function setupConfigurator() {
    var form = document.querySelector('[data-config]');
    var out = document.querySelector('[data-output]');
    if (!form || !out) return;

    function value(name) {
      var c = form.querySelector('input[name="' + name + '"]:checked');
      return c ? c.value : '';
    }

    function render() {
      var method = value('method'), pk = value('provider'), policy = value('policy');
      form.querySelector('[data-help="method"]').textContent = METHOD_HELP[method];
      form.querySelector('[data-help="provider"]').textContent = PROVIDERS[pk].help;
      form.querySelector('[data-help="policy"]').textContent = POLICY_HELP[policy];

      out.replaceChildren();
      var n = 0;
      steps(method, pk, policy).forEach(function (st) {
        if (st.note) {
          var note = el('p', 'note', st.note.text);
          note.setAttribute('data-accent', st.note.kind);
          out.appendChild(note);
          return;
        }
        n += 1;
        var h = el('h3', 'step-title');
        var num = el('span', 'step-num', String(n).padStart(2, '0'));
        num.setAttribute('data-accent', 'verify');
        h.appendChild(num);
        h.appendChild(document.createTextNode(st.title));
        out.appendChild(h);
        if (st.code) out.appendChild(codeBlock(st.code));
      });
    }

    form.addEventListener('change', render);
    render();
  }

  function setupOptionsFilter() {
    var input = document.querySelector('[data-opt-filter]');
    var table = document.querySelector('[data-opt-table]');
    if (!input || !table) return;
    var rows = Array.prototype.slice.call(table.tBodies[0].rows);
    input.addEventListener('input', function () {
      var q = input.value.trim().toLowerCase();
      var lastGroup = null, groupHasMatch = false;
      rows.forEach(function (r) {
        if (r.classList.contains('group')) {
          if (lastGroup) lastGroup.hidden = !groupHasMatch;
          lastGroup = r; groupHasMatch = false;
          return;
        }
        var match = !q || r.textContent.toLowerCase().indexOf(q) !== -1;
        r.hidden = !match;
        if (match) groupHasMatch = true;
      });
      if (lastGroup) lastGroup.hidden = !groupHasMatch;
    });
  }

  function setupTheme() {
    var btn = document.querySelector('[data-theme-toggle]');
    if (!btn) return;
    function sync() {
      var cur = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
      btn.setAttribute('aria-label', cur === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');
    }
    sync();
    btn.addEventListener('click', function () {
      var next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('nn-theme', next); } catch (e) { /* storage blocked */ }
      sync();
    });
  }

  function setupYear() {
    var y = document.querySelector('[data-year]');
    if (y) y.textContent = String(new Date().getFullYear());
  }

  setupTheme();
  setupConfigurator();
  setupOptionsFilter();
  setupYear();
})();
