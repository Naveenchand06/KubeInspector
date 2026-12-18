// Builds the install commands for one combination of choices.
import { REPO, VERSION } from './data.js'

const IMAGE = `ghcr.io/naveenchand06/kubeinspector:${VERSION}`
const CHART = 'oci://ghcr.io/naveenchand06/charts/kubeinspector'
const MCP_VERSION = '0.2.0'
const MCP_SHA = {
  amd64: 'cac9b4475bc94d2ba40041b9c1fc828459ad8bbc77c8b1d3804f4ed6a3ef2e61',
  arm64: '72b1c54c4781d291451daac7bde86b1aa3a1a6754563f4e0531e875c593f3705',
}

export const methods = [
  { id: 'helm', label: 'Kubernetes', help: 'Runs in your cluster with its own read-only service account. Best for a team.' },
  { id: 'docker', label: 'Docker', help: 'Runs the web UI on your machine with your kubeconfig, mounted read-only.' },
  { id: 'cli', label: 'Terminal', help: 'Ask from the command line. Works in scripts, CI and cron.' },
  { id: 'mcp', label: 'Claude', help: 'Gives Claude Code or Claude Desktop a read-only diagnose tool.' },
]

export const providers = [
  { id: 'gemini', label: 'Gemini', provider: 'gemini', key: 'GOOGLE_API_KEY', help: 'Uses gemini-3.5-flash unless you set another model.' },
  { id: 'anthropic', label: 'Claude', provider: 'anthropic', key: 'ANTHROPIC_API_KEY', extra: 'anthropic', help: 'Uses claude-sonnet-5-5 unless you set another model.' },
  { id: 'openai', label: 'OpenAI', provider: 'openai', key: 'OPENAI_API_KEY', extra: 'openai', model: 'your-model-id', help: 'There is no default model, so fill in the one you want.' },
  { id: 'deepseek', label: 'DeepSeek', provider: 'openai-compatible', key: 'LLM_API_KEY', extra: 'openai', model: 'deepseek-flash', url: () => 'https://api.deepseek.com', help: 'The model behind the test results on this page.' },
  {
    id: 'local', label: 'Self-hosted', provider: 'openai-compatible', extra: 'openai', model: 'your-model-name',
    url: (method) => ({ helm: 'http://ollama.ai.svc.cluster.local:11434/v1', docker: 'http://host.docker.internal:11434/v1' })[method] ?? 'http://localhost:11434/v1',
    help: 'Ollama, vLLM or any OpenAI-compatible server. Cluster data stays on your network.',
  },
]

export const policies = [
  { id: 'read-only', label: 'Read only', help: 'The default. The agent has no tool that could change anything.' },
  { id: 'read-write', label: 'Read and write', help: 'Adds scale, edit and exec. Each call waits until a person approves it. Deleting stays impossible.' },
]

const lines = (...l) => l.flat().filter((x) => x !== false && x != null).join('\n')

export function steps(methodId, providerId, policy) {
  const llm = providers.find((x) => x.id === providerId)
  const url = llm.url?.(methodId)
  const write = policy === 'read-write'
  const env = [
    ['LLM_PROVIDER', llm.provider],
    llm.model && ['LLM_MODEL', llm.model],
    url && ['LLM_BASE_URL', url],
    llm.key && [llm.key, 'your-api-key'],
    write && ['TOOL_POLICY', 'read-write'],
  ].filter(Boolean)

  if (methodId === 'helm') {
    return [
      {
        title: 'Create the secrets',
        code: lines(
          'kubectl create namespace kubeinspector',
          llm.key && ['kubectl -n kubeinspector create secret generic kubeinspector-llm \\', `  --from-literal=${llm.key}=your-api-key`],
          '# protects the web UI and the API',
          'kubectl -n kubeinspector create secret generic kubeinspector-api-token \\',
          '  --from-literal=API_AUTH_TOKEN="$(openssl rand -hex 32)"',
        ),
      },
      {
        title: 'Install the chart',
        code: lines(
          `helm install kubeinspector ${CHART} \\`,
          `  --version ${VERSION} -n kubeinspector \\`,
          `  --set llm.provider=${llm.provider} \\`,
          llm.model && `  --set llm.model=${llm.model} \\`,
          url && `  --set llm.baseUrl=${url} \\`,
          llm.key && '  --set llm.existingSecret=kubeinspector-llm \\',
          write && '  --set toolPolicy=read-write --set rbac.write=true \\',
          '  --set api.authSecret=kubeinspector-api-token',
        ),
        note: providerId === 'local' && 'The network policy only lets LLM traffic out on port 443. For a model in your cluster, set networkPolicy.llmEgress.cidrs and networkPolicy.llmEgress.ports as well.',
      },
      {
        title: 'Open it on localhost:8080',
        code: lines(
          '# prints the token that the page asks for',
          'kubectl -n kubeinspector get secret kubeinspector-api-token \\',
          '  -o jsonpath="{.data.API_AUTH_TOKEN}" | base64 -d; echo',
          'kubectl -n kubeinspector port-forward svc/kubeinspector 8080:8080',
        ),
      },
    ]
  }

  if (methodId === 'docker') {
    return [{
      title: 'Start it, then open localhost:8080',
      code: lines(
        'docker run --rm -p 127.0.0.1:8080:8080 \\',
        '  --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --cap-drop ALL \\',
        providerId === 'local' && '  --add-host=host.docker.internal:host-gateway \\',
        env.map(([k, v]) => `  -e ${k}=${v} \\`),
        '  -e KUBECONFIG=/home/app/.kube/config \\',
        '  -v ~/.kube/config:/home/app/.kube/config:ro \\',
        `  ${IMAGE}`,
      ),
      note: 'With kind or minikube the API server listens on 127.0.0.1, which a container cannot reach. On Linux, replace the -p option with --network host.',
    }]
  }

  const source = [
    {
      title: 'Get the code',
      code: lines(
        `git clone --branch kubeinspector-v${VERSION} ${REPO}.git`,
        'cd KubeInspector',
        `uv sync${llm.extra ? ` --extra ${llm.extra}` : ''}   # needs uv and Python 3.11 or newer`,
      ),
    },
    {
      title: 'Install the Kubernetes MCP server',
      code: lines(
        'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/")',
        'curl -fsSLo kubernetes-mcp-server \\',
        `  https://github.com/containers/kubernetes-mcp-server/releases/download/v${MCP_VERSION}/kubernetes-mcp-server-linux-$ARCH`,
        'case $ARCH in',
        `  amd64) SUM=${MCP_SHA.amd64};;`,
        `  arm64) SUM=${MCP_SHA.arm64};;`,
        'esac',
        'echo "$SUM  kubernetes-mcp-server" | sha256sum -c - &&',
        '  sudo install kubernetes-mcp-server /usr/local/bin/',
      ),
      note: 'This is for Linux. On macOS or Windows, download the file for your system from the kubernetes-mcp-server releases on GitHub.',
    },
  ]

  if (methodId === 'cli') {
    return [...source, {
      title: 'Ask',
      code: lines(
        env.map(([k, v]) => `export ${k}=${v}`),
        '',
        'uv run kubeinspector ask "why is checkout crashing?" -n shop',
        'uv run kubeinspector ask "health check" -n prod --exit-code   # 3 if it finds a problem',
        'uv run kubeinspector serve                                    # web UI on localhost:8080',
      ),
    }]
  }

  return [...source, {
    title: 'Add it to Claude Code',
    code: lines(
      'claude mcp add kubeinspector \\',
      env.map(([k, v]) => `  -e ${k}=${v} \\`),
      '  -- uv --directory "$PWD" run kubeinspector mcp-serve',
    ),
  }, {
    title: 'Or to Claude Desktop, in claude_desktop_config.json',
    code: JSON.stringify({ mcpServers: { kubeinspector: {
      command: 'uv',
      args: ['--directory', '/path/to/KubeInspector', 'run', 'kubeinspector', 'mcp-serve'],
      env: { ...Object.fromEntries(env), KUBECONFIG: '/home/you/.kube/config' },
    } } }, null, 2),
  }]
}
