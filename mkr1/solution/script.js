let abortController = null;
let lastCollectMeta = {
  source: 'Manual input',
  raw_lines: 0,
  unique_lines: 0,
  reduction_pct: 0
};

function toggleSourceFields() {
  const mode = document.getElementById('sourceModeSelect').value;
  document.getElementById('sshOptionsGroup').style.display = mode === 'ssh' ? 'block' : 'none';
  document.getElementById('sampleOptionsGroup').style.display = mode === 'sample' ? 'block' : 'none';
  document.getElementById('collectBtn').disabled = mode === 'manual';
}

function showError(msg) {
  const banner = document.getElementById('errorBanner');
  document.getElementById('errorMessage').textContent = msg;
  banner.style.display = 'block';
}

function hideError() {
  document.getElementById('errorBanner').style.display = 'none';
}

async function initConfig() {
  try {
    const res = await fetch('/api/config');
    if (!res.ok) return;
    const cfg = await res.json();

    if (cfg.ollama_base_url) document.getElementById('apiUrlInput').value = cfg.ollama_base_url;
    if (cfg.ollama_model) document.getElementById('modelSelect').value = cfg.ollama_model;
    if (cfg.ssh_host) document.getElementById('sshHostInput').value = cfg.ssh_host;
    if (cfg.ssh_user) document.getElementById('sshUserInput').value = cfg.ssh_user;

    const sampleSelect = document.getElementById('sampleFileSelect');
    sampleSelect.innerHTML = '';
    (cfg.sample_files || []).forEach(f => {
      const opt = document.createElement('option');
      opt.value = f;
      opt.textContent = f;
      sampleSelect.appendChild(opt);
    });

    if (!cfg.ssh_configured) {
      document.getElementById('sourceModeSelect').value = (cfg.sample_files && cfg.sample_files.length) ? 'sample' : 'manual';
    }
    toggleSourceFields();
  } catch (e) {
    console.warn('Config load warning:', e);
  }
}

async function checkOllama() {
  const baseUrl = document.getElementById('apiUrlInput').value.replace(/\/v1\/?$/, '');
  const dot = document.getElementById('statusDot');
  const text = document.getElementById('statusText');
  try {
    const res = await fetch(`${baseUrl}/api/version`);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    dot.className = 'status-dot online';
    text.textContent = `Ollama Online (v${data.version})`;
  } catch (e) {
    dot.className = 'status-dot offline';
    text.textContent = 'Ollama Offline';
  }
}

function getSelectedSources() {
  return Array.from(document.querySelectorAll('#sshOptionsGroup input[type="checkbox"]:checked'))
    .map(cb => cb.value);
}

async function collectLogs() {
  const mode = document.getElementById('sourceModeSelect').value;
  if (mode === 'manual') {
    const raw = document.getElementById('logsInput').value.trim();
    const lines = raw ? raw.split('\n').filter(Boolean).length : 0;
    lastCollectMeta = { source: 'Manual input', raw_lines: lines, unique_lines: lines, reduction_pct: 0 };
    document.getElementById('statRawLines').textContent = lines;
    document.getElementById('statUniqueLines').textContent = lines;
    document.getElementById('statReduction').textContent = '0%';
    return Boolean(raw);
  }

  hideError();
  const collectBtn = document.getElementById('collectBtn');
  const analyzeBtn = document.getElementById('analyzeBtn');
  collectBtn.disabled = true;
  analyzeBtn.disabled = true;
  document.getElementById('sourceStatusLabel').textContent = 'Опитування джерела логів...';

  try {
    const payload = {
      mode,
      ssh_host: document.getElementById('sshHostInput').value.trim(),
      ssh_user: document.getElementById('sshUserInput').value.trim(),
      sources: getSelectedSources(),
      sample_file: document.getElementById('sampleFileSelect').value,
      lines: 45
    };

    const res = await fetch('/api/collect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }

    document.getElementById('logsInput').value = data.cleaned_text || '';
    document.getElementById('sourceStatusLabel').textContent = `Останнє джерело: ${data.source}`;
    document.getElementById('statRawLines').textContent = data.raw_lines;
    document.getElementById('statUniqueLines').textContent = data.unique_lines;
    document.getElementById('statReduction').textContent = `${data.reduction_pct}%`;

    lastCollectMeta = {
      source: data.source,
      raw_lines: data.raw_lines,
      unique_lines: data.unique_lines,
      reduction_pct: data.reduction_pct
    };

    if (!data.cleaned_text) {
      showError('Логи порожні або критичних помилок не знайдено.');
      return false;
    }
    return true;
  } catch (e) {
    showError(`Помилка збору логів: ${e.message}`);
    document.getElementById('sourceStatusLabel').textContent = 'Помилка збору';
    return false;
  } finally {
    collectBtn.disabled = mode === 'manual';
    analyzeBtn.disabled = false;
  }
}

function buildSystemPrompt() {
  return (
    "Ти — досвідчений Linux DevOps / SRE інженер. Проаналізуй надані системні та сервісні логи (systemd/journalctl, PostgreSQL, AdGuard Home, Nginx). " +
    "Сформуй чіткий структурований звіт українською мовою у форматі Markdown:\n" +
    "1. **Загальний статус системи:** [OK / WARNING / CRITICAL] та коротке резюме у 1–2 реченнях.\n" +
    "2. **Виявлені інциденти та першопричини:** перелічи проблеми, вкажи зв'язок між сервісами (якщо один збій спричинив інший) та оціни критичність.\n" +
    "3. **Команди для діагностики та виправлення:** надай конкретні безпечні bash/SQL-команди для перевірки та усунення кожної проблеми.\n" +
    "Не вигадуй подій, яких немає в наданих логах."
  );
}

async function analyzeLogs() {
  const logsText = document.getElementById('logsInput').value.trim();
  if (!logsText) {
    showError('Немає логів для аналізу. Спочатку натисніть «Зібрати логи» або вставте текст.');
    return;
  }

  hideError();
  const baseUrl = document.getElementById('apiUrlInput').value.trim();
  const model = document.getElementById('modelSelect').value;
  const maxTokens = parseInt(document.getElementById('maxTokensInput').value, 10);
  const reasoning = document.getElementById('reasoningSelect').value;

  const reportBox = document.getElementById('reportOutput');
  reportBox.textContent = '';
  reportBox.classList.add('streaming');

  document.getElementById('analyzeBtn').disabled = true;
  document.getElementById('stopBtn').disabled = false;
  document.getElementById('metricTTFT').textContent = '—';
  document.getElementById('metricSpeed').textContent = '—';
  document.getElementById('metricTokens').textContent = '—';
  document.getElementById('metricLatency').textContent = '—';

  abortController = new AbortController();

  const payload = {
    model,
    messages: [
      { role: 'system', content: buildSystemPrompt() },
      { role: 'user', content: `Проаналізуй наступний зріз логів:\n\n${logsText}` }
    ],
    temperature: 0.2,
    max_tokens: maxTokens,
    stream: true,
    stream_options: { include_usage: true },
    repeat_penalty: 1.15
  };

  if (model.includes('qwen3')) {
    payload.reasoning_effort = reasoning;
  }

  const startTime = performance.now();
  let firstTokenTime = null;
  let visibleTokens = 0;
  let totalTokens = 0;
  let fullReport = '';
  let isThinking = false;

  try {
    const response = await fetch(`${baseUrl}/chat/completions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: abortController.signal
    });

    if (!response.ok) {
      const errTxt = await response.text();
      throw new Error(`HTTP ${response.status}: ${errTxt}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();

      for (const line of lines) {
        const clean = line.trim();
        if (!clean || !clean.startsWith('data:') || clean === 'data: [DONE]') continue;

        try {
          const parsed = JSON.parse(clean.substring(5).trim());
          if (parsed.choices && parsed.choices.length > 0) {
            const delta = parsed.choices[0].delta;
            const reasoningChunk = delta && (delta.reasoning || delta.reasoning_content);

            if (reasoningChunk && firstTokenTime === null && !isThinking) {
              isThinking = true;
              reportBox.textContent = 'Модель аналізує кореляцію подій (Reasoning)...';
            }

            if (delta && delta.content) {
              if (firstTokenTime === null) {
                firstTokenTime = performance.now();
                document.getElementById('metricTTFT').textContent =
                  ((firstTokenTime - startTime) / 1000).toFixed(2) + 'с';
              }
              fullReport += delta.content;
              reportBox.textContent = fullReport;
              visibleTokens++;
              totalTokens = visibleTokens;

              const decodeSec = (performance.now() - firstTokenTime) / 1000;
              if (decodeSec > 0) {
                document.getElementById('metricSpeed').textContent = (visibleTokens / decodeSec).toFixed(1);
              }
            }
          }
          if (parsed.usage && parsed.usage.completion_tokens) {
            totalTokens = parsed.usage.completion_tokens;
          }
        } catch (err) {}
      }
    }

    const endTime = performance.now();
    const durationSec = ((endTime - startTime) / 1000).toFixed(2);
    document.getElementById('metricLatency').textContent = durationSec;
    document.getElementById('metricTokens').textContent = totalTokens;

    if (parseFloat(durationSec) > 0 && totalTokens > 0) {
      document.getElementById('metricSpeed').textContent = (totalTokens / parseFloat(durationSec)).toFixed(1);
    }

    await saveRunEvidence({
      ...lastCollectMeta,
      model,
      reasoning,
      duration_sec: parseFloat(durationSec),
      tokens: totalTokens,
      report_preview: fullReport.slice(0, 300)
    });
  } catch (err) {
    if (err.name === 'AbortError') {
      reportBox.textContent += '\n\n[Аналіз зупинено користувачем]';
    } else {
      showError(`Помилка аналізу: ${err.message}`);
      reportBox.textContent = `Помилка: ${err.message}`;
    }
  } finally {
    reportBox.classList.remove('streaming');
    document.getElementById('analyzeBtn').disabled = false;
    document.getElementById('stopBtn').disabled = true;
    abortController = null;
  }
}

async function collectAndAnalyze() {
  const mode = document.getElementById('sourceModeSelect').value;
  if (mode === 'manual') {
    await collectLogs();
    await analyzeLogs();
    return;
  }
  const ok = await collectLogs();
  if (ok) {
    await analyzeLogs();
  }
}

async function saveRunEvidence(record) {
  try {
    const res = await fetch('/api/log-run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(record)
    });
    if (res.ok) {
      document.getElementById('evidenceStatus').textContent = 'збережено в runs.jsonl';
    }
  } catch (e) {
    document.getElementById('evidenceStatus').textContent = 'помилка запису';
  }
}

function stopGeneration() {
  if (abortController) abortController.abort();
}

function copyReport() {
  navigator.clipboard.writeText(document.getElementById('reportOutput').textContent);
}

function downloadReport() {
  const blob = new Blob([document.getElementById('reportOutput').textContent], {
    type: 'text/markdown;charset=utf-8'
  });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `log_audit_${Date.now()}.md`;
  a.click();
}

document.getElementById('maxTokensInput').addEventListener('input', e => {
  document.getElementById('maxTokensVal').textContent = e.target.value;
});

document.getElementById('reasoningSelect').addEventListener('change', e => {
  const slider = document.getElementById('maxTokensInput');
  if (e.target.value !== 'none' && parseInt(slider.value, 10) < 2560) {
    slider.value = 2560;
    document.getElementById('maxTokensVal').textContent = '2560';
  }
});

// Init
initConfig();
checkOllama();
setInterval(checkOllama, 10000);